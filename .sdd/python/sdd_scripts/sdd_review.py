#!/usr/bin/env python3
"""SDD_Pro: /sdd-review orchestrator — Sonar-like audit per FEAT (Phase A).

Phase A scope (rapport seul, 0 auto-fix) :
1. Re-run deterministic scans (quality_scan.py) to refresh `qa_quality`.
2. Read all auditor findings already in `console.db` for this FEAT
   (qa_quality, qa_code_review, qa_security, qa_a11y, qa_performance,
   qa_spec_compliance).
3. Triage each finding by owner (backend|frontend|shared|unknown) via
   `triage_issues.classify_path()`.
4. Compute verdict 🟢/🟡/🔴 against `ReviewFailOn` config (default `serious`).
5. Persist a row in `validation_reports(report_type='review')` with full
   JSON payload (owner counts + issue class breakdown + sources).
6. Human-readable Markdown is rendered ON-DEMAND from console.db (no file
   written — 2026-07-06, ex-`workspace/qa/feat-{n}/review.md`) :
   `python query_console_db.py review --feat {n} --format md`.

Usage :
    python sdd_review.py --feat-number 1
    python sdd_review.py --feat-number 1 --json
    python sdd_review.py --feat-number 1 --skip-scans         # skip re-run
    python sdd_review.py --feat-number 1 --fail-on critical   # override

Exit codes :
    0 → 🟢 GREEN (or YELLOW under FailOn threshold) — ET livraison autorisée
    1 → 🔴 RED (issues at/above FailOn, OU gate de livraison refusé)
    2 → infra error (missing FEAT, DB unreachable, bad args)

Gate de livraison (2026-11-07, `.sdd/docs/delivery-gates.md`) : un verdict
GREEN/YELLOW n'est final que si `authorize_delivery(workflow="sdd-review")`
l'autorise (preuves build + tests + spec_compliance, via
`sdd_lib.delivery_wiring` — fail-closed). Sinon le verdict final devient RED
(`[DELIVERY_GATE_BLOCKED]`), le verdict d'audit reste visible dans
`quality_verdict`. Aucun flag (`--no-spec-gate`, `--fail-on`…) ne lève ce gate.

**v7.0.0 M2 refactor** : helpers extracted to `_review_fetch.py` (DB +
dedup) and `_review_report.py` (compute + render + persist). Public
API re-exported here for backward-compat with existing tests.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sdd_lib.delivery_wiring import authorize as authorize_delivery_wired  # noqa: E402
from sdd_lib.delivery_wiring import blocked_message  # noqa: E402
from sdd_lib.exit_codes import FAIL_FAST, SUCCESS  # noqa: E402
from sdd_lib.paths import workspace_root, repo_root  # noqa: E402

# Re-export internal helpers (backward-compat with tests/callers that
# import from sdd_scripts.sdd_review).
from sdd_scripts._review_fetch import (  # noqa: E402,F401
    QUALITY_SEV_MAP,
    SEVERITY_ORDER,
    SEVERITY_RANK,
    Finding,
    _norm_sev,
    _normalize_path,
    deduplicate_findings,
    fetch_findings,
    run_pattern_scan,
    run_quality_scan,
)
from sdd_scripts._review_report import (  # noqa: E402,F401
    VERDICT_ICON,
    ReviewReport,
    compute_report,
    persist_report,
    render_markdown,
)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--feat-number", type=int, required=True)
    p.add_argument("--skip-scans", action="store_true",
                   help="Do not re-run quality_scan (read DB as-is)")
    p.add_argument("--ensure-scans", action="store_true",
                   help="v7.0.0: exit non-zero (3) if any required auditor "
                        "source has 0 rows in console.db for this FEAT. "
                        "Sources required by default: quality, code-review, "
                        "security, spec. Optional (skipped on missing): "
                        "arch (only if ArchReviewMode=full), a11y/perf "
                        "(legacy — agents removed v7.0.0).")
    p.add_argument("--fail-on", default=None,
                   help="Severity threshold (info|minor|moderate|serious|critical). "
                        "Default: from Project Config ReviewFailOn, else 'serious'.")
    p.add_argument("--no-spec-gate", action="store_true",
                   help="v7.0.0+: skip the two-stage spec-compliance early-STOP gate. "
                        "Default behavior (AuditorBatchMode=two-stage) checks spec-compliance "
                        "verdict FIRST and STOPs early on RED, skipping cross-source "
                        "aggregation (which would be misleading on code about to be rewritten). "
                        "This flag forces legacy v6.x aggregation regardless. Audit-logged.")
    p.add_argument("--json", action="store_true",
                   help="Emit JSON summary on stdout instead of human text")
    return p.parse_args()


# Sources required when --ensure-scans is set. a11y/perf are LEGACY in
# v7.0.0 (agents removed → no SDD_Pro agent emits them anymore — they
# only repopulate via future axe-core / Lighthouse CI ingest hooks).
# arch is gated on ArchReviewMode=full (cf. resolve_arch_required()).
ENSURE_SCANS_REQUIRED_DEFAULT = ("quality", "code-review", "security", "spec")
ENSURE_SCANS_OPTIONAL = ("arch", "a11y", "perf")


class ConfigReadFailed(RuntimeError):
    """`read_layered_config` a levé une erreur non-policy (I/O, parse, bug).

    Audit 2026-11-07 : les `except Exception: return <défaut>` masquaient ces
    échecs — `/sdd-review` rendait un verdict calculé contre un seuil par
    défaut (`ReviewFailOn=serious`) que personne n'avait choisi. Pour un seuil
    de verdict, l'échec est désormais explicite (exit 2, ERROR 3L).
    """

    def __init__(self, key: str, exc: BaseException) -> None:
        super().__init__(f"{key}: {type(exc).__name__}: {exc}")
        self.key = key
        self.exc = exc


def _warn_config_read_failed(key: str, exc: BaseException, fallback: str) -> None:
    """Trace stderr explicite d'un échec de lecture config (jamais silencieux)."""
    sys.stderr.write(
        f"WARNING: [CONFIG_READ_FAILED] read_layered_config({key}) a échoué "
        f"({type(exc).__name__}: {str(exc)[:200]}) — repli sur {fallback}.\n"
    )


def resolve_arch_required() -> bool:
    """Return True iff ArchReviewMode is `full` in layered config (base ← team ← project).

    Uses `read_layered_config` to honor team-level policies. A project that
    downgrades `ArchReviewMode` below the team baseline raises `ConfigError`
    `[CONFIG_SECURITY_DOWNGRADE]` which is re-raised here (no silent swallow).
    """
    from sdd_lib.layered_config import ConfigError, read_layered_config
    try:
        cfg = read_layered_config(keys=("ArchReviewMode",))
    except ConfigError:
        raise  # [CONFIG_SECURITY_DOWNGRADE] must surface
    except Exception as exc:  # noqa: BLE001 — tracé, jamais silencieux
        _warn_config_read_failed("ArchReviewMode", exc, "arch non requis (ArchReviewMode≠full)")
        return False
    return (cfg.get("ArchReviewMode") or "").strip().lower() == "full"


def resolve_auditor_batch_mode() -> str:
    """Return `AuditorBatchMode` from layered config. Default 'two-stage' (v7.0.0+).

    Values: 'two-stage' (spec gate → quality batch) | 'legacy-parallel' (v6.x).
    Fail-safe defaults to 'two-stage' on any read error (the new safer behavior).
    """
    from sdd_lib.layered_config import ConfigError, read_layered_config
    try:
        cfg = read_layered_config(keys=("AuditorBatchMode",))
    except ConfigError:
        raise  # [CONFIG_SECURITY_DOWNGRADE] must surface
    except Exception as exc:  # noqa: BLE001 — tracé, repli sur le mode le plus sûr
        _warn_config_read_failed("AuditorBatchMode", exc, "'two-stage' (mode le plus strict)")
        return "two-stage"
    v = (cfg.get("AuditorBatchMode") or "two-stage").strip().lower()
    if v not in ("two-stage", "legacy-parallel"):
        sys.stderr.write(
            f"WARNING: [CONFIG_INVALID_VALUE] AuditorBatchMode={v!r} inconnu "
            f"(attendu two-stage|legacy-parallel) — repli sur 'two-stage'.\n"
        )
        return "two-stage"
    return v


def check_spec_gate(feat_n: int, no_spec_gate_flag: bool) -> tuple[bool, str]:
    """Two-stage spec-compliance early-STOP gate (v7.0.0+ pattern superpowers).

    Returns (should_continue, early_stop_message).

    Logic :
    1. If --no-spec-gate flag set → (True, '') — bypass requested
    2. If AuditorBatchMode = 'legacy-parallel' → (True, '') — legacy v6.x mode
    3. If spec-compliance.json missing/unparseable → (True, '') — fail-safe to
       normal flow (the orchestrator will surface missing source via --ensure-scans
       if requested, otherwise aggregate what's there)
    4. If summary.verdict in {'green', 'yellow', 'warn'} → (True, '') — proceed
    5. If summary.verdict == 'red' → (False, structured 5-line message) — STOP early.
       Rationale : aggregating code/security/arch findings on code that's about to be
       rewritten produces a misleading verdict. Make the user fix spec first.

    Bypass : `/sdd-review {n} --no-spec-gate` OR set
    `AuditorBatchMode: legacy-parallel` in Project Config. Both are audit-logged
    (the orchestrator records `scans_run` which includes the gate decision).
    """
    if no_spec_gate_flag:
        return True, ""

    # resolve_auditor_batch_mode() trace déjà ses échecs de lecture et replie
    # sur 'two-stage' ; seul un ConfigError (downgrade de policy) remonte ici
    # et doit rester visible — plus de `except Exception` silencieux.
    if resolve_auditor_batch_mode() == "legacy-parallel":
        return True, ""

    spec_json = (
        workspace_root(repo_root()) / ".sys" / ".validation"
        / f"{feat_n}-spec-compliance.json"
    )
    if not spec_json.is_file():
        # WARN (audit P3 K 2026-06-08) — two-stage mode active but no spec
        # report on disk. Fail-safe to pass-through is intentional (legacy
        # /sdd-review pre-spec-gate workflow still aggregates from DB), but
        # the absence is suspicious : either /dev-run STEP 6.4.A never ran,
        # or the report was deleted, or the agent crashed pre-write. The
        # user should know — silent pass-through would mask false-negatives.
        sys.stderr.write(
            f"WARNING: [SPEC_GATE_NO_REPORT] two-stage mode active but "
            f"workspace/.sys/.validation/{feat_n}-spec-compliance.json "
            f"is missing. Gate falls through to legacy aggregation. To enforce "
            f"the gate, ensure /dev-run STEP 6.4.A ran first OR pass --ensure-scans.\n"
        )
        return True, ""

    try:
        data = json.loads(spec_json.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        sys.stderr.write(
            f"WARNING: [SPEC_GATE_PARSE_ERROR] cannot parse spec-compliance.json "
            f"({exc}). Gate falls through to legacy aggregation.\n"
        )
        return True, ""

    summary = data.get("summary") or {}
    verdict = (summary.get("verdict") or "").strip().lower()
    if verdict != "red":
        return True, ""

    not_verified = summary.get("not_verified", "?")
    total = summary.get("total", "?")
    msg_lines = [
        f"🔴 /sdd-review FEAT {feat_n} — spec-compliance gate RED "
        f"({not_verified}/{total} ACs not-verified)",
        f"   ⊘ aggregation skipped (would be misleading on code about to be rewritten)",
        f"   Rapport : workspace/.sys/.validation/{feat_n}-spec-compliance.md",
        f"   FIX : corriger les ACs not-verified puis /dev-{{backend,frontend}} {feat_n}-{{m}}",
        f"   Bypass : /sdd-review {feat_n} --no-spec-gate (audit-loggué)",
    ]
    return False, "\n".join(msg_lines) + "\n"


def resolve_fail_on(cli_value: str | None) -> str:
    """Resolve --fail-on threshold from CLI or layered config (base ← team ← project).

    A project that relaxes `ReviewFailOn` below the team baseline raises
    `ConfigError` `[CONFIG_SECURITY_DOWNGRADE]` which is re-raised here
    (no silent swallow). Any OTHER read failure raises `ConfigReadFailed`
    (audit 2026-11-07) : the verdict threshold is never silently defaulted
    when the config could not be read. Key absent → 'serious' (documented
    default) ; key present with an invalid value → 'serious' plus a stderr
    `[CONFIG_INVALID_VALUE]` warning.
    """
    if cli_value:
        return cli_value.strip().lower()
    from sdd_lib.layered_config import ConfigError, read_layered_config
    try:
        cfg = read_layered_config(keys=("ReviewFailOn",))
    except ConfigError:
        raise  # [CONFIG_SECURITY_DOWNGRADE] must surface
    except Exception as exc:  # noqa: BLE001 — re-levé typé, jamais avalé
        raise ConfigReadFailed("ReviewFailOn", exc) from exc
    v = (cfg.get("ReviewFailOn") or "").strip().lower()
    if v in SEVERITY_RANK:
        return v
    if v:
        sys.stderr.write(
            f"WARNING: [CONFIG_INVALID_VALUE] ReviewFailOn={v!r} hors "
            f"{'|'.join(SEVERITY_RANK)} — repli sur 'serious'.\n"
        )
    return "serious"


def _auto_ingest_orphan_jsons(feat_n: int) -> list[str]:
    """Defensive auto-ingest of agent JSON reports if DB rows are missing.

    Sprint 1.2 fix (2026-06-06) — code-reviewer and security-reviewer agents
    sometimes finish writing their JSON reports but the SubagentStop hook
    that triggers `ingest_agent_report.py` misses (background completion,
    timeout, race condition). Result : `sdd-review` aggregates findings
    only from `qa_quality` and emits a false 🟢/🟡 verdict.

    This function scans the well-known JSON paths under
    `workspace/.sys/.validation/` (2026-07-06 : moved from the removed
    qa/ dir) and triggers ingest for each report type whose corresponding
    DB table is empty for this FEAT. Idempotent (no-op when ingests already done).

    Returns a list of human-readable log lines for `scans_run` (e.g.
    ["ingested code-review (3 rows)", ...]).
    """
    import sqlite3
    import subprocess
    logs: list[str] = []
    root = repo_root()
    val_dir = workspace_root(root) / ".sys" / ".validation"
    if not val_dir.is_dir():
        return logs

    db_path = workspace_root(root) / "db" / "console.db"
    if not db_path.is_file():
        return logs

    # (json filename pattern, ingest --type value, DB table to test) — filenames
    # match ingest_agent_report.default_path : `{feat}-{type}.json`.
    candidates = [
        (f"{feat_n}-code-review.json",     "code-review",     "qa_code_review"),
        (f"{feat_n}-security-scan.json",   "security-scan",   "qa_security"),
        (f"{feat_n}-spec-compliance.json", "spec-compliance", "qa_spec_compliance"),
        (f"{feat_n}-a11y-report.json",     "a11y",            "qa_a11y"),
        (f"{feat_n}-perf-report.json",     "performance",     "qa_performance"),
        (f"{feat_n}-adversarial.json",     "adversarial",     "validation_reports"),  # special
    ]
    try:
        conn = sqlite3.connect(db_path)
    except sqlite3.Error:
        return logs

    for fname, type_arg, table in candidates:
        path = val_dir / fname
        if not path.is_file():
            continue
        try:
            # f-string in cursor.execute is SAFE here : `table` comes from
            # the `candidates` tuple defined statically above (internal
            # whitelist, not user input). `feat_n` is parameterized as `?`.
            # NOT user-controlled — no SQL injection surface.
            # (audit AP-5 # nosec annotation 2026-06-08)
            cur = conn.execute(  # nosec — table from internal whitelist
                f"SELECT COUNT(*) FROM {table} WHERE feat_n=?", (feat_n,)
            )
            existing = cur.fetchone()[0]
        except sqlite3.Error:
            continue
        if existing > 0:
            continue  # already ingested — idempotent skip

        # Trigger ingest. Use subprocess to keep the orchestrator's import
        # graph clean (ingest_agent_report has its own argparse).
        # Invoke the script by absolute path (PYTHONPATH not configured at
        # repo root — `.sdd/python/sdd_scripts` is not on sys.path for
        # subprocess by default).
        ingest_script = root / ".sdd" / "python" / "sdd_scripts" / "ingest_agent_report.py"
        try:
            result = subprocess.run(
                [sys.executable, str(ingest_script),
                 "--type", type_arg, "--feat", str(feat_n),
                 "--path", str(path), "--keep-json"],
                cwd=str(root),
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                env={**os.environ, "PYTHONPATH": str(root / ".sdd" / "python")},
            )
            if result.returncode == 0:
                logs.append(f"auto-ingest {type_arg}")
            else:
                # Best-effort : log on stderr but don't fail sdd-review
                print(f"WARNING: auto-ingest {type_arg} failed: {result.stderr.strip()[:200]}",
                      file=sys.stderr)
        except (subprocess.SubprocessError, OSError) as e:
            print(f"WARNING: auto-ingest {type_arg} subprocess error: {e}",
                  file=sys.stderr)

    conn.close()
    return logs


def _detect_stale_reports(feat_n: int) -> list[str]:
    """Detect QA reports older than the materialized source code (CRIT-5, 2026-06-07).

    Stale signal : any JSON `workspace/.sys/.validation/{n}-*.json` whose
    mtime is older than ANY source file mtime under `workspace/src/{Project}/`
    (excluding build artifacts, node_modules, bin/, obj/, dist/, .venv/, __pycache__).

    Rationale : an auditor JSON written before dev-* materialized the latest
    code can yield a false 🟢 verdict (reviewer saw pre-fix code). Emit a
    WARN in normal mode ; --ensure-scans does NOT block on stale (block is
    only for missing sources — staleness is informational because the Tech
    Lead may have intentionally re-ran a partial scan).

    Returns a list of human-readable warning lines (empty if all fresh).
    """
    root = repo_root()
    val_dir = workspace_root(root) / ".sys" / ".validation"
    src_dir = workspace_root(root) / "src"
    if not val_dir.is_dir() or not src_dir.is_dir():
        return []

    json_files = list(val_dir.glob(f"{feat_n}-*.json"))
    if not json_files:
        return []

    SKIP_DIRS = {"node_modules", "bin", "obj", "dist", "build",
                 ".venv", "venv", "__pycache__", ".gradle", "target",
                 ".next", ".nuxt", ".angular", ".locks"}
    latest_src_mtime = 0.0
    latest_src_path: str | None = None
    for p in src_dir.rglob("*"):
        try:
            if not p.is_file():
                continue
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            m = p.stat().st_mtime
            if m > latest_src_mtime:
                latest_src_mtime = m
                latest_src_path = str(p.relative_to(root).as_posix())
        except OSError:
            continue

    if latest_src_mtime == 0.0:
        return []

    warnings: list[str] = []
    for jp in json_files:
        try:
            jm = jp.stat().st_mtime
        except OSError:
            continue
        if jm < latest_src_mtime:
            age_h = (latest_src_mtime - jm) / 3600.0
            warnings.append(
                f"stale-report {jp.name} ({age_h:.1f}h older than "
                f"{latest_src_path or '<src>'})"
            )
    return warnings


#: Workflow du gate de livraison consulté par le verdict final.
DELIVERY_WORKFLOW = "sdd-review"


def apply_delivery_gate(report: ReviewReport) -> dict | None:
    """Soumet un verdict GREEN/YELLOW au gate de livraison (preuves seules).

    Un verdict d'audit vert ne vaut pas livraison : sans
    `authorize_delivery(workflow="sdd-review")` autorisé, le verdict FINAL
    devient `red` (le verdict d'audit est conservé dans `quality_verdict`).
    Un verdict déjà `red` n'a pas besoin du gate (rien n'est déclaré livré).
    Retourne la décision (dict) ou None si non consultée.
    """
    setattr(report, "quality_verdict", report.verdict)
    if report.verdict == "red":
        return None
    decision = authorize_delivery_wired(
        feat_n=report.feat_n, workflow=DELIVERY_WORKFLOW,
        run_id=(os.environ.get("SDD_RUN_ID") or "").strip() or None)
    data = decision.to_dict()
    if decision.allowed:
        report.scans_run.append("delivery-gate:authorized")
    else:
        report.verdict = "red"
        report.scans_run.append("delivery-gate:blocked")
        data["message"] = blocked_message(report.feat_n, DELIVERY_WORKFLOW, decision)
        print(f"ERROR: /sdd-review FEAT {report.feat_n} — verdict "
              f"{report.quality_verdict.upper()} non livrable, verdict final RED",
              file=sys.stderr)
        print(f"CAUSE: {data['message']}", file=sys.stderr)
        print("FIX: verify_build.py / verify_tests.py --coverage / delivery_gate.py "
              "record-spec + record-security puis relancer /sdd-review", file=sys.stderr)
    setattr(report, "delivery_gate", data)
    return data


def main() -> int:
    # Windows console: force UTF-8 to avoid charmap codec on emoji/icons
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    args = parse_args()
    feat_n = args.feat_number
    try:
        fail_on = resolve_fail_on(args.fail_on)
    except ConfigReadFailed as exc:
        print(f"ERROR: /sdd-review FEAT {feat_n} — verdict threshold unresolved",
              file=sys.stderr)
        print(f"CAUSE: [CONFIG_READ_FAILED] {exc}", file=sys.stderr)
        print("FIX: corriger workspace/stack/stack.md ## Project Config (ou "
              ".sdd/config.base.yml / team config), ou passer --fail-on explicitement",
              file=sys.stderr)
        return 2  # infra/args error — see module docstring exit codes
    if fail_on not in SEVERITY_RANK:
        print(f"ERROR: invalid --fail-on '{fail_on}'", file=sys.stderr)
        return 2  # legacy exit code preserved — see sdd_lib/exit_codes.py docstring

    scans_run: list[str] = []

    # STEP 3 — re-run deterministic scans
    if not args.skip_scans:
        ok, tail = run_quality_scan(feat_n)
        scans_run.append("quality_scan.py")
        if not ok:
            print(f"WARNING: quality_scan failed, continuing on stale DB.\n{tail}",
                  file=sys.stderr)

        # Deterministic pattern scan (audit 2026-08-28, corrections #2 and #6).
        # Executes the two pattern catalogues that had no runtime consumer,
        # populating qa_security(mode='scan') and qa_code_review with
        # full-recall findings on every class a regex can decide. The LLM
        # reviewers keep the classes a regex cannot — the scan publishes that
        # boundary itself in its `llm_only` manifest rather than implying
        # coverage it does not have.
        ok, tail = run_pattern_scan(feat_n)
        scans_run.append("scan_patterns.py")
        if not ok:
            print(f"WARNING: pattern scan failed, continuing without its "
                  f"findings.\n{tail}", file=sys.stderr)

    # STEP 3.5 — auto-ingest stale JSONs (Sprint 1.2 fix 2026-06-06)
    # If an agent ran but ingest_agent_report wasn't invoked (e.g. SubagentStop
    # hook missed, background timeout), .json files exist on disk but DB rows
    # are empty → verdict aggregates 0 findings from those sources (false 🟢).
    # Defensive auto-ingest before fetch : scan well-known JSON paths and
    # pipe through ingest_agent_report.py if the corresponding DB table is empty.
    if not args.skip_scans:
        ingest_logs = _auto_ingest_orphan_jsons(feat_n)
        if ingest_logs:
            scans_run.extend(ingest_logs)

    # STEP 3.6 — stale reports detection (CRIT-5, audit 2026-06-07)
    # Warn (never block) if any JSON under .sys/.validation/{n}-*.json is older
    # than the latest source file mtime under workspace/src/. A stale report
    # can yield a false 🟢 verdict (reviewer saw pre-fix code).
    stale_warns = _detect_stale_reports(feat_n)
    if stale_warns:
        for w in stale_warns:
            print(f"WARNING: [REVIEW_REPORT_STALE] {w}", file=sys.stderr)
        scans_run.extend(stale_warns)

    # STEP 3.7 — Two-stage spec-compliance gate (v7.0.0+ pattern superpowers)
    # If AuditorBatchMode=two-stage (default) AND spec-compliance verdict is RED,
    # STOP early before aggregation. Aggregating code/security/arch findings on
    # code that's about to be rewritten yields a misleading verdict. Make the
    # user fix the spec gaps first. Economy : skips ~3 reviewer aggregations.
    # Bypass : --no-spec-gate CLI flag OR AuditorBatchMode=legacy-parallel.
    should_continue, gate_msg = check_spec_gate(feat_n, args.no_spec_gate)
    if not should_continue:
        if args.json:
            print(json.dumps({
                "feat_n": feat_n,
                "verdict": "red",
                "early_stop": "spec_gate_red",
                "message": gate_msg.strip(),
            }, indent=2))
        else:
            print(gate_msg)
        scans_run.append("spec-gate:stop-on-red")
        return FAIL_FAST
    # When the gate runs but does NOT stop (green/yellow/missing), record that
    # we evaluated it so the audit trail shows the decision was made.
    if not args.no_spec_gate:
        scans_run.append("spec-gate:pass-through")

    # STEP 4 — fetch
    findings, missing = fetch_findings(feat_n)

    # STEP 4.5 — --ensure-scans gate (v7.0.0, codex audit follow-up)
    if args.ensure_scans:
        required = set(ENSURE_SCANS_REQUIRED_DEFAULT)
        if resolve_arch_required():
            required.add("arch")
        truly_missing = [s for s in missing if s in required]
        if truly_missing:
            print(
                f"ERROR: /sdd-review --ensure-scans — required auditor "
                f"sources missing in console.db for FEAT {feat_n}",
                file=sys.stderr,
            )
            print(f"CAUSE: [REVIEW_SOURCES_MISSING] no rows for: "
                  f"{', '.join(truly_missing)}", file=sys.stderr)
            invoc_lines = []
            if "quality" in truly_missing:
                invoc_lines.append(
                    "  - quality        : python -m sdd_scripts.quality_scan "
                    f"--feat-number {feat_n}"
                )
            if "code-review" in truly_missing:
                invoc_lines.append(
                    "  - code-review    : Agent: code-reviewer "
                    f"(prompt: \"audit FEAT {feat_n}\")"
                )
            if "security" in truly_missing:
                invoc_lines.append(
                    "  - security       : Agent: security-reviewer "
                    f"(prompt: \"audit FEAT {feat_n}\")"
                )
            if "spec" in truly_missing:
                invoc_lines.append(
                    "  - spec-compliance: Agent: spec-compliance-reviewer "
                    f"(prompt: \"verify FEAT {feat_n}\")"
                )
            if "arch" in truly_missing:
                invoc_lines.append(
                    "  - arch           : Agent: arch-reviewer "
                    f"(prompt: \"audit pattern + ADRs FEAT {feat_n}\")"
                )
            print("FIX: re-run the missing scans then /sdd-review {n} "
                  "(without --ensure-scans, or with it).",
                  file=sys.stderr)
            for ln in invoc_lines:
                print(ln, file=sys.stderr)
            return 3  # legacy exit code preserved — ensure-scans sources missing

    # STEP 5-6 — triage + verdict
    report = compute_report(feat_n, findings, missing, fail_on)
    report.scans_run = scans_run

    # STEP 6.bis — gate de livraison : pas de verdict final vert sans preuves.
    apply_delivery_gate(report)

    # STEP 7 — Persist DB (SQLite is the single source of truth).
    # 2026-07-06 : review.md is NO LONGER written to disk. The consolidated
    # report is recomputed on-demand from console.db via
    #   python .sdd/python/sdd_scripts/query_console_db.py review --feat {n} --format md
    persist_report(report, None)

    # STEP 7.bis — Consolidated-review sentinel (FWD-C4 fix, audit 2026-06-12).
    # `adversarial-reviewer` §2.5 refuses to run until this flag exists AND its
    # mtime is ≥ all reviewer report mtimes (race-condition guard). The flag was
    # documented (CHANGELOG MN6) and required by the agent, but no code ever
    # wrote it → /sdd-review --adversarial was deterministically dead. Writing it
    # here, last, guarantees mtime(flag) ≥ mtime(code-review|security|spec) since
    # this runs after every scan has been sourced + persisted.
    validation_dir = workspace_root(repo_root()) / ".sys" / ".validation"
    validation_dir.mkdir(parents=True, exist_ok=True)
    (validation_dir / f"{feat_n}-review-consolidated.flag").write_text(
        f"verdict={report.verdict}\n"
        f"source=console.db validation_reports feat_n={feat_n} report_type='review'\n",
        encoding="utf-8",
    )

    # Output
    if args.json:
        print(json.dumps({
            "feat_n": report.feat_n,
            "verdict": report.verdict,
            "quality_verdict": getattr(report, "quality_verdict", report.verdict),
            "delivery_gate": getattr(report, "delivery_gate", None),
            "fail_on": report.fail_on,
            "total": len(report.all_findings),
            "triggering": len(report.triggering_findings),
            "counts": {
                "by_owner":    report.counts_by_owner,
                "by_source":   report.counts_by_source,
                "by_severity": report.counts_by_severity,
            },
            "source": (f"console.db validation_reports feat_n={feat_n} "
                       "report_type='review'"),
        }, indent=2))
    else:
        icon = VERDICT_ICON.get(report.verdict, "❓")
        print(f"{icon} /sdd-review FEAT {feat_n}: "
              f"{len(report.all_findings)} findings "
              f"({len(report.triggering_findings)} ≥ {fail_on}) → "
              f"{report.verdict.upper()}")
        dg = getattr(report, "delivery_gate", None)
        if dg and not dg.get("allowed"):
            print(f"   delivery: {dg.get('message')}")
        print(f"   owner: {report.counts_by_owner}")
        print(f"   source: {report.counts_by_source}")
        print(f"   report (on-demand): python .sdd/python/sdd_scripts/"
              f"query_console_db.py review --feat {feat_n} --format md")

    return FAIL_FAST if report.verdict == "red" else SUCCESS


if __name__ == "__main__":
    sys.exit(main())

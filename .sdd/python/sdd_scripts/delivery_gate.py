#!/usr/bin/env python3
"""SDD_Pro — CLI de la gate de livraison fondée sur des preuves (audit 2026-11-07).

Sous-commandes :
    authorize --feat-number N --workflow W [--run-id R] [--json]
        exit 0 autorisé ; exit 2 bloqué (ERROR 3L ``[DELIVERY_GATE_BLOCKED]``).
    requirements --workflow W [--json]
        liste les checks obligatoires du workflow (SSoT
        ``sdd_lib.delivery_gate.WORKFLOW_REQUIREMENTS``).
    record-spec --feat-number N [--report PATH] [--run-id R]
        LIT le rapport du reviewer spec-compliance
        (``workspace/.sys/.validation/{n}-spec-compliance.json``) et enregistre
        ``check='spec_compliance'`` — passé seulement si verdict GREEN, ou
        YELLOW sans finding au niveau ``fail_on`` ou au-dessus, et ≥ 1 AC.
    record-security --feat-number N [--report PATH] [--run-id R]
        LIT le rapport de ``security-reviewer``
        (``workspace/.sys/.validation/{n}-security-scan.json``) et enregistre
        ``check='security'`` — passé seulement si SecurityMode full, verdict
        GREEN/YELLOW, 0 finding ≥ ``SecurityFailOn`` ni hard-blocking, et chaque
        finding grave PROUVÉ (fichier réel sous ``workspace/src`` + snippet
        présent dans ce fichier). Refus : ``[SECURITY_RED]`` /
        ``[SECURITY_FINDING_UNPROVEN]``. Contre-vérification : un finding
        bloquant réfuté avec preuve par ``adversarial-reviewer``
        (``{n}-adversarial.json``, lié par ``security_report_sha256``) sort du
        compte — ``[SECURITY_FINDING_REFUTED]``, tracé (cf. delivery-gates.md).
    security-blockers --feat-number N [--report PATH]
        LECTURE SEULE : findings bloquants à contre-vérifier + sha256 du rapport
        (entrée de ``adversarial-reviewer``). N'enregistre aucune preuve.
    record-readiness --feat-number N [--run-id R]
        EXÉCUTE ``validate_readiness.py --json`` et enregistre
        ``check='readiness'`` sur l'empreinte des entrées (FEAT, US, mockups,
        stack.md, constitution). Un NO-GO ne se lève que par un changement des
        entrées (même règle d'instabilité que build/tests).

Volontairement ABSENT : toute sous-commande acceptant ``passed`` /
``exit_code`` en argument, et tout flag force / allow-warn. Les variables
``SDD_ALLOW_*`` / ``SDD_BYPASS_*`` / ``SDD_FORCE*`` sont ignorées ; leur
présence est consignée (raison + ``delivery-gate.jsonl``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sdd_lib import delivery_gate as dg  # noqa: E402
from sdd_lib.exit_codes import CORRECTIBLE, FAIL_FAST, INFRA_BLOCKED, SUCCESS  # noqa: E402
from sdd_lib.paths import repo_root, workspace_root  # noqa: E402

#: Exit « bloqué » du contrat (= CORRECTIBLE : corriger puis re-vérifier).
EXIT_BLOCKED = CORRECTIBLE

_SEVERITIES = ("minor", "moderate", "serious", "critical")


def _err(msg: str) -> None:
    sys.stderr.write(msg.rstrip("\n") + "\n")


# ---------------------------------------------------------------------------
# authorize / requirements
# ---------------------------------------------------------------------------

def cmd_authorize(args: argparse.Namespace) -> int:
    dec = dg.authorize_delivery(feat_n=args.feat_number, workflow=args.workflow,
                                run_id=args.run_id, project_roots=dg.default_project_roots())
    if args.json:
        print(json.dumps(dec.to_dict(), ensure_ascii=False, indent=2))
    if dec.allowed:
        if not args.json:
            print(f"delivery-gate feat {args.feat_number} workflow {args.workflow} : autorisé "
                  f"({', '.join(dec.required)})")
        for r in dec.reasons:
            _err(f"WARN: {r}")
        return SUCCESS
    _err(dg.format_error_3l(dec, args.feat_number))
    return EXIT_BLOCKED


def cmd_requirements(args: argparse.Namespace) -> int:
    req = dg.WORKFLOW_REQUIREMENTS.get(args.workflow)
    if req is None:
        _err(f"ERROR: delivery-gate requirements failed\n"
             f"CAUSE: [{dg.ERROR_CLASS}] workflow inconnu {args.workflow!r}\n"
             f"FIX: utiliser l'un de {', '.join(sorted(dg.WORKFLOW_REQUIREMENTS))}")
        return EXIT_BLOCKED
    if args.json:
        print(json.dumps({"workflow": args.workflow, "required": list(req)}))
    else:
        print("\n".join(req))
    return SUCCESS


# ---------------------------------------------------------------------------
# record-spec
# ---------------------------------------------------------------------------

def _normalize_verdict(raw: object) -> str:
    # spec-compliance-reviewer émet GREEN / WARN / RED (« 🟡 WARN ») : WARN est le
    # YELLOW du gate (audit 2026-11-07, FEAT 18 — lu UNKNOWN donc refusé à tort).
    m = re.search(r"GREEN|YELLOW|WARN|RED", str(raw or "").upper())
    if not m:
        return "UNKNOWN"
    return "YELLOW" if m.group(0) == "WARN" else m.group(0)


def evaluate_spec_report(payload: dict, feat_n: int) -> tuple[bool, dict]:
    """Évalue un rapport spec-compliance (format réel : summary.verdict / issues)."""
    summary = payload.get("summary") or {}
    config = payload.get("config") or {}
    verdict = _normalize_verdict(summary.get("verdict"))
    fail_on = str(config.get("fail_on") or "serious").lower()
    if fail_on not in _SEVERITIES:
        fail_on = "serious"
    issues = summary.get("issues") or {}
    blocking = sum(int(issues.get(s, 0) or 0) for s in _SEVERITIES[_SEVERITIES.index(fail_on):])
    total_acs = int(summary.get("total_acs", 0) or 0)
    details = {"verdict": verdict, "fail_on": fail_on, "issues": issues,
               "blocking_findings": blocking, "total_acs": total_acs,
               "verified": summary.get("verified"), "report_feat": payload.get("feat")}
    reason = None
    try:
        report_feat = int(payload.get("feat"))
    except (TypeError, ValueError):
        report_feat = None
    if report_feat != feat_n:
        reason = f"rapport de la FEAT {payload.get('feat')!r}, attendu {feat_n}"
    elif verdict not in ("GREEN", "YELLOW"):
        reason = f"verdict {verdict}"
    elif blocking:
        reason = f"{blocking} finding(s) ≥ {fail_on}"
    elif total_acs <= 0:
        reason = "0 AC vérifiée — conformité vide"
    if reason:
        details["reason"] = reason
    return reason is None, details


def cmd_record_spec(args: argparse.Namespace) -> int:
    root = repo_root()
    ws = workspace_root(root)
    report = Path(args.report) if args.report else (
        ws / ".sys" / ".validation" / f"{args.feat_number}-spec-compliance.json")
    if not report.is_absolute():
        report = (root / report).resolve()
    ignored = dg.note_ignored_bypass_env("delivery_gate.py:record-spec", feat_n=args.feat_number)
    exit_code = 0
    try:
        raw = report.read_bytes()
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError("JSON racine non objet")
        passed, details = evaluate_spec_report(payload, args.feat_number)
        details["report_sha256"] = hashlib.sha256(raw).hexdigest()
    except (OSError, ValueError) as e:
        passed, exit_code = False, 1
        details = {"reason": f"rapport illisible : {type(e).__name__}: {e}"}
    details.update({"report": str(report), "ignored_bypass_env": ignored})
    try:
        ev = dg._record_evidence(  # noqa: SLF001 — producteur légitime
            feat_n=args.feat_number, check="spec_compliance", run_id=args.run_id,
            passed=passed, exit_code=exit_code, command=f"read {report.name}", details=details,
            tree_hash=dg.compute_tree_hash(dg.default_project_roots(root)),
            producer="delivery_gate.py:record-spec")
    except Exception as e:  # noqa: BLE001
        _err(f"ERROR: delivery-gate record-spec feat {args.feat_number} failed\n"
             f"CAUSE: [INFRA_BLOCKED] {type(e).__name__}: {e}\n"
             f"FIX: vérifier console.db et la clé ~/.sdd/{dg.KEY_FILENAME}")
        return INFRA_BLOCKED
    print(json.dumps({"check": "spec_compliance", "passed": passed, "evidence_id": ev,
                      "verdict": details.get("verdict")}, ensure_ascii=False))
    if passed:
        return SUCCESS
    _err(f"ERROR: delivery-gate record-spec feat {args.feat_number} failed\n"
         f"CAUSE: [SPEC_COMPLIANCE_RED] {details.get('reason')}\n"
         f"FIX: corriger les AC non conformes puis relancer le reviewer spec-compliance")
    return EXIT_BLOCKED


# ---------------------------------------------------------------------------
# record-security
# ---------------------------------------------------------------------------

#: Classes hard-blocking (security-reviewer.md §7.3) — bloquantes à toute sévérité.
SECURITY_HARD_BLOCKING: frozenset[str] = frozenset({
    "SEC_SECRET_HARDCODED", "SEC_SQL_INJECTION", "SEC_COMMAND_INJECTION",
    "SEC_BROKEN_AUTHZ", "SEC_BROKEN_AUTHN", "SEC_DESERIALIZATION_UNSAFE",
    "SEC_JWT_MISCONFIG", "SEC_SSRF_RISK",
})

#: Sévérités dont chaque finding doit être prouvé contre le code réel.
_PROOF_SEVERITIES = ("serious", "critical")

SECURITY_MODE_REQUIRED_REASON = ("/sdd-full exige la revue sécurité — mettre SecurityMode: full "
                                 "ou utiliser /sdd-poc")


def _norm_ws(text: object) -> str:
    """Espaces consécutifs ramenés à un, extrémités retirées."""
    return " ".join(str(text or "").split())


def _sec_class(item: dict) -> str:
    return re.sub(r"[\[\]\s]", "", str(item.get("class") or "")).upper()


def _bucket(issues: dict, sev: str) -> tuple[int, list[dict]]:
    """(nombre de findings, items visibles) d'une sévérité — tolère dict ou liste."""
    raw = issues.get(sev)
    if isinstance(raw, list):
        items = raw
        count = len(raw)
    elif isinstance(raw, dict):
        items = raw.get("items") or []
        count = 0
        for key in ("count", "total_in_bucket"):
            try:
                count = max(count, int(raw.get(key) or 0))
            except (TypeError, ValueError):
                pass
    else:
        items, count = [], 0
    items = [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
    return max(count, len(items)), items


def _src_has_files(src: Path) -> bool:
    return src.is_dir() and any(True for _ in dg._iter_files(src, dg.EXCLUDED_DIRS))  # noqa: SLF001


def _prove_finding(item: dict, root: Path, src: Path) -> str | None:
    """None si le finding est ancré dans le code réel, sinon la raison du refus."""
    raw = item.get("file")
    if not isinstance(raw, str) or not raw.strip():
        return "champ file absent"
    rel = raw.strip().replace("\\", "/")
    if ".." in rel.split("/"):
        return f"chemin {raw!r} refusé ('..')"
    p = Path(rel)
    cand = p if p.is_absolute() else root / p
    try:
        resolved = cand.resolve()
        src_resolved = src.resolve()
        resolved.relative_to(src_resolved)
    except (ValueError, OSError):
        return f"fichier {raw!r} hors de workspace/src"
    if not resolved.is_file():
        return f"fichier {raw!r} introuvable"
    snippet = _norm_ws(item.get("snippet"))
    if not snippet:
        return "snippet vide"
    try:
        text = resolved.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return f"fichier {raw!r} illisible ({e})"
    if snippet not in _norm_ws(text):
        return f"snippet absent de {raw!r}"
    return None


# ---------------------------------------------------------------------------
# Contre-vérification adversariale des findings bloquants (phase 2, 2026-12-11)
# ---------------------------------------------------------------------------

#: Confiance minimale d'une réfutation ``adversarial-reviewer``.
REFUTATION_MIN_CONFIDENCE = 0.8

#: Classes qu'aucune réfutation ne retire du compte bloquant.
#: - SEC_SECRET_HARDCODED : la vulnérabilité EST la présence du littéral dans
#:   le code (et dans l'historique) ; aucun contrôle ailleurs ne la neutralise —
#:   seule la rotation + l'externalisation la corrige.
#: - SEC_SQL_INJECTION : la gate vérifie qu'un snippet de preuve existe, pas le
#:   flux de données ; un « paramétrage » cité ailleurs ne prouve pas que la
#:   concaténation signalée est sûre, l'impact est maximal et le correctif
#:   (requête paramétrée) coûte moins qu'un argumentaire.
#: Les 6 autres classes hard-blocking (authz/authn, SSRF, JWT, désérialisation,
#: commande) dépendent d'un contrôle situé AILLEURS (garde, allow-list,
#: validation) qu'une preuve citée peut effectivement montrer.
SECURITY_NEVER_REFUTABLE: frozenset[str] = frozenset({"SEC_SECRET_HARDCODED",
                                                     "SEC_SQL_INJECTION"})


def _norm_file(raw: object) -> str:
    s = str(raw or "").strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def _finding_key(item: dict) -> tuple[str, str, str]:
    """Identité d'un finding : classe + fichier + snippet normalisés."""
    return _sec_class(item), _norm_file(item.get("file")), _norm_ws(item.get("snippet"))


def _security_config(payload: dict) -> tuple[str, str, tuple[str, ...]]:
    config = payload.get("config") if isinstance(payload.get("config"), dict) else {}
    mode = str(config.get("SecurityMode") or "full").strip().lower()
    fail_on = str(config.get("SecurityFailOn") or "critical").strip().lower()
    if fail_on not in _SEVERITIES:
        fail_on = "critical"
    return mode, fail_on, _SEVERITIES[_SEVERITIES.index(fail_on):]


def blocking_security_items(payload: dict) -> list[dict]:
    """Findings VISIBLES bloquants (≥ ``SecurityFailOn`` ou hard-blocking)."""
    _, _, blocking_sevs = _security_config(payload)
    issues = payload.get("issues") if isinstance(payload.get("issues"), dict) else {}
    out: list[dict] = []
    for sev in _SEVERITIES:
        for item in _bucket(issues, sev)[1]:
            if sev in blocking_sevs or _sec_class(item) in SECURITY_HARD_BLOCKING:
                out.append({"severity": sev, "class": item.get("class"),
                            "file": item.get("file"), "line": item.get("line"),
                            "snippet": item.get("snippet"),
                            "refutable": _sec_class(item) not in SECURITY_NEVER_REFUTABLE})
    return out


def load_adversarial(path: Path, feat_n: int,
                     report_sha256: str | None) -> tuple[dict | None, dict]:
    """(payload, état) du rapport adversarial — fail-closed sur toute anomalie.

    ``état.status`` : ``absent`` | ``ignored`` (avec ``reason``) | ``used``.
    Utilisable seulement si son ``security_report_sha256`` = empreinte du
    rapport sécurité effectivement lu.
    """
    state: dict = {"path": str(path)}
    if not path.is_file():
        state["status"] = "absent"
        return None, state
    state["status"] = "ignored"
    if not report_sha256:
        state["reason"] = "empreinte du rapport sécurité inconnue"
        return None, state
    try:
        adv = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError) as e:
        state["reason"] = f"JSON adversarial invalide : {type(e).__name__}: {e}"
        return None, state
    if not isinstance(adv, dict):
        state["reason"] = "JSON adversarial invalide : racine non objet"
        return None, state
    got = str(adv.get("security_report_sha256") or "").strip().lower()
    if got != report_sha256.lower():
        state["reason"] = (f"security_report_sha256 {got[:12] or 'absent'}… ≠ rapport lu "
                           f"{report_sha256[:12]}… (contre-vérification périmée)")
        return None, state
    raw_feat = adv.get("feat", adv.get("FEAT"))
    m = re.match(r"\s*(\d+)", str(raw_feat)) if raw_feat is not None else None
    if m and int(m.group(1)) != feat_n:
        state["reason"] = f"rapport adversarial de la FEAT {raw_feat!r}, attendu {feat_n}"
        return None, state
    for key in ("security_verifications", "security_missed"):
        if adv.get(key) is not None and not isinstance(adv.get(key), list):
            state["reason"] = f"{key} n'est pas une liste"
            return None, state
    state["status"] = "used"
    return adv, state


def _refutation_problem(v: dict, root: Path, src: Path) -> str | None:
    """None si la vérification réfute valablement son finding, sinon la raison."""
    if v.get("refuted") is not True:
        return "refuted ≠ true"
    conf = v.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)):
        return "confidence non numérique"
    if not REFUTATION_MIN_CONFIDENCE <= conf <= 1:
        return f"confidence {conf} hors [{REFUTATION_MIN_CONFIDENCE}, 1]"
    if not str(v.get("argument") or "").strip():
        return "argument absent"
    proof = v.get("proof")
    if not isinstance(proof, dict):
        return "preuve absente"
    why = _prove_finding(proof, root, src)
    return f"preuve invalide : {why}" if why else None


def evaluate_security_report(payload: dict, feat_n: int, root: Path, *,
                             report_sha256: str | None = None,
                             adversarial_path: Path | None = None) -> tuple[bool, dict]:
    """Évalue un rapport security-reviewer (security-reviewer.md §7-§8).

    Passé ssi : FEAT du rapport = ``feat_n`` ; ``SecurityMode`` ni off ni manual ;
    verdict GREEN/YELLOW ; ``blocking_findings`` (≥ ``SecurityFailOn`` + toute
    classe hard-blocking) = 0 ; ``unproven_findings`` = 0 (chaque finding
    serious/critical/hard-blocking pointe un fichier réel sous ``workspace/src``
    contenant son snippet) ; ``scan.files_scanned`` > 0 si des sources existent.
    Fail-closed : un finding grave non prouvé invalide le rapport.

    Contre-vérification (phase 2) : si ``{n}-adversarial.json`` porte le
    ``security_report_sha256`` du rapport lu (``report_sha256``), un finding
    bloquant VISIBLE est retiré du compte ssi une ``security_verifications[]``
    de même classe + fichier + snippet normalisés le réfute (``refuted`` true,
    ``confidence`` ≥ 0.8, preuve ancrée sous ``workspace/src``) et que sa classe
    n'est pas dans ``SECURITY_NEVER_REFUTABLE``. Un ``security_missed[]``
    prouvé et bloquant s'AJOUTE au compte. Verdict RED + ≥ 1 réfutation + 0
    bloquant restant → verdict effectif YELLOW (``verdict_reported`` garde RED).
    """
    src = workspace_root(root) / "src"
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    scan = payload.get("scan") if isinstance(payload.get("scan"), dict) else {}
    issues = payload.get("issues") if isinstance(payload.get("issues"), dict) else {}
    verdict = _normalize_verdict(summary.get("verdict"))
    mode, fail_on, blocking_sevs = _security_config(payload)

    adv_path = adversarial_path or (workspace_root(root) / ".sys" / ".validation"
                                    / f"{feat_n}-adversarial.json")
    adv, adv_state = load_adversarial(adv_path, feat_n, report_sha256)
    verifs: dict[tuple[str, str, str], list[dict]] = {}
    for v in (adv or {}).get("security_verifications") or []:
        if isinstance(v, dict) and isinstance(v.get("finding"), dict):
            verifs.setdefault(_finding_key(v["finding"]), []).append(v)
    matched_keys: set[tuple[str, str, str]] = set()
    refuted: list[dict] = []
    rejected: list[dict] = []

    blocking = 0
    unproven: list[dict] = []
    counts: dict[str, int] = {}
    reported_keys: set[tuple[str, str, str]] = set()
    for sev in _SEVERITIES:
        count, items = _bucket(issues, sev)
        counts[sev] = count
        if sev in blocking_sevs:
            blocking += count
        for item in items:
            cls = _sec_class(item)
            hard = cls in SECURITY_HARD_BLOCKING
            key = _finding_key(item)
            reported_keys.add(key)
            if hard and sev not in blocking_sevs:
                blocking += 1
            why = None
            if hard or sev in _PROOF_SEVERITIES:
                why = _prove_finding(item, root, src)
                if why:
                    unproven.append({"severity": sev, "class": item.get("class"),
                                     "file": item.get("file"), "line": item.get("line"),
                                     "reason": why})
            if not (hard or sev in blocking_sevs) or key not in verifs:
                continue
            matched_keys.add(key)
            cands = verifs[key]
            ident = {"severity": sev, "class": item.get("class"), "file": item.get("file"),
                     "line": item.get("line")}
            if cls in SECURITY_NEVER_REFUTABLE:
                problem = f"classe [{cls}] non réfutable"
            elif why:
                problem = f"finding non prouvé ({why}) — réfutation sans objet"
            elif any(c.get("refuted") is False for c in cands):
                problem = "vérifications contradictoires (refuted false présent)"
            else:
                problems = [_refutation_problem(c, root, src) for c in cands]
                ok_idx = next((i for i, p in enumerate(problems) if p is None), None)
                if ok_idx is not None:
                    c = cands[ok_idx]
                    blocking -= 1
                    refuted.append({**ident, "confidence": c.get("confidence"),
                                    "argument": str(c.get("argument"))[:500],
                                    "proof": {"file": c["proof"].get("file"),
                                              "line": c["proof"].get("line"),
                                              "snippet": _norm_ws(c["proof"].get("snippet"))[:300]}})
                    continue
                problem = "; ".join(p for p in problems if p)
            if any(c.get("refuted") is True for c in cands):
                rejected.append({**ident, "reason": problem})

    missed: list[dict] = []
    missed_ignored: list[dict] = []
    for m_item in (adv or {}).get("security_missed") or []:
        if not isinstance(m_item, dict):
            continue
        sev = str(m_item.get("severity") or "").strip().lower()
        ident = {"severity": sev, "class": m_item.get("class"), "file": m_item.get("file"),
                 "line": m_item.get("line")}
        if _finding_key(m_item) in reported_keys:
            missed_ignored.append({**ident, "reason": "déjà rapporté par security-reviewer"})
        elif not (sev in blocking_sevs or _sec_class(m_item) in SECURITY_HARD_BLOCKING):
            missed_ignored.append({**ident, "reason": f"sous le seuil {fail_on}"})
        elif why := _prove_finding(m_item, root, src):
            missed_ignored.append({**ident, "reason": f"non prouvé : {why}"})
        else:
            blocking += 1
            missed.append(ident)
    if adv is not None:
        adv_state["unmatched_verifications"] = sum(
            len(v) for k, v in verifs.items() if k not in matched_keys)
    try:
        files_scanned = int(scan.get("files_scanned") or 0)
    except (TypeError, ValueError):
        files_scanned = 0
    src_has_files = _src_has_files(src)

    raw_feat = payload.get("FEAT", payload.get("feat"))
    m = re.match(r"\s*(\d+)", str(raw_feat)) if raw_feat is not None else None
    report_feat = int(m.group(1)) if m else None

    verdict_reported = verdict
    if verdict == "RED" and refuted and blocking == 0 and not unproven:
        # Règle : le RED du reviewer ne tenait qu'aux findings réfutés avec
        # preuve → verdict effectif YELLOW (jamais GREEN : il reste un
        # désaccord tracé que le Tech Lead doit pouvoir relire).
        verdict = "YELLOW"
    details = {"verdict": verdict, "verdict_reported": verdict_reported,
               "security_mode": mode, "fail_on": fail_on,
               "issues": counts, "blocking_findings": blocking,
               "unproven_findings": len(unproven), "unproven": unproven[:20],
               "files_scanned": files_scanned, "src_has_files": src_has_files,
               "report_feat": raw_feat, "error_class": "SECURITY_RED",
               "adversarial": adv_state,
               "refuted_findings": refuted, "refutations_rejected": rejected[:20],
               "missed_findings": missed, "missed_ignored": missed_ignored[:20]}
    if verdict != verdict_reported:
        details["verdict_note"] = (f"{verdict_reported}→{verdict} : {len(refuted)} finding(s) "
                                   f"bloquant(s) réfuté(s) avec preuve "
                                   f"[SECURITY_FINDING_REFUTED], 0 restant")
    reason = None
    if report_feat != feat_n:
        reason = f"rapport de la FEAT {raw_feat!r}, attendu {feat_n}"
    elif mode in ("off", "manual"):
        reason = f"SecurityMode={mode} : {SECURITY_MODE_REQUIRED_REASON}"
    elif verdict not in ("GREEN", "YELLOW"):
        reason = f"verdict {verdict}"
    elif blocking:
        reason = f"{blocking} finding(s) ≥ {fail_on} ou hard-blocking"
        if missed:
            reason += f" (dont {len(missed)} manqué(s) prouvé(s) par adversarial-reviewer)"
    elif unproven:
        first = unproven[0]
        details["error_class"] = "SECURITY_FINDING_UNPROVEN"
        reason = (f"{len(unproven)} finding(s) grave(s) non prouvé(s) — "
                  f"{first['class']} {first['file']}:{first['line']} : {first['reason']}")
    elif src_has_files and files_scanned <= 0:
        reason = "scan.files_scanned = 0 alors que workspace/src contient des sources"
    if reason and adv_state.get("status") == "ignored":
        reason += f" — contre-vérification adversariale ignorée : {adv_state.get('reason')}"
    if reason:
        details["reason"] = reason
    return reason is None, details


def _configured_security_mode(root: Path) -> str | None:
    try:
        from sdd_lib.project_config import read_project_config
        return str(read_project_config(root, keys=("SecurityMode",)).get("SecurityMode")
                   or "").strip().lower() or None
    except Exception:  # noqa: BLE001 — indicatif seulement (message de refus)
        return None


def _audit_counter_verification(feat_n: int, details: dict) -> None:
    """Trace (delivery-gate.jsonl) toute réfutation appliquée, tout manqué compté
    et toute contre-vérification ignorée — jamais silencieux."""
    common = {"producer": "delivery_gate.py:record-security", "feat_n": feat_n,
              "report_sha256": details.get("report_sha256")}
    adv = details.get("adversarial") or {}
    if details.get("refuted_findings"):
        dg.audit_event("security_finding_refuted", error_class="SECURITY_FINDING_REFUTED",
                       refuted=details["refuted_findings"],
                       verdict_reported=details.get("verdict_reported"),
                       verdict=details.get("verdict"), **common)
    if details.get("missed_findings"):
        dg.audit_event("security_finding_missed_counted", missed=details["missed_findings"],
                       **common)
    if adv.get("status") == "ignored":
        dg.audit_event("security_counter_verification_ignored", reason=adv.get("reason"),
                       **common)


def cmd_security_blockers(args: argparse.Namespace) -> int:
    """Liste (lecture seule) les findings bloquants à contre-vérifier + sha256."""
    root = repo_root()
    report = Path(args.report) if args.report else (
        workspace_root(root) / ".sys" / ".validation" / f"{args.feat_number}-security-scan.json")
    if not report.is_absolute():
        report = (root / report).resolve()
    try:
        raw = report.read_bytes()
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError("JSON racine non objet")
    except (OSError, ValueError) as e:
        _err(f"ERROR: delivery-gate security-blockers feat {args.feat_number} failed\n"
             f"CAUSE: [SECURITY_RED] rapport illisible : {type(e).__name__}: {e}\n"
             f"FIX: relancer security-reviewer (rapport {report.name} absent ou invalide)")
        return EXIT_BLOCKED
    items = blocking_security_items(payload)
    print(json.dumps({"feat": args.feat_number, "report": str(report),
                      "security_report_sha256": hashlib.sha256(raw).hexdigest(),
                      "min_confidence": REFUTATION_MIN_CONFIDENCE,
                      "never_refutable": sorted(SECURITY_NEVER_REFUTABLE),
                      "blocking_total": len(items), "blocking": items},
                     ensure_ascii=False, indent=2))
    return SUCCESS


def cmd_record_security(args: argparse.Namespace) -> int:
    root = repo_root()
    ws = workspace_root(root)
    report = Path(args.report) if args.report else (
        ws / ".sys" / ".validation" / f"{args.feat_number}-security-scan.json")
    if not report.is_absolute():
        report = (root / report).resolve()
    ignored = dg.note_ignored_bypass_env("delivery_gate.py:record-security",
                                         feat_n=args.feat_number)
    exit_code = 0
    try:
        raw = report.read_bytes()
        payload = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(payload, dict):
            raise ValueError("JSON racine non objet")
        sha = hashlib.sha256(raw).hexdigest()
        adv_path = Path(args.adversarial) if args.adversarial else None
        if adv_path is not None and not adv_path.is_absolute():
            adv_path = (root / adv_path).resolve()
        passed, details = evaluate_security_report(payload, args.feat_number, root,
                                                   report_sha256=sha,
                                                   adversarial_path=adv_path)
        details["report_sha256"] = sha
        _audit_counter_verification(args.feat_number, details)
    except (OSError, ValueError) as e:
        passed, exit_code = False, 1
        reason = f"rapport illisible : {type(e).__name__}: {e}"
        mode = _configured_security_mode(root)
        if mode in ("off", "manual"):
            reason = f"SecurityMode={mode} : {SECURITY_MODE_REQUIRED_REASON} ({reason})"
        details = {"reason": reason, "error_class": "SECURITY_RED"}
    details.update({"report": str(report), "ignored_bypass_env": ignored})
    try:
        ev = dg._record_evidence(  # noqa: SLF001 — producteur légitime
            feat_n=args.feat_number, check="security", run_id=args.run_id,
            passed=passed, exit_code=exit_code, command=f"read {report.name}", details=details,
            tree_hash=dg.compute_tree_hash(dg.default_project_roots(root)),
            producer="delivery_gate.py:record-security")
    except Exception as e:  # noqa: BLE001
        _err(f"ERROR: delivery-gate record-security feat {args.feat_number} failed\n"
             f"CAUSE: [INFRA_BLOCKED] {type(e).__name__}: {e}\n"
             f"FIX: vérifier console.db et la clé ~/.sdd/{dg.KEY_FILENAME}")
        return INFRA_BLOCKED
    print(json.dumps({"check": "security", "passed": passed, "evidence_id": ev,
                      "verdict": details.get("verdict"),
                      "blocking_findings": details.get("blocking_findings"),
                      "unproven_findings": details.get("unproven_findings")},
                     ensure_ascii=False))
    if passed:
        return SUCCESS
    if details.get("error_class") == "SECURITY_FINDING_UNPROVEN":
        _err(f"ERROR: delivery-gate record-security feat {args.feat_number} failed\n"
             f"CAUSE: [SECURITY_FINDING_UNPROVEN] {details.get('reason')}\n"
             f"FIX: relancer security-reviewer — tout finding grave cite un fichier sous "
             f"workspace/src/, la ligne exacte et un snippet copié tel quel")
    else:
        _err(f"ERROR: delivery-gate record-security feat {args.feat_number} failed\n"
             f"CAUSE: [SECURITY_RED] {details.get('reason')}\n"
             f"FIX: corriger les findings bloquants puis relancer security-reviewer "
             f"(SecurityMode: full requis par /sdd-full et /sdd-review)")
    return EXIT_BLOCKED


# ---------------------------------------------------------------------------
# record-readiness
# ---------------------------------------------------------------------------

def _run_readiness(feat_n: int) -> tuple[int, dict, str]:
    """EXÉCUTE validate_readiness.py --json ; retourne (exit, payload, commande)."""
    script = Path(__file__).resolve().parent / "validate_readiness.py"
    cmd = [sys.executable, str(script), "--feat-number", str(feat_n), "--json"]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=300)
    try:
        payload = json.loads(proc.stdout or "{}")
        if not isinstance(payload, dict):
            payload = {}
    except ValueError:
        payload = {}
    if not payload:
        payload = {"decision": "UNKNOWN", "stderr_tail": (proc.stderr or "")[-800:]}
    return proc.returncode, payload, f"validate_readiness.py --feat-number {feat_n} --json"


def cmd_record_readiness(args: argparse.Namespace) -> int:
    ignored = dg.note_ignored_bypass_env("delivery_gate.py:record-readiness",
                                         feat_n=args.feat_number)
    before = dg.compute_readiness_hash(args.feat_number)
    try:
        exit_code, payload, command = _run_readiness(args.feat_number)
    except (OSError, subprocess.SubprocessError) as e:
        exit_code, payload, command = 126, {"decision": "UNKNOWN", "error": str(e)}, \
            "validate_readiness.py"
    after = dg.compute_readiness_hash(args.feat_number)
    decision = str(payload.get("decision", "UNKNOWN")).upper()
    details = {"decision": decision, "errors": payload.get("errors", []),
               "warnings": len(payload.get("warnings", []) or []),
               "inputs": [p.name for p in dg.readiness_inputs(args.feat_number)],
               "ignored_bypass_env": ignored}
    passed = exit_code == 0 and decision in ("GO", "WARN")
    if before != after:
        passed = False
        details["reason"] = "entrées FEAT/US modifiées pendant la validation"
    elif not passed:
        details["reason"] = f"readiness {decision} (exit {exit_code})"
    try:
        ev = dg._record_evidence(  # noqa: SLF001 — producteur légitime
            feat_n=args.feat_number, check="readiness", run_id=args.run_id, passed=passed,
            exit_code=exit_code, command=command, details=details, tree_hash=after,
            producer="delivery_gate.py:record-readiness")
    except Exception as e:  # noqa: BLE001
        _err(f"ERROR: delivery-gate record-readiness feat {args.feat_number} failed\n"
             f"CAUSE: [INFRA_BLOCKED] {type(e).__name__}: {e}\n"
             f"FIX: vérifier console.db et la clé ~/.sdd/{dg.KEY_FILENAME}")
        return INFRA_BLOCKED
    print(json.dumps({"check": "readiness", "passed": passed, "decision": decision,
                      "evidence_id": ev}, ensure_ascii=False))
    if passed:
        return SUCCESS
    _err(f"ERROR: delivery-gate record-readiness feat {args.feat_number} failed\n"
         f"CAUSE: [READINESS_NO_GO] {details.get('reason')}\n"
         f"FIX: corriger la FEAT / les US (seul un changement des entrées lève un NO-GO)")
    return EXIT_BLOCKED


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Gate de livraison fondée sur des preuves.")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("authorize", help="décision de livraison (0 autorisé, 2 bloqué)")
    a.add_argument("--feat-number", type=int, required=True)
    a.add_argument("--workflow", required=True)
    a.add_argument("--run-id", default=None)
    a.add_argument("--json", action="store_true")
    a.set_defaults(func=cmd_authorize)

    r = sub.add_parser("requirements", help="checks obligatoires d'un workflow")
    r.add_argument("--workflow", required=True)
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=cmd_requirements)

    s = sub.add_parser("record-spec", help="lit le rapport spec-compliance du reviewer")
    s.add_argument("--feat-number", type=int, required=True)
    s.add_argument("--report", default=None)
    s.add_argument("--run-id", default=None)
    s.set_defaults(func=cmd_record_spec)

    c = sub.add_parser("record-security", help="lit et prouve le rapport security-reviewer")
    c.add_argument("--feat-number", type=int, required=True)
    c.add_argument("--report", default=None)
    c.add_argument("--run-id", default=None)
    c.add_argument("--adversarial", default=None,
                   help="contre-vérification (défaut : {n}-adversarial.json)")
    c.set_defaults(func=cmd_record_security)

    b = sub.add_parser("security-blockers",
                       help="liste les findings bloquants à contre-vérifier (lecture seule)")
    b.add_argument("--feat-number", type=int, required=True)
    b.add_argument("--report", default=None)
    b.set_defaults(func=cmd_security_blockers)

    d = sub.add_parser("record-readiness", help="exécute validate_readiness.py")
    d.add_argument("--feat-number", type=int, required=True)
    d.add_argument("--run-id", default=None)
    d.set_defaults(func=cmd_record_readiness)
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return int(args.func(args))
    except dg.DeliveryGateError as e:
        _err(f"ERROR: delivery-gate {args.cmd} failed\n"
             f"CAUSE: [INFRA_BLOCKED] {e}\nFIX: vérifier ~/.sdd/{dg.KEY_FILENAME}")
        return INFRA_BLOCKED if args.cmd != "authorize" else EXIT_BLOCKED
    except KeyboardInterrupt:
        return FAIL_FAST


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""SDD_Pro PreCompact hook — instantané déterministe de l'état des runs.

Problème (2026-12-11) : `session_start` réinjecte après une compaction une
bannière **statique** (byte-identique, cache-friendly — cf. son docstring).
En plein `/sdd-full`, l'orchestrateur perdait donc l'état du run (FEAT,
run_id, phase courante, phases faites, erreurs récentes) sauf s'il pensait à
lancer `/sdd-status`.

Correctif (idée reprise d'ECC, mais **déterministe** : 0 token, aucun LLM) :
juste avant la compaction, ce hook lit `console.db` en lecture seule
(`sdd_lib.console_db.connect_ro`) et écrit un instantané Markdown borné
(≤ `MAX_SNAPSHOT_BYTES` = 4 Ko, UTF-8) dans
`workspace/.sys/.context/resume-snapshot.md`. Pour chaque run `running`
(au plus `MAX_RUNS` = 3, les plus récents) : FEAT + run_id, commande + phase
courante, tableau phase → statut, dernières erreurs (events en échec, 5 au
plus, tronquées) et la commande de reprise exacte (`/sdd-full {n} --resume`).

`session_start` (source `compact` uniquement) relit ce fichier s'il a moins
de 24 h et l'ajoute APRÈS la bannière statique — les sessions
`startup|resume|clear` restent byte-identiques.

Sans base ou sans run actif : un instantané « aucun run actif » est écrit
(il écrase un éventuel instantané précédent, qui serait sinon réinjecté à
tort). Les runs ouverts par les hooks (`command='hook'`) sont ignorés.

Jamais bloquant : module listé dans `_hook.INFORMATIONAL_HOOKS` (crash →
exit 0) et `main()` avale lui-même toute erreur. Aucune sortie stdout.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sdd_lib.exit_codes import SUCCESS  # noqa: E402

#: Plafond de l'instantané (octets UTF-8).
MAX_SNAPSHOT_BYTES = 4096
#: Nombre maximal de runs `running` décrits.
MAX_RUNS = 3
#: Nombre maximal d'erreurs récentes par run.
MAX_ERRORS = 5
#: Longueur maximale d'une ligne d'erreur (caractères).
MAX_ERROR_CHARS = 160
#: Nom du fichier sous `workspace/.sys/.context/`.
SNAPSHOT_NAME = "resume-snapshot.md"
#: Marqueur machine en 1re ligne (lu par `session_start`).
MARKER_PREFIX = "<!-- sdd-resume-snapshot runs="

_FAIL_STATUSES = ("fail", "failed", "red", "error", "blocked")
_TRUNC_NOTE = "\n…(instantané tronqué à 4 Ko — `/sdd-status` pour le détail)\n"


def snapshot_path(repo_root_path: Path | None = None) -> Path:
    """`workspace/.sys/.context/resume-snapshot.md` (helpers `sdd_lib.paths`)."""
    from sdd_lib.paths import project_root_for_hook, workspace_root
    root = repo_root_path if repo_root_path is not None else project_root_for_hook()
    return workspace_root(root) / ".sys" / ".context" / SNAPSHOT_NAME


def _db_path(repo_root_path: Path | None = None) -> Path:
    from sdd_lib.paths import console_db_path, project_root_for_hook
    root = repo_root_path if repo_root_path is not None else project_root_for_hook()
    return console_db_path(root)


def _short(text: Any, limit: int = MAX_ERROR_CHARS) -> str:
    s = " ".join(str(text).split())
    s = s.replace("|", "/")
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _error_text(event_type: str, payload_json: str | None) -> str:
    """Message lisible d'un event en échec : champ explicite, sinon JSON compact."""
    payload: Any = None
    if payload_json:
        try:
            payload = json.loads(payload_json)
        except ValueError:
            return _short(payload_json)
    if isinstance(payload, dict):
        for src in (payload, payload.get("payload") if isinstance(payload.get("payload"), dict) else {}):
            for key in ("error", "message", "cause", "reason", "detail", "fix"):
                val = src.get(key)
                if val:
                    return _short(val)
        return _short(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return _short(payload if payload is not None else event_type)


def read_active_runs(db_path: Path) -> list[dict[str, Any]] | None:
    """État des runs `running` (≤ MAX_RUNS). `None` si la base est absente.

    Lecture seule (`connect_ro`, `allow_stale=True` : un instantané
    légèrement périmé vaut mieux que rien). Inspiré de
    `sdd_full_planner.read_db_state`.
    """
    if not db_path.is_file():
        return None
    from sdd_lib.console_db import connect_ro
    runs: list[dict[str, Any]] = []
    with connect_ro(db_path, allow_stale=True) as conn:
        rows = conn.execute(
            "SELECT * FROM runs WHERE status = 'running' "
            "AND COALESCE(command, '') <> 'hook' "
            "ORDER BY COALESCE(updated_at, started_at) DESC, started_at DESC LIMIT ?",
            (MAX_RUNS,),
        ).fetchall()
        for run in rows:
            run_id = run["run_id"]
            phases = [
                (r["phase"], (r["status"] or "").lower())
                for r in conn.execute(
                    "SELECT phase, status FROM run_phases WHERE run_id = ? ORDER BY id",
                    (run_id,),
                ).fetchall()
            ]
            fail_sql = ",".join("?" for _ in _FAIL_STATUSES)
            errors = [
                (r["phase"] or "-", _error_text(r["event_type"], r["payload_json"]))
                for r in conn.execute(
                    "SELECT event_type, phase, payload_json FROM events "
                    "WHERE run_id = ? AND ("
                    " LOWER(COALESCE(CASE WHEN json_valid(payload_json)"
                    " THEN json_extract(payload_json, '$.status') END, ''))"
                    f" IN ({fail_sql})"
                    " OR LOWER(event_type) LIKE '%fail%' OR LOWER(event_type) LIKE '%error%')"
                    " ORDER BY id DESC LIMIT ?",
                    (run_id, *_FAIL_STATUSES, MAX_ERRORS),
                ).fetchall()
            ]
            runs.append({
                "run_id": run_id,
                "command": run["command"] or "?",
                "feat_n": run["feat_n"],
                "feat_name": run["feat_name"],
                "current_phase": run["current_phase"],
                "started_at": run["started_at"],
                "phases": phases,
                "errors": errors,
            })
    return runs


def _resume_command(run: dict[str, Any]) -> str:
    n = run.get("feat_n") if run.get("feat_n") is not None else "{n}"
    cmd = str(run.get("command") or "").strip().lstrip("/")
    if cmd == "dev-run":
        return f"/dev-run {n} --resume"
    return f"/sdd-full {n} --resume"


def _render_run(run: dict[str, Any]) -> str:
    feat = f"FEAT {run['feat_n']}" if run.get("feat_n") is not None else "FEAT ?"
    if run.get("feat_name"):
        feat += f" — {_short(run['feat_name'], 60)}"
    lines = [
        f"## {feat} · run `{run['run_id']}`",
        f"- Commande : `{run['command']}` · phase courante : "
        f"`{run.get('current_phase') or '-'}` · démarré : {run.get('started_at') or '?'}",
    ]
    if run["phases"]:
        lines += ["", "| Phase | Statut |", "|---|---|"]
        lines += [f"| {_short(p, 40)} | {s or '-'} |" for p, s in run["phases"]]
    else:
        lines.append("- Phases : aucune enregistrée")
    if run["errors"]:
        lines += ["", "Erreurs récentes (plus récente d'abord) :"]
        lines += [f"- [{_short(ph, 30)}] {msg}" for ph, msg in run["errors"]]
    lines += ["", f"**Reprise** : `{_resume_command(run)}`", ""]
    return "\n".join(lines)


def _cap(text: str, limit: int = MAX_SNAPSHOT_BYTES) -> str:
    data = text.encode("utf-8")
    if len(data) <= limit:
        return text
    note = _TRUNC_NOTE.encode("utf-8")
    head = data[: limit - len(note)].decode("utf-8", errors="ignore")
    head = head[: head.rfind("\n") + 1] if "\n" in head else head
    return head + _TRUNC_NOTE


def build_snapshot(runs: list[dict[str, Any]] | None, *, trigger: str = "?",
                   now: datetime | None = None) -> str:
    """Markdown ≤ MAX_SNAPSHOT_BYTES. `runs=None` = base absente."""
    ts = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    count = len(runs or [])
    head = [
        f"{MARKER_PREFIX}{count} -->",
        "# Instantané SDD avant compaction",
        f"Généré : {ts} (PreCompact, trigger={_short(trigger, 20)}) — source "
        "console.db, déterministe. Vérifier avec `/sdd-status {n}` avant d'agir.",
        "",
    ]
    if runs is None:
        body = ["Aucun run actif (console.db absente)."]
    elif not runs:
        body = ["Aucun run actif (aucun run `running` dans console.db)."]
    else:
        body = [_render_run(r) for r in runs]
    return _cap("\n".join(head + body).rstrip("\n") + "\n")


def write_snapshot(text: str, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".md.tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)
    return path


def _read_trigger() -> str:
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return "?"
    except (AttributeError, ValueError, OSError):
        return "?"
    from sdd_lib.hook_input import read_hook_input
    payload = read_hook_input()
    return str(payload.get("trigger") or "?")


def run(repo_root_path: Path | None = None, trigger: str = "?") -> Path:
    """Lit la base, écrit l'instantané, retourne son chemin."""
    try:
        runs = read_active_runs(_db_path(repo_root_path))
    except (sqlite3.Error, OSError) as exc:
        sys.stderr.write(f"[SDDPro pre_compact] console.db illisible : {exc}\n")
        runs = None
    return write_snapshot(build_snapshot(runs, trigger=trigger),
                          snapshot_path(repo_root_path))


def main() -> int:
    """Toujours exit 0 : la compaction ne doit jamais être bloquée."""
    try:
        run(trigger=_read_trigger())
    except Exception as exc:  # noqa: BLE001 — informatif par conception
        sys.stderr.write(f"[SDDPro pre_compact] instantané non écrit : {exc}\n")
    return SUCCESS


if __name__ == "__main__":
    sys.exit(main())

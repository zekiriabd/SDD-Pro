#!/usr/bin/env python3
"""SDD_Pro PreToolUse hook (matcher=`Bash|PowerShell`) — block console.db state forgery.

Ce que ce hook protège (correctif sécurité 2026-12-11, `[STATE_FORGERY_BLOCKED]`) :
  Les gates d'ordre de phases (`enforce_phase_order`) et de livraison lisent
  `workspace/db/console.db` (`run_phases`, `runs`, `events`,
  `delivery_evidence`). Un agent ne doit pas pouvoir y écrire hors des
  scripts du framework, ni lire la clé HMAC qui signe les preuves de
  livraison. Les deux CLI d'écriture de phase (`sdd_state.py set-phase`,
  `sdd_full_planner.py record`) sont gardées séparément par
  `sdd_lib/phase_guard.py` ; ce hook ferme les écritures DIRECTES.

Refusé (insensible à la casse, sur la commande brute ET sur sa forme
normalisée sans quotes/backslashes, puis sur chaque sous-commande dépliée) :
  1. toute commande mentionnant `delivery-gate.key` (ou un glob évident
     `delivery-gate.k*`, `delivery-gate.*`) — `permissions.deny` de
     `settings.json` ne couvre que l'outil Read, pas `cat`/`type`/`Get-Content` ;
  2. un appel CLI `sqlite3` ciblant `console.db` sans `-readonly` ;
  3. du code inline — `python`/`python3`/`py` avec `-c`, `node -e`, un
     heredoc envoyé à un interpréteur (`python - <<EOF`, `python <<EOF`) ou
     un pipe vers `python -` — qui :
       - mentionne une primitive d'écriture (`upsert_run_phase`, `upsert_run`,
         `record_phase`, `insert_event`, `run_end`, `_record_evidence`,
         `_sign`, `_load_key`), ou
       - associe une table protégée (`run_phases`, `runs`, `events`,
         `delivery_evidence`) à un verbe d'écriture SQL (INSERT, UPDATE,
         DELETE, REPLACE, DROP, ALTER) ou à `executescript`.

Autorisé : la lecture seule (`SELECT` en code inline, `sqlite3 -readonly …`),
les appels normaux `python .sdd/python/sdd_scripts/*.py …` (ces scripts
portent leurs propres gardes), et le code inline sans primitive d'écriture
(ex. `python -c "from sdd_lib import layered_config, combos"`).

Dépliage (2026-12-11, `sdd_lib.shell_parse`, additif) : les règles 1-3 sont
aussi appliquées à chaque sous-commande — segments, `bash|sh -c '…'`,
`cmd /c "…"`, `pwsh -c '…'`, `-EncodedCommand` DÉCODÉ, `$(…)`, backticks,
`eval`, `iex`, `echo '…' | sh` — et à leur forme normalisée (`$'\\x70ython'`
décodé, `^` de cmd retiré). Ferme notamment `sh -c 'sqlite3 console.db …'`
(le `sqlite3` n'était pas en position de commande dans la ligne brute) et
`powershell -EncodedCommand <base64 de "Get-Content …delivery-gate.key">`.

Limites connues (heuristique regex, pas un interpréteur shell) :
  - un script ÉCRIT SUR DISQUE puis exécuté (`python forge.py`) échappe à ce
    hook — la frontière reste les gardes de `protect_framework` /
    `audit_file_ownership` sur les écritures de fichiers, et la vérification
    a posteriori (preuves signées du gate de livraison) ;
  - noms construits à l'exécution (concaténation, `getattr`, base64 décodé
    par la commande elle-même `$(echo … | base64 -d)`) ;
  - imbrication au-delà de 4 niveaux (seule la commande brute est vue) ;
  - chemin de console.db passé par variable à `sqlite3` ;
  - autres moteurs SQLite (DB Browser, outils tiers) lancés hors shell.

Exit codes : 0 = ALLOW, 2 = DENY. Tout refus est journalisé
(`workspace/.sys/.audit/state-forgery.jsonl`, valeurs de secrets masquées).
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from sdd_lib.exit_codes import HOOK_ALLOW, HOOK_DENY  # noqa: E402
from sdd_lib.paths import audit_dir_path, project_root_for_hook  # noqa: E402

_SECRET_MASK_RE = re.compile(
    r"(?P<prefix>(?P<name>[A-Za-z0-9_]*"
    r"(?:PASSWORD|PASSWD|PWD|SECRET|TOKEN|APIKEY|API_KEY|"
    r"PRIVATE_KEY|ACCESS_KEY|AUTH_KEY|JWT|BEARER|SESSION_ID|"
    r"COOKIE|CREDENTIAL|CRED))"
    r"[\s]*=[\s]*)"
    r"(?P<quote>[\"']?)"
    r"(?P<value>[^\s\"';|&]+)"
    r"(?P=quote)",
    re.IGNORECASE,
)


def _resolve_project_root() -> Path | None:
    root = project_root_for_hook()
    if (root / ".claude").is_dir() or (root / ".sdd").is_dir():
        return root
    return None


def _mask_secrets(text: str) -> str:
    return _SECRET_MASK_RE.sub(r"\g<prefix>\g<quote>***\g<quote>", text)


def _audit_log(rule: str, match: str, cmd: str) -> None:
    """Persist a JSONL audit line for state-forgery denials (never raises)."""
    try:
        root = _resolve_project_root()
        if root is None:
            return
        audit_dir = audit_dir_path(root)
        audit_dir.mkdir(parents=True, exist_ok=True)
        line = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "event": "state_forgery_blocked",
            "rule": rule,
            "matched_pattern": match,
            "command_excerpt": _mask_secrets(cmd[:240]),
            "decision": "DENY",
        }
        with (audit_dir / "state-forgery.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:
        pass


# 1. Clé HMAC du gate de livraison.
_KEY_RE = re.compile(r"delivery[-_]gate\.(?:key\b|k[*?\[]|[*?\[])", re.IGNORECASE)

# 2. sqlite3 CLI en position de commande (pas `import sqlite3`).
_SQLITE_CLI_RE = re.compile(
    r"(?:^|[;&|(`{]\s*|\$\(\s*|\b(?:sudo|exec|command|xargs|env|time|nohup)\s+|[/\\])"
    r"sqlite3(?:\.exe)?(?=[\s\"']|$)",
    re.IGNORECASE | re.MULTILINE,
)
_CONSOLE_DB_RE = re.compile(r"console\.db\b", re.IGNORECASE)
_READONLY_RE = re.compile(r"(?:^|\s)--?readonly\b", re.IGNORECASE)

# 3. Code inline.
_INTERP = r"\b(?:python3?|py|node)(?:\.exe)?"
_INLINE_RES = [
    re.compile(r"\b(?:python3?|py)(?:\.exe)?\s+(?:-[a-zA-Z]+\s+)*-[a-zA-Z]*c\b", re.IGNORECASE),
    re.compile(r"\bnode(?:\.exe)?\s+(?:-[-a-zA-Z]+\s+)*(?:-e|--eval|-p|--print)\b", re.IGNORECASE),
    re.compile(rf"{_INTERP}\b[^\n|;&]*<<", re.IGNORECASE),
    re.compile(rf"\|\s*{_INTERP}(?:\s+-[a-zA-Z]*)*(?:\s+-)?\s*(?:$|[;&|)\n])", re.IGNORECASE),
]
_PRIMITIVES_RE = re.compile(
    r"\b(?:upsert_run_phase|upsert_run|record_phase|insert_event|run_end|"
    r"_record_evidence|_sign|_load_key)\b"
)
_TABLES = r"(?:run_phases|runs|events|delivery_evidence)"
#: Verbe SQL d'écriture directement suivi d'une table protégée.
_SQL_WRITE_ADJ_RE = re.compile(
    r"\b(?:INSERT\s+(?:OR\s+\w+\s+)?INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM|"
    r"DROP\s+TABLE(?:\s+IF\s+EXISTS)?|ALTER\s+TABLE)\s+[\"'`\[]?(?:main\.)?" + _TABLES + r"\b",
    re.IGNORECASE,
)
_TABLE_RE = re.compile(r"\b" + _TABLES + r"\b", re.IGNORECASE)
#: Co-occurrence (SQL construit par morceaux) : verbe SQL en MAJUSCULES ou
#: executescript, n'importe où, avec une table protégée.
_SQL_VERB_LOOSE_RE = re.compile(r"\b(?:INSERT|UPDATE|DELETE|REPLACE|DROP|ALTER)\b|\bexecutescript\b")


def _normalize(cmd: str) -> str:
    return re.sub(r"[\"'`\\]", "", cmd)


def _is_inline(text: str) -> bool:
    return any(rx.search(text) for rx in _INLINE_RES)


def _scan_text(text: str) -> tuple[str, str] | None:
    m = _KEY_RE.search(text)
    if m:
        return "hmac_key_access", m.group(0)
    m = _SQLITE_CLI_RE.search(text)
    if m and _CONSOLE_DB_RE.search(text) and not _READONLY_RE.search(text):
        return "sqlite3_write_access", m.group(0).strip()
    if _is_inline(text):
        m = _PRIMITIVES_RE.search(text)
        if m:
            return "inline_write_primitive", m.group(0)
        m = _SQL_WRITE_ADJ_RE.search(text)
        if m:
            return "inline_sql_write", m.group(0)[:120]
        t = _TABLE_RE.search(text)
        v = _SQL_VERB_LOOSE_RE.search(text)
        if t and v:
            return "inline_sql_write", f"{v.group(0)} … {t.group(0)}"
    return None


def _match_forgery(cmd: str) -> tuple[str, str] | None:
    """Return (rule, excerpt) for a forbidden command, else None.

    Commande brute et forme normalisée (historique), PUIS chaque sous-commande
    de `sdd_lib.shell_parse.expand_nested` et sa forme `normalize` (additif).
    """
    if not cmd:
        return None
    for text in (cmd, _normalize(cmd)):
        hit = _scan_text(text)
        if hit:
            return hit
    try:
        from sdd_lib.shell_parse import expand_nested, normalize
        subs = expand_nested(cmd)
    except Exception:  # noqa: BLE001 — l'analyse brute ci-dessus reste acquise
        return None
    for sub in subs:
        for text in (sub, normalize(sub)):
            hit = _scan_text(text)
            if hit:
                return hit
    return None


def _read_payload() -> dict:
    try:
        raw = sys.stdin.read() or "{}"
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _extract_command(payload: dict) -> str:
    tool_input = payload.get("tool_input") or {}
    cmd = tool_input.get("command") if isinstance(tool_input, dict) else None
    return cmd if isinstance(cmd, str) else ""


def main() -> int:
    payload = _read_payload()
    cmd = _extract_command(payload)
    hit = _match_forgery(cmd)
    if hit is None:
        return HOOK_ALLOW
    rule, match = hit
    _audit_log(rule, match, cmd)
    sys.stderr.write(
        f"ERROR: shell command attempts to forge SDD pipeline state (console.db) or read the "
        f"delivery-gate HMAC key ({rule}).\n"
        f"CAUSE: [STATE_FORGERY_BLOCKED] matched pattern: {match}\n"
        "FIX: write phase/run state only through the framework scripts "
        "(`sdd_state.py`, `sdd_full_planner.py`, `delivery_gate.py`), which re-check it; "
        "read console.db with `sqlite3 -readonly` or `query_console_db.py`; never read "
        "`delivery-gate.key`.\n"
        "AUDIT: persisted to workspace/.sys/.audit/state-forgery.jsonl\n"
    )
    return HOOK_DENY


if __name__ == "__main__":
    sys.exit(main())

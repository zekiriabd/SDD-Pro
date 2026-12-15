"""SDD_Pro — garde anti-falsification des statuts de phase écrits via la CLI.

Faille corrigée (2026-12-11) : le hook `enforce_phase_order` autorise
`dev-backend` / `dev-frontend` dès que `run_phases.readiness` vaut
pass|warn|skip. Or ce statut pouvait être écrit SANS vérification par :

  - `sdd_state.py set-phase --phase readiness --status pass`
  - `sdd_full_planner.py record --phase readiness --verdict GO`

`check_cli_phase_write` est appelée par ces DEUX points d'entrée CLI (et
seulement eux) avant toute écriture. Pour la phase `readiness` :

  - fail / failed / start / running : toujours acceptés (ne débloquent rien) ;
  - pass (ou success) : accepté seulement si la readiness RÉ-EXÉCUTÉE rend GO ;
  - warn (ou partial) : accepté seulement si elle rend GO ou WARN ;
  - skip : toujours refusé via la CLI.

Les cas légitimes `--no-validate` (readiness skip) et NO-GO assumé via
`--force` (readiness warn) sont enregistrés par le planner lui-même (le
`recorder` interne de `compute_next_action`, qui appelle `record_phase`
directement) : ils ne passent PAS par cette garde.

Toute erreur de ré-exécution (timeout, JSON illisible, script absent) rend
la décision `UNKNOWN`, donc un refus (fail-closed). Chaque décision de la
garde sur readiness est journalisée en best-effort dans
`<audit_dir>/phase-guard.jsonl`.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

GUARDED_PHASE = "readiness"
ERROR_CLASS = "[STATE_FORGERY_BLOCKED]"

_ALWAYS_OK = frozenset({"fail", "failed", "start", "running"})
_PASS_LIKE = frozenset({"pass", "success"})
_WARN_LIKE = frozenset({"warn", "partial"})

READINESS_TIMEOUT_S = 120


def readiness_decision(feat_n: int, root: Path | None = None) -> str:
    """Ré-exécute `validate_readiness.py --feat-number N --json` ; rend la décision.

    Rend `GO`, `WARN`, `NO-GO`… (champ `decision`, en majuscules) ou
    `UNKNOWN` sur toute erreur. Remplacée par monkeypatch dans les tests.
    """
    try:
        script = Path(__file__).resolve().parent.parent / "sdd_scripts" / "validate_readiness.py"
        if not script.is_file():
            return "UNKNOWN"
        env = dict(os.environ)
        if root is not None:
            env["SDD_REPO_ROOT"] = str(Path(root).resolve())
        proc = subprocess.run(
            [sys.executable, str(script), "--feat-number", str(int(feat_n)), "--json"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=READINESS_TIMEOUT_S, env=env,
        )
        payload = json.loads(proc.stdout or "{}")
        if not isinstance(payload, dict):
            return "UNKNOWN"
        decision = str(payload.get("decision") or "UNKNOWN").strip().upper()
        return decision or "UNKNOWN"
    except Exception:  # noqa: BLE001 — fail-closed
        return "UNKNOWN"


def _audit(root: Path | None, record: dict) -> None:
    """Journal JSONL best-effort (ne lève jamais)."""
    try:
        from sdd_lib.paths import audit_dir_path
        audit_dir = audit_dir_path(Path(root) if root is not None else None)
        audit_dir.mkdir(parents=True, exist_ok=True)
        line = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), **record}
        with (audit_dir / "phase-guard.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def _refusal(feat_n: int | None, status: str, source: str, reason: str) -> str:
    return (
        f"ERROR: écriture refusée de run_phases.readiness={status} pour FEAT {feat_n} "
        f"via {source}\n"
        f"CAUSE: {ERROR_CLASS} {reason}\n"
        f"FIX: lancer /feat-validate {feat_n} (ou /sdd-full {feat_n}) — le statut readiness "
        f"n'est accepté que s'il correspond à la décision ré-exécutée ; --no-validate / "
        f"--force passent par `sdd_full_planner.py next-action`, jamais par une écriture directe."
    )


def check_cli_phase_write(*, feat_n: int | None, phase: str, status: str, source: str,
                          root: Path | None = None) -> str | None:
    """None si l'écriture CLI est acceptée, sinon un bloc ERROR/CAUSE/FIX (3 lignes)."""
    if (phase or "").strip().lower() != GUARDED_PHASE:
        return None
    st = (status or "").strip().lower()
    if st in _ALWAYS_OK:
        return None

    decision: str | None = None
    reason: str | None = None
    if st == "skip":
        reason = ("readiness=skip ne peut pas être écrit via la CLI "
                  "(seul `next-action --no-validate` du planner l'enregistre)")
    elif st in _PASS_LIKE or st in _WARN_LIKE:
        if feat_n is None or not isinstance(feat_n, int) or feat_n <= 0:
            decision = "UNKNOWN"
            reason = "FEAT du run introuvable — readiness non vérifiable"
        else:
            decision = readiness_decision(feat_n, root)
            allowed = {"GO"} if st in _PASS_LIKE else {"GO", "WARN"}
            if decision not in allowed:
                reason = (f"readiness ré-exécutée = {decision}, incompatible avec le statut "
                          f"{st} demandé (attendu : {'/'.join(sorted(allowed))})")
    else:
        reason = f"statut {st!r} non reconnu pour readiness"

    _audit(root, {"event": "phase_write_check", "source": source, "feat_n": feat_n,
                  "phase": GUARDED_PHASE, "status": st, "decision": decision,
                  "verdict": "DENY" if reason else "ALLOW", "reason": reason})
    if reason is None:
        return None
    return _refusal(feat_n, st, source, reason)

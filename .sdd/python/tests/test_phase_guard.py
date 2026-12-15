"""Tests de `sdd_lib/phase_guard.py` — garde anti-falsification readiness
([STATE_FORGERY_BLOCKED], correctif sécurité 2026-12-11).

Couvre :
- la matrice statut × décision ré-exécutée (acceptés ET refusés) ;
- le format du refus (3 lignes ERROR/CAUSE/FIX) et l'audit JSONL ;
- `readiness_decision` fail-closed (JSON illisible, timeout, SDD_REPO_ROOT) ;
- le branchement CLI `sdd_state.py set-phase` (sous-processus, readiness
  réellement ré-exécutée sur un repo factice sans FEAT → refus) ;
- le chemin légitime `--no-validate` / `--force` du planner, qui ne passe pas
  par la garde.
"""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from sdd_lib import phase_guard as G

pytestmark = pytest.mark.smoke

REPO_ROOT = Path(__file__).resolve().parents[3]
SDD_STATE = REPO_ROOT / ".sdd" / "python" / "sdd_scripts" / "sdd_state.py"


def _decision(value):
    calls: list[int] = []

    def fake(feat_n, root=None):
        calls.append(feat_n)
        if isinstance(value, BaseException):
            raise value
        return value
    return fake, calls


def _check(status: str, *, phase: str = "readiness", feat_n=1):
    return G.check_cli_phase_write(feat_n=feat_n, phase=phase, status=status, source="test")


# --------------------------------------------------------------------------- #
# Matrice
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize("status", ["fail", "failed", "start", "running"])
def test_non_unlocking_statuses_always_accepted_without_rerun(monkeypatch, status):
    fake, calls = _decision("NO-GO")
    monkeypatch.setattr(G, "readiness_decision", fake)
    assert _check(status) is None
    assert calls == []


@pytest.mark.parametrize("status", ["pass", "warn", "skip"])
def test_other_phases_not_guarded(monkeypatch, status):
    fake, calls = _decision("NO-GO")
    monkeypatch.setattr(G, "readiness_decision", fake)
    assert _check(status, phase="us_generate") is None
    assert calls == []


@pytest.mark.parametrize("status,decision,allowed", [
    ("pass", "GO", True),
    ("pass", "WARN", False),
    ("pass", "NO-GO", False),
    ("pass", "UNKNOWN", False),
    ("success", "GO", True),
    ("success", "WARN", False),
    ("warn", "GO", True),
    ("warn", "WARN", True),
    ("warn", "NO-GO", False),
    ("warn", "UNKNOWN", False),
    ("partial", "WARN", True),
    ("partial", "NO-GO", False),
])
def test_unlocking_statuses_follow_rerun_decision(monkeypatch, status, decision, allowed):
    fake, calls = _decision(decision)
    monkeypatch.setattr(G, "readiness_decision", fake)
    out = _check(status, feat_n=7)
    assert calls == [7]
    if allowed:
        assert out is None
    else:
        assert out is not None and "[STATE_FORGERY_BLOCKED]" in out


@pytest.mark.parametrize("decision", ["GO", "WARN"])
def test_skip_always_refused_via_cli(monkeypatch, decision):
    fake, calls = _decision(decision)
    monkeypatch.setattr(G, "readiness_decision", fake)
    out = _check("skip")
    assert out is not None and "[STATE_FORGERY_BLOCKED]" in out
    assert calls == []


@pytest.mark.parametrize("feat_n", [None, 0, -3])
def test_missing_feat_is_refused(monkeypatch, feat_n):
    fake, calls = _decision("GO")
    monkeypatch.setattr(G, "readiness_decision", fake)
    assert _check("pass", feat_n=feat_n) is not None
    assert calls == []


def test_unknown_status_refused(monkeypatch):
    monkeypatch.setattr(G, "readiness_decision", _decision("GO")[0])
    assert _check("bogus") is not None


def test_refusal_is_three_line_error_block(monkeypatch):
    monkeypatch.setattr(G, "readiness_decision", _decision("NO-GO")[0])
    out = _check("pass", feat_n=4)
    lines = out.splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("ERROR: ")
    assert lines[1].startswith("CAUSE: [STATE_FORGERY_BLOCKED] ")
    assert "NO-GO" in lines[1]
    assert lines[2].startswith("FIX: ")


def test_decisions_are_audited(monkeypatch, tmp_path):
    audit = tmp_path / "audit"
    monkeypatch.setenv("SDD_AUDIT_DIR", str(audit))
    monkeypatch.delenv("SDD_AUDIT_DIR_MODE", raising=False)
    monkeypatch.setattr(G, "readiness_decision", _decision("NO-GO")[0])
    _check("pass", feat_n=2)
    monkeypatch.setattr(G, "readiness_decision", _decision("GO")[0])
    _check("pass", feat_n=2)
    rows = [json.loads(x) for x in
            (audit / "phase-guard.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["verdict"] for r in rows] == ["DENY", "ALLOW"]
    assert rows[0]["decision"] == "NO-GO" and rows[0]["source"] == "test"


# --------------------------------------------------------------------------- #
# readiness_decision (sous-processus)
# --------------------------------------------------------------------------- #

class _Proc:
    def __init__(self, stdout: str):
        self.stdout = stdout
        self.stderr = ""
        self.returncode = 0


def test_readiness_decision_reads_decision_and_passes_repo_root(monkeypatch, tmp_path):
    seen: dict = {}

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        seen["env"] = kw.get("env") or {}
        seen["timeout"] = kw.get("timeout")
        return _Proc(json.dumps({"decision": "warn"}))
    monkeypatch.setattr(G.subprocess, "run", fake_run)
    assert G.readiness_decision(5, tmp_path) == "WARN"
    assert seen["cmd"][2:] == ["--feat-number", "5", "--json"]
    assert seen["cmd"][1].endswith("validate_readiness.py")
    assert seen["env"]["SDD_REPO_ROOT"] == str(tmp_path.resolve())
    assert seen["timeout"] == 120


@pytest.mark.parametrize("stdout", ["", "not json", "[1, 2]", "{}"])
def test_readiness_decision_unknown_on_bad_output(monkeypatch, stdout):
    monkeypatch.setattr(G.subprocess, "run", lambda cmd, **kw: _Proc(stdout))
    assert G.readiness_decision(1) == "UNKNOWN"


def test_readiness_decision_unknown_on_timeout(monkeypatch):
    def boom(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 120)
    monkeypatch.setattr(G.subprocess, "run", boom)
    assert G.readiness_decision(1) == "UNKNOWN"


# --------------------------------------------------------------------------- #
# Branchement CLI : sdd_state.py set-phase (bout en bout, sans monkeypatch)
# --------------------------------------------------------------------------- #

def _state(args: list[str], repo: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["SDD_REPO_ROOT"] = str(repo)
    env.pop("SDD_RUN_ID", None)
    env.pop("SDD_CONSOLE_DB_PATH", None)
    return subprocess.run([sys.executable, str(SDD_STATE)] + args, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", cwd=str(repo),
                          env=env, timeout=180)


@pytest.fixture()
def fake_repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".claude").mkdir(parents=True)
    return repo


def _phases(repo: Path, run_id: str) -> dict:
    conn = sqlite3.connect(str(repo / "workspace" / "db" / "console.db"))
    try:
        return {r[0]: r[1] for r in conn.execute(
            "SELECT phase, status FROM run_phases WHERE run_id = ?", (run_id,))}
    finally:
        conn.close()


def test_sdd_state_set_phase_readiness_forgery_refused(fake_repo):
    """Repo factice sans FEAT : la readiness ré-exécutée n'est pas GO →
    `set-phase readiness pass|warn|skip` refusé (exit 1), aucune ligne écrite ;
    `fail` reste accepté."""
    r = _state(["new-run", "--feat-number", "1", "--command", "/sdd-full"], fake_repo)
    assert r.returncode == 0, r.stderr
    run_id = r.stdout.strip()
    for status in ("pass", "warn", "skip"):
        r = _state(["set-phase", "--run-id", run_id, "--phase", "readiness",
                    "--status", status], fake_repo)
        assert r.returncode == 1, (status, r.stderr)
        assert "[STATE_FORGERY_BLOCKED]" in r.stderr
    assert "readiness" not in _phases(fake_repo, run_id)
    r = _state(["set-phase", "--run-id", run_id, "--phase", "readiness",
                "--status", "fail"], fake_repo)
    assert r.returncode == 0, r.stderr
    assert _phases(fake_repo, run_id)["readiness"] == "fail"


def test_sdd_state_set_phase_other_phase_unaffected(fake_repo):
    r = _state(["new-run", "--feat-number", "1", "--command", "/sdd-full"], fake_repo)
    run_id = r.stdout.strip()
    r = _state(["set-phase", "--run-id", run_id, "--phase", "us_generate",
                "--status", "pass"], fake_repo)
    assert r.returncode == 0, r.stderr
    assert _phases(fake_repo, run_id)["us_generate"] == "pass"


# --------------------------------------------------------------------------- #
# Chemins légitimes du planner : hors garde
# --------------------------------------------------------------------------- #

def test_planner_internal_recorder_bypasses_guard(tmp_path, monkeypatch):
    """`next-action --no-validate` (skip) et `--force` sur NO-GO (warn) sont
    enregistrés par le recorder interne : la garde n'est jamais consultée."""
    from tests.test_sdd_full_planner_runner import _new_run, _next, _rec, _repo
    from sdd_scripts import sdd_full_planner as P

    def _boom(feat_n, root=None):
        raise AssertionError("la garde ne doit pas être consultée par le recorder interne")
    monkeypatch.setattr(G, "readiness_decision", _boom)
    monkeypatch.setattr(G, "check_cli_phase_write",
                        lambda **kw: (_ for _ in ()).throw(AssertionError("guard called")))

    root = _repo(tmp_path, monkeypatch)
    _new_run(root)
    _next(root, no_validate=True)
    assert P.read_db_state(root, 1, "run-1")["phases"]["readiness"]["status"] == "skip"

    root2 = _repo(tmp_path / "b", monkeypatch)
    _new_run(root2)
    _rec(root2, "readiness", "fail", {"decision": "NO-GO"})
    _next(root2, force=True)
    assert P.read_db_state(root2, 1, "run-1")["phases"]["readiness"]["status"] == "warn"

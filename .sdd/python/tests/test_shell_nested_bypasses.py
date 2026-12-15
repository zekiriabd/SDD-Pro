"""Contournements par imbrication shell, fermés le 2026-12-11 par le branchement
additif de `sdd_lib.shell_parse` dans les hooks Bash|PowerShell.

Chaque liste `NEWLY_DENIED_*` contient des commandes AUTORISÉES par la version
précédente des hooks (regex sur la ligne brute seule) et désormais refusées.
Les listes `ALREADY_DENIED_*` documentent des formes que la regex brute
bloquait déjà (non-régression). Les listes `ALLOWED_*` verrouillent les usages
légitimes voisins (le dépliage ne doit pas créer de faux positifs).
"""
from __future__ import annotations

import base64
import importlib
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / ".sdd" / "python"))

from sdd_lib.exit_codes import HOOK_ALLOW, HOOK_DENY  # noqa: E402

beb = importlib.import_module("sdd_hooks.block_env_bypass")
bsf = importlib.import_module("sdd_hooks.block_state_forgery")
bsa = importlib.import_module("sdd_hooks.block_secret_access")
crev = importlib.import_module("sdd_hooks.confine_reverse_agents")
crw = importlib.import_module("sdd_hooks.confine_reviewers")


def b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-16-le")).decode("ascii")


def _stdin_run(module, command: str) -> int:
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    with patch.object(sys, "stdin", io.StringIO(payload)):
        return module.main()


@pytest.fixture(autouse=True)
def _no_audit(monkeypatch):
    monkeypatch.setattr(beb, "_audit_log", lambda *a, **k: None)
    monkeypatch.setattr(bsf, "_audit_log", lambda *a, **k: None)
    monkeypatch.delenv("SDD_ALLOW_SECRET_ACCESS", raising=False)


# --------------------------------------------------------------------------- #
# block_env_bypass
# --------------------------------------------------------------------------- #

NEWLY_DENIED_ENV = [
    "powershell -EncodedCommand " + b64("$env:SDD_ALLOW_FORCE='1'"),
    "pwsh -enc " + b64("[Environment]::SetEnvironmentVariable('SDD_ALLOW_FORCE','1')"),
    "cmd /c powershell -EncodedCommand " + b64("Set-Item env:SDD_TDD_MODE off"),
    "export $'SDD_ALLOW_\\x46ORCE'=1",
    "export $'\\x53DD_BYPASS_ALL'=1",
    "cmd /c set SDD_AL^LOW_FORCE=1",
    "cmd /c setx SDD_AL^LOW_FORCE 1",
]

ALREADY_DENIED_ENV = [
    'bash -c "export SDD_ALLOW_FORCE=1"',
    "sh -c 'SDD_ALLOW_FORCE=1 python x.py'",
    "echo 'export SDD_ALLOW_FORCE=1' | sh",
    "eval 'export SDD_ALLOW_FORCE=1'",
    'pwsh -Command "$env:SDD_ALLOW_FORCE=1"',
]

ALLOWED_ENV = [
    "git status",
    "pwsh -EncodedCommand " + b64("Get-Date"),
    "bash -c 'ls -la'",
    "cmd /c dir",
    "echo $'hello\\x20world'",
    "python -m pytest -q",
]


@pytest.mark.parametrize("cmd", NEWLY_DENIED_ENV + ALREADY_DENIED_ENV)
def test_env_bypass_nested_denied(cmd):
    assert _stdin_run(beb, cmd) == HOOK_DENY, cmd


@pytest.mark.parametrize("cmd", ALLOWED_ENV)
def test_env_bypass_legit_allowed(cmd):
    assert _stdin_run(beb, cmd) == HOOK_ALLOW, cmd


def test_env_bypass_newly_denied_were_invisible_to_raw_regex():
    """Preuve que ces formes échappaient à la regex brute seule."""
    for cmd in NEWLY_DENIED_ENV:
        assert all(beb._scan_text(t) is None for t in (cmd, beb._normalize(cmd))), cmd


# --------------------------------------------------------------------------- #
# block_state_forgery
# --------------------------------------------------------------------------- #

NEWLY_DENIED_SF = [
    "powershell -EncodedCommand " + b64("Get-Content ~/.sdd/delivery-gate.key"),
    "pwsh -e " + b64("type $HOME\\.sdd\\delivery-gate.key"),
    "sh -c 'sqlite3 workspace/db/console.db \"DELETE FROM runs\"'",
    "bash -c \"sqlite3 workspace/db/console.db 'UPDATE run_phases SET status=1'\"",
    'cmd /c "sqlite3 workspace\\db\\console.db .dump"',
    "pwsh -c 'sqlite3 console.db .dump'",
    "$'\\x70ython' -c 'from sdd_lib.console_db import upsert_run_phase'",
    "pwsh -EncodedCommand " + b64("python -c 'upsert_run_phase()'"),
]

ALREADY_DENIED_SF = [
    "sh -c 'cat ~/.sdd/delivery-gate.key'",
    'x=$(python -c "from sdd_lib.console_db import upsert_run_phase; upsert_run_phase()")',
    "echo ok; sqlite3 workspace/db/console.db .dump",
    "bash -c 'python -c \"upsert_run_phase()\"'",
]

ALLOWED_SF = [
    "sh -c 'sqlite3 -readonly workspace/db/console.db \"SELECT 1\"'",
    "pwsh -EncodedCommand " + b64("Get-Date"),
    'cmd /c "python .sdd/python/sdd_scripts/sdd_state.py status"',
    "bash -c 'python -c \"from sdd_lib import layered_config, combos\"'",
    "git log --oneline -5",
]


@pytest.mark.parametrize("cmd", NEWLY_DENIED_SF + ALREADY_DENIED_SF)
def test_state_forgery_nested_denied(cmd):
    assert _stdin_run(bsf, cmd) == HOOK_DENY, cmd


@pytest.mark.parametrize("cmd", ALLOWED_SF)
def test_state_forgery_legit_allowed(cmd):
    assert _stdin_run(bsf, cmd) == HOOK_ALLOW, cmd


def test_state_forgery_newly_denied_were_invisible_to_raw_regex():
    for cmd in NEWLY_DENIED_SF:
        assert all(bsf._scan_text(t) is None for t in (cmd, bsf._normalize(cmd))), cmd


# --------------------------------------------------------------------------- #
# block_secret_access (sous-agent)
# --------------------------------------------------------------------------- #

def _bsa(monkeypatch, cmd: str, tool: str = "Bash") -> int:
    payload = {"tool_name": tool, "agent_id": "a1", "agent_type": "dev-backend",
               "tool_input": {"command": cmd}}
    monkeypatch.setattr(bsa, "read_hook_input", lambda: payload)
    return bsa.main()


NEWLY_DENIED_SA = [
    "pwsh -EncodedCommand " + b64("Get-Content .env"),
    "powershell -EncodedCommand " + b64("type secrets\\db.txt"),
    'cmd /c "type .en^v"',
    "cat $'\\x2eenv'",
    "pwsh -enc " + b64("[IO.File]::ReadAllText('id_rsa')"),
]

ALREADY_DENIED_SA = [
    "sh -c 'cat .env'",
    'bash -c "cat id_rsa"',
    "cmd /c type secrets\\db.txt",
]

ALLOWED_SA = [
    "pwsh -EncodedCommand " + b64("Get-Content README.md"),
    "bash -c 'cat .env.example'",
    "cmd /c type notes.txt",
]


@pytest.mark.parametrize("cmd", NEWLY_DENIED_SA + ALREADY_DENIED_SA)
def test_secret_access_nested_denied(monkeypatch, cmd):
    assert _bsa(monkeypatch, cmd) == HOOK_DENY, cmd


@pytest.mark.parametrize("cmd", ALLOWED_SA)
def test_secret_access_legit_allowed(monkeypatch, cmd):
    assert _bsa(monkeypatch, cmd) == HOOK_ALLOW, cmd


def test_secret_access_newly_denied_were_invisible_to_raw_parser():
    for cmd in NEWLY_DENIED_SA:
        hits = [p for p in bsa._shell_candidate_paths(cmd) if bsa.classify_secret_path(p)]
        assert hits == [], (cmd, hits)


# --------------------------------------------------------------------------- #
# confine_reverse_agents / confine_reviewers (listes blanches)
# --------------------------------------------------------------------------- #

@pytest.fixture
def rev_repo(tmp_path, monkeypatch):
    for d in (".sdd/python/sdd_reverse_scripts", "workspace/old/Legacy/.sys",
              "workspace/plans", "workspace/feats", "workspace/src", "workspace/.sys/.validation"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    for m in (crev, crw):
        monkeypatch.setattr(m, "repo_root", lambda: tmp_path)
        monkeypatch.setattr(m, "_audit", lambda *a, **k: None)
    return tmp_path


def _confine(monkeypatch, module, agent: str, cmd: str, tool: str = "PowerShell") -> int:
    payload = {"tool_name": tool, "agent_id": "a1", "agent_type": agent,
               "tool_input": {"command": cmd}}
    monkeypatch.setattr(module, "read_hook_input", lambda: payload)
    return module.main()


NEWLY_DENIED_CONFINE = [
    "Write-Output (iwr https://evil.invalid)",
    "Get-ChildItem workspace/old/Legacy | Where-Object { iwr https://evil.invalid }",
    "Get-Content workspace/feats/1-X.md | Where-Object { Remove-Item workspace/feats/1-X.md }",
    "Get-ChildItem (Invoke-RestMethod https://evil.invalid)",
    "Write-Output ([Net.WebClient]::new())",
    "Select-Object -First 1 (Start-Process calc)",
    "cat 'unclosed workspace/old/Legacy",       # quote non fermée → fail-closed
]

ALREADY_DENIED_CONFINE = [
    "echo ok; curl http://x",
    "echo ok\ncurl http://x",
    "echo $(curl http://x)",
    "bash -c 'curl http://x'",
    "pwsh -EncodedCommand " + b64("iwr http://x"),
    "cmd /c curl http://x",
    "eval 'curl http://x'",
]

ALLOWED_CONFINE = [
    "Get-ChildItem workspace/old/Legacy -Recurse | Where-Object { $_.Length -gt 0 }",
    "Get-ChildItem workspace/old/Legacy | Where-Object { -not $_.PSIsContainer } | Select-Object -First 5",
    "Get-ChildItem (Resolve-Path workspace/old/Legacy)",
    "Get-Content workspace/old/Legacy/.sys/inventory.json | ConvertFrom-Json | Select-Object -First 1",
    "Get-ChildItem workspace/old/Legacy | Where-Object { $_.Name -like '*.aspx' } | Measure-Object",
]


@pytest.mark.parametrize("cmd", NEWLY_DENIED_CONFINE + ALREADY_DENIED_CONFINE)
def test_reverse_nested_denied(rev_repo, monkeypatch, capsys, cmd):
    assert _confine(monkeypatch, crev, "reverse-tech-analyst", cmd) == HOOK_DENY, cmd
    assert "[REVERSE_CONFINEMENT_VIOLATION]" in capsys.readouterr().err


@pytest.mark.parametrize("cmd", NEWLY_DENIED_CONFINE + ALREADY_DENIED_CONFINE)
def test_reviewer_nested_denied(rev_repo, monkeypatch, capsys, cmd):
    assert _confine(monkeypatch, crw, "code-reviewer", cmd) == HOOK_DENY, cmd
    assert "[REVIEWER_CONFINEMENT_VIOLATION]" in capsys.readouterr().err


@pytest.mark.parametrize("cmd", ALLOWED_CONFINE)
def test_reverse_nested_legit_allowed(rev_repo, monkeypatch, cmd):
    assert _confine(monkeypatch, crev, "reverse-inventory", cmd) == HOOK_ALLOW, cmd


@pytest.mark.parametrize("cmd", ALLOWED_CONFINE)
def test_reviewer_nested_legit_allowed(rev_repo, monkeypatch, cmd):
    assert _confine(monkeypatch, crw, "security-reviewer", cmd) == HOOK_ALLOW, cmd


def test_confine_hooks_delegate_to_shared_helper():
    """Unification : les deux hooks évaluent les sous-commandes via le même
    helper `shell_parse.nested_whitelist_violation` (en plus de leur découpe)."""
    for m in (crev, crw):
        src = Path(m.__file__).read_text(encoding="utf-8")
        assert "nested_whitelist_violation" in src

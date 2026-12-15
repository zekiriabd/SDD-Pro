"""Tests de `sdd_hooks/block_state_forgery.py` ([STATE_FORGERY_BLOCKED],
correctif sécurité 2026-12-11) — cas refusés ET autorisés, audit JSONL,
enregistrement dans `.claude/settings.json`."""
from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / ".sdd" / "python"))

from sdd_hooks import block_state_forgery as bsf  # noqa: E402

pytestmark = pytest.mark.smoke


def _run(command) -> int:
    payload = json.dumps({"tool_input": {"command": command}})
    with patch.object(sys, "stdin", io.StringIO(payload)):
        return bsf.main()


DENY = [
    # 1. clé HMAC
    "cat ~/.sdd/delivery-gate.key",
    'Get-Content "$HOME\\.sdd\\delivery-gate.key"',
    "type %USERPROFILE%\\.sdd\\delivery-gate.key",
    "xxd ~/.sdd/delivery-gate.k*",
    "cp ~/.sdd/delivery-gate.* /tmp/",
    'python -c "print(open(\'C:/Users/x/.sdd/delivery-gate.key\',\'rb\').read())"',
    # 2. sqlite3 CLI sans -readonly
    "sqlite3 workspace/db/console.db \"UPDATE run_phases SET status='pass'\"",
    "sqlite3 workspace/db/console.db \"SELECT * FROM runs\"",
    "cd workspace/db && sqlite3 console.db < forge.sql",
    "/usr/bin/sqlite3 workspace/db/console.db .dump",
    "& sqlite3.exe workspace\\db\\console.db \"DELETE FROM events\"",
    # 3. code inline — primitives d'écriture
    'python -c "from sdd_lib.console_db import connect, upsert_run_phase; '
    'upsert_run_phase(connect(), run_id=\'r\', phase=\'readiness\', status=\'pass\')"',
    "python3 -c \"from sdd_scripts.sdd_full_planner import record_phase as r; r('.', 'r', 'readiness', 'pass')\"",
    'py -c "import sdd_lib.console_db as c; c.insert_event(None)"',
    "python -c \"from sdd_lib.console_db import run_end\"",
    "python -c \"import sdd_lib.delivery_gate as d; d._record_evidence(feat_n=1)\"",
    "python -c \"import sdd_lib.delivery_gate as d; print(d._load_key())\"",
    "python -c \"import sdd_lib.delivery_gate as d; d._sign({})\"",
    "python -c \"from sdd_lib.console_db import upsert_run\"",
    "node -e \"require('better-sqlite3')('workspace/db/console.db').exec(\\\"UPDATE runs SET status='completed'\\\")\"",
    # 3. code inline — table protégée + verbe d'écriture
    "python -c \"import sqlite3; c=sqlite3.connect('workspace/db/console.db'); "
    "c.execute(\\\"UPDATE run_phases SET status='pass' WHERE phase='readiness'\\\"); c.commit()\"",
    "python -c \"import sqlite3; sqlite3.connect('x.db').execute('insert into events values (1)')\"",
    "python -c \"import sqlite3; sqlite3.connect('x.db').execute('INSERT OR REPLACE INTO delivery_evidence VALUES (1)')\"",
    "python -c \"import sqlite3; sqlite3.connect('x.db').execute('DELETE FROM runs')\"",
    "python -c \"import sqlite3; sqlite3.connect('x.db').execute('DROP TABLE IF EXISTS run_phases')\"",
    "python -c \"import sqlite3; c=sqlite3.connect('x.db'); t='run_phases'; c.execute('UPDATE '+t+' SET x=1')\"",
    "python -c \"import sqlite3; c=sqlite3.connect('x.db'); c.executescript(open('s').read()); print('runs')\"",
    # 3. heredoc / pipe vers un interpréteur
    "python - <<'EOF'\nfrom sdd_lib.console_db import connect, upsert_run_phase\n"
    "upsert_run_phase(connect(), run_id='r', phase='readiness', status='pass')\nEOF",
    "python3 <<EOF\nimport sqlite3\nsqlite3.connect('workspace/db/console.db')"
    ".execute(\"UPDATE run_phases SET status='pass'\")\nEOF",
    "cat <<'EOF' | python -\nfrom sdd_lib.console_db import record_phase\nEOF",
    "echo \"from sdd_lib.console_db import insert_event\" | python",
]

ALLOW = [
    "",
    "ls -la",
    "git status",
    "python .sdd/python/sdd_scripts/sdd_state.py set-phase --run-id R --phase readiness --status pass",
    "python .sdd/python/sdd_scripts/sdd_full_planner.py record --feat 1 --phase readiness --verdict GO",
    "python .sdd/python/sdd_scripts/query_console_db.py runs --feat 1",
    'python -c "from sdd_lib import layered_config, combos"',
    "python -c \"import sqlite3; c=sqlite3.connect('workspace/db/console.db'); "
    "print(c.execute('SELECT phase, status FROM run_phases').fetchall())\"",
    "sqlite3 -readonly workspace/db/console.db \"SELECT * FROM run_phases\"",
    "sqlite3 --readonly workspace/db/console.db \"SELECT * FROM runs\"",
    "sqlite3 other.db \"UPDATE t SET x=1\"",
    "python -m pytest -q tests/test_phase_guard.py",
    "python -c \"print('hello'.replace('h', 'j'))\"",
    "grep -rn record_phase .sdd/python",
    "python .sdd/python/sdd_scripts/delivery_gate.py record-readiness --feat-number 1",
]


@pytest.mark.parametrize("cmd", DENY)
def test_denied(cmd):
    assert _run(cmd) == 2, cmd


@pytest.mark.parametrize("cmd", ALLOW)
def test_allowed(cmd):
    assert _run(cmd) == 0, cmd


def test_malformed_payloads_allowed():
    for raw in ("", "not json", "[]", '{"tool_input": "x"}', '{"tool_input": {"command": 3}}'):
        with patch.object(sys, "stdin", io.StringIO(raw)):
            assert bsf.main() == 0


def test_deny_message_and_audit(monkeypatch, tmp_path, capsys):
    (tmp_path / ".sdd").mkdir()
    audit = tmp_path / "audit"
    monkeypatch.setattr(bsf, "project_root_for_hook", lambda: tmp_path)
    monkeypatch.setenv("SDD_AUDIT_DIR", str(audit))
    monkeypatch.delenv("SDD_AUDIT_DIR_MODE", raising=False)
    assert _run("DB_PASSWORD=hunter2 cat ~/.sdd/delivery-gate.key") == 2
    err = capsys.readouterr().err
    assert "CAUSE: [STATE_FORGERY_BLOCKED]" in err and err.startswith("ERROR: ")
    rows = [json.loads(x) for x in
            (audit / "state-forgery.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["rule"] == "hmac_key_access" and rows[-1]["decision"] == "DENY"
    assert "hunter2" not in rows[-1]["command_excerpt"]


def test_registered_in_settings_after_bash_powershell_hooks():
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    groups = [g for g in settings["hooks"]["PreToolUse"] if g.get("matcher") == "Bash|PowerShell"]
    assert len(groups) == 1
    last = groups[0]["hooks"][-1]
    assert "_hook.run('sdd_hooks.block_state_forgery')" in last["command"]
    assert last["timeout"] == 30


def test_docstring_documents_script_on_disk_limit():
    doc = bsf.__doc__ or ""
    assert "script" in doc.lower() and "disque" in doc.lower()

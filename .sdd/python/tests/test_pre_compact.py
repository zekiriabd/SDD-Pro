"""Hook PreCompact (`sdd_hooks/pre_compact.py`) + réinjection post-compaction.

Correctif 2026-12-11 : après une compaction en plein `/sdd-full`,
l'orchestrateur perdait l'état du run (la bannière SessionStart est
statique). Le hook PreCompact écrit un instantané déterministe de
`console.db` ; `session_start` le réinjecte pour `source == "compact"` seulement.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

_PY_ROOT = Path(__file__).resolve().parent.parent
if str(_PY_ROOT) not in sys.path:
    sys.path.insert(0, str(_PY_ROOT))

import _hook  # noqa: E402
from sdd_hooks import pre_compact, session_start  # noqa: E402
from sdd_lib.console_db import (  # noqa: E402
    connect, ensure_initialized, insert_event, upsert_run, upsert_run_phase,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def fake_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    for d in (".sdd/agents", ".sdd/commands", "workspace/db", "workspace/.sys"):
        (root / d).mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setenv("SDD_REPO_ROOT", str(root))
    monkeypatch.delenv("SDD_CONSOLE_DB_PATH", raising=False)
    monkeypatch.delenv("SDD_CONSOLE_DB_PATH_MODE", raising=False)
    return root


def _db(root: Path) -> Path:
    return root / "workspace" / "db" / "console.db"


def _seed_run(db: Path, *, run_id: str = "run-abc", feat_n: int = 12,
              status: str = "running", command: str = "/sdd-full",
              started_at: str = "2026-12-11T10:00:00.000Z") -> None:
    ensure_initialized(db)
    with connect(db) as conn:
        upsert_run(conn, run_id=run_id, command=command, feat_n=feat_n,
                   feat_name="Login", started_at=started_at, status=status,
                   current_phase="dev_backend")
        upsert_run_phase(conn, run_id=run_id, phase="feat_validate", status="pass")
        upsert_run_phase(conn, run_id=run_id, phase="dev_backend", status="running")
        insert_event(conn, event_type="phase.end", run_id=run_id, feat_n=feat_n,
                     phase="api_gate",
                     payload={"status": "fail", "payload": {"error": "API gate RED: 3 endpoints"}})
        insert_event(conn, event_type="phase.end", run_id=run_id, feat_n=feat_n,
                     phase="feat_validate", payload={"status": "pass"})
        insert_event(conn, event_type="custom", run_id=run_id, payload="not-json-dict")


# ---------------------------------------------------------------------------
# Instantané
# ---------------------------------------------------------------------------

class TestSnapshot:
    def test_with_running_run(self, fake_repo: Path) -> None:
        _seed_run(_db(fake_repo))
        _seed_run(_db(fake_repo), run_id="run-done", status="completed")
        path = pre_compact.run(trigger="auto")
        assert path == fake_repo / "workspace" / ".sys" / ".context" / "resume-snapshot.md"
        text = path.read_text(encoding="utf-8")
        assert text.startswith("<!-- sdd-resume-snapshot runs=1 -->")
        assert "FEAT 12 — Login · run `run-abc`" in text
        assert "`/sdd-full`" in text and "`dev_backend`" in text
        assert "| feat_validate | pass |" in text
        assert "| dev_backend | running |" in text
        assert "[api_gate] API gate RED: 3 endpoints" in text
        assert "`/sdd-full 12 --resume`" in text
        assert "run-done" not in text
        assert "trigger=auto" in text
        assert "Généré : 20" in text  # horodatage

    def test_at_most_three_runs_most_recent_first(self, fake_repo: Path) -> None:
        for i in range(5):
            _seed_run(_db(fake_repo), run_id=f"run-{i}", feat_n=i + 1,
                      started_at=f"2026-12-1{i}T10:00:00.000Z")
        with connect(_db(fake_repo)) as conn:  # updated_at identiques → started_at départage
            conn.execute("UPDATE runs SET updated_at = '2026-12-11'")
        text = pre_compact.run().read_text(encoding="utf-8")
        assert "runs=3" in text
        assert "run-4" in text and "run-3" in text and "run-2" in text
        assert "run-1" not in text and "run-0" not in text

    def test_dev_run_resume_command(self, fake_repo: Path) -> None:
        _seed_run(_db(fake_repo), command="/dev-run", feat_n=7)
        text = pre_compact.run().read_text(encoding="utf-8")
        assert "`/dev-run 7 --resume`" in text

    def test_hook_runs_are_ignored(self, fake_repo: Path) -> None:
        _seed_run(_db(fake_repo), command="hook")
        text = pre_compact.run().read_text(encoding="utf-8")
        assert "runs=0" in text and "Aucun run actif" in text

    def test_without_running_run(self, fake_repo: Path) -> None:
        _seed_run(_db(fake_repo), status="completed")
        text = pre_compact.run().read_text(encoding="utf-8")
        assert text.startswith("<!-- sdd-resume-snapshot runs=0 -->")
        assert "Aucun run actif" in text

    def test_database_absent(self, fake_repo: Path) -> None:
        assert not _db(fake_repo).exists()
        text = pre_compact.run().read_text(encoding="utf-8")
        assert "runs=0" in text and "console.db absente" in text
        assert not _db(fake_repo).exists(), "le hook ne doit jamais créer la base"

    def test_overwrites_previous_snapshot(self, fake_repo: Path) -> None:
        _seed_run(_db(fake_repo))
        pre_compact.run()
        with connect(_db(fake_repo)) as conn:
            conn.execute("UPDATE runs SET status = 'completed'")
        text = pre_compact.run().read_text(encoding="utf-8")
        assert "run-abc" not in text and "runs=0" in text

    def test_size_cap(self) -> None:
        huge = [{
            "run_id": f"run-{i}" * 10, "command": "/sdd-full", "feat_n": i,
            "feat_name": "N" * 500, "current_phase": "dev_backend",
            "started_at": "2026-12-11T10:00:00Z",
            "phases": [(f"phase_{j}" * 5, "pass") for j in range(60)],
            "errors": [("api_gate", "é" * 400) for _ in range(5)],
        } for i in range(3)]
        text = pre_compact.build_snapshot(huge, now=datetime(2026, 12, 11, tzinfo=timezone.utc))
        assert len(text.encode("utf-8")) <= pre_compact.MAX_SNAPSHOT_BYTES
        assert "tronqué" in text
        assert text.startswith("<!-- sdd-resume-snapshot runs=3 -->")

    def test_errors_are_truncated(self) -> None:
        msg = pre_compact._error_text("phase.end", json.dumps({"status": "fail", "error": "x" * 999}))
        assert len(msg) <= pre_compact.MAX_ERROR_CHARS

    def test_main_never_raises(self, fake_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        def boom(*_a, **_k):
            raise RuntimeError("boom")
        monkeypatch.setattr(pre_compact, "run", boom)
        monkeypatch.setattr(sys, "stdin", io.StringIO('{"trigger":"manual"}'))
        assert pre_compact.main() == 0


class TestWiring:
    def test_informational(self) -> None:
        assert "sdd_hooks.pre_compact" in _hook.INFORMATIONAL_HOOKS
        assert _hook._crash_exit_code("sdd_hooks.pre_compact") == 0

    def test_settings_precompact_wired(self) -> None:
        settings = json.loads(
            (_PY_ROOT.parent.parent / ".claude" / "settings.json").read_text(encoding="utf-8"))
        groups = settings["hooks"]["PreCompact"]
        cmds = [h for g in groups for h in g["hooks"]]
        assert any("_hook.run('sdd_hooks.pre_compact')" in h["command"] for h in cmds)
        assert {g.get("matcher") for g in groups} == {"manual|auto"}
        assert all(h.get("timeout") == 30 for h in cmds)

    def test_launcher_subprocess_writes_snapshot(self, fake_repo: Path) -> None:
        """Chemin réel : `_hook.py` + payload JSON sur stdin (pas de pipe PS 5.1)."""
        _seed_run(_db(fake_repo))
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(fake_repo), SDD_REPO_ROOT=str(fake_repo))
        env.pop("SDD_CONSOLE_DB_PATH", None)
        env.pop("SDD_CONSOLE_DB_PATH_MODE", None)
        r = subprocess.run(
            [sys.executable, str(_PY_ROOT / "_hook.py"), "sdd_hooks.pre_compact"],
            input=json.dumps({"hook_event_name": "PreCompact", "trigger": "manual"}),
            capture_output=True, text=True, encoding="utf-8", env=env, timeout=60,
        )
        assert r.returncode == 0, r.stderr
        text = (fake_repo / "workspace" / ".sys" / ".context" / "resume-snapshot.md").read_text(
            encoding="utf-8")
        assert "trigger=manual" in text and "`/sdd-full 12 --resume`" in text


# ---------------------------------------------------------------------------
# session_start : réinjection post-compaction
# ---------------------------------------------------------------------------

def _ctx(payload: dict) -> str:
    return payload["hookSpecificOutput"]["additionalContext"]


class TestSessionStartCompact:
    @pytest.fixture(autouse=True)
    def _no_ci(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("CI", raising=False)
        monkeypatch.delenv("SDD_DISABLE_SESSION_START", raising=False)

    def _snapshot(self, fake_repo: Path) -> Path:
        _seed_run(_db(fake_repo))
        return pre_compact.run(trigger="auto")

    def test_compact_with_fresh_snapshot(self, fake_repo: Path) -> None:
        snap = self._snapshot(fake_repo)
        ctx = _ctx(session_start.emit("compact", snapshot=snap))
        assert ctx.startswith(session_start._BANNER_FULL), "bannière d'abord, inchangée"
        tail = ctx[len(session_start._BANNER_FULL):]
        assert "# État du run avant compaction" in tail
        assert "`/sdd-full 12 --resume`" in tail
        assert len(tail.encode("utf-8")) <= 4096

    def test_compact_default_path_resolution(self, fake_repo: Path) -> None:
        self._snapshot(fake_repo)
        assert "run-abc" in _ctx(session_start.emit("compact"))

    def test_compact_with_stale_snapshot(self, fake_repo: Path) -> None:
        snap = self._snapshot(fake_repo)
        old = time.time() - 25 * 3600
        os.utime(snap, (old, old))
        assert _ctx(session_start.emit("compact", snapshot=snap)) == session_start._BANNER_FULL

    def test_compact_without_active_run(self, fake_repo: Path) -> None:
        snap = pre_compact.run()  # base absente → runs=0
        assert _ctx(session_start.emit("compact", snapshot=snap)) == session_start._BANNER_FULL

    def test_compact_without_snapshot(self, fake_repo: Path) -> None:
        missing = fake_repo / "nope.md"
        assert _ctx(session_start.emit("compact", snapshot=missing)) == session_start._BANNER_FULL

    def test_compact_block_is_capped(self, fake_repo: Path) -> None:
        snap = fake_repo / "big.md"
        snap.write_text("<!-- sdd-resume-snapshot runs=1 -->\n" + "é" * 10000, encoding="utf-8")
        tail = _ctx(session_start.emit("compact", snapshot=snap))[len(session_start._BANNER_FULL):]
        assert len(tail.encode("utf-8")) <= 4096 + 1

    @pytest.mark.parametrize("source", [None, "startup", "resume", "clear"])
    def test_other_sources_unchanged(self, fake_repo: Path, source: str | None) -> None:
        snap = self._snapshot(fake_repo)
        assert _ctx(session_start.emit(source, snapshot=snap)) == session_start._BANNER_FULL
        assert _ctx(session_start.emit(source)) == _ctx(session_start.emit())

    def test_main_reads_source_from_stdin(self, fake_repo: Path,
                                          monkeypatch: pytest.MonkeyPatch,
                                          capsys: pytest.CaptureFixture[str]) -> None:
        self._snapshot(fake_repo)
        monkeypatch.setattr(session_start, "_rebuild_claude_facade_best_effort", lambda: None)
        monkeypatch.setattr(session_start, "_rotate_audit_logs_best_effort", lambda: None)
        for source, expect in (("compact", True), ("startup", False)):
            monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
                {"hook_event_name": "SessionStart", "source": source})))
            assert session_start.main() == 0
            ctx = _ctx(json.loads(capsys.readouterr().out))
            assert ("État du run avant compaction" in ctx) is expect, source

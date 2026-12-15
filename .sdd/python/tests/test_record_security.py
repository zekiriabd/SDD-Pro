"""`delivery_gate.py record-security` — revue sécurité bloquante + preuve déterministe.

Prouve que la preuve `security` (check requis par /sdd-full et /sdd-review) :
  - n'est passée que pour un rapport security-reviewer de la bonne FEAT, en
    SecurityMode full, verdict GREEN/YELLOW, sans finding ≥ SecurityFailOn ni
    classe hard-blocking (quelle que soit sa sévérité) ;
  - exige que chaque finding critical/serious/hard-blocking soit ANCRÉ dans le
    code réel : fichier existant sous workspace/src (ni `..`, ni absolu hors
    arbre) contenant le snippet (espaces normalisés) — sinon
    [SECURITY_FINDING_UNPROVEN] (fail-closed) ;
  - refuse un rapport absent ou un scan vide (files_scanned 0 avec sources).

Isolation : faux dépôt sous tmp_path ($SDD_REPO_ROOT), clé HMAC sous un faux
dossier utilisateur, console.db redirigée sous le faux dépôt.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

_PY_ROOT = Path(__file__).resolve().parent.parent
if str(_PY_ROOT) not in sys.path:
    sys.path.insert(0, str(_PY_ROOT))

from sdd_lib import delivery_gate as dg  # noqa: E402
from sdd_scripts import delivery_gate as cli  # noqa: E402

FEAT = 7
SRC_LINE = 'var sql = "SELECT * FROM Users WHERE Name = \'" + name + "\'";'


@pytest.fixture()
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    r = tmp_path / "repo"
    for d in (".sdd/agents", ".sdd/commands", "workspace/stack",
              "workspace/.sys/.validation", "workspace/src/Api"):
        (r / d).mkdir(parents=True, exist_ok=True)
    (r / "workspace" / "stack" / "stack.md").write_text(
        "# Stack\n\n## Project Config\nSecurityMode: full\n", encoding="utf-8")
    (r / "workspace" / "src" / "Api" / "UserRepo.cs").write_text(
        "class UserRepo {\n    void Find(string name) {\n        " + SRC_LINE + "\n    }\n}\n",
        encoding="utf-8")
    (tmp_path / "outside.cs").write_text(SRC_LINE, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("SDD_REPO_ROOT", str(r))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    for k in list(os.environ):
        if any(k.upper().startswith(p) for p in dg.BYPASS_ENV_PREFIXES):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.chdir(tmp_path)
    return r


def _item(cls: str = "[SEC_XSS_RISK]", file: str = "workspace/src/Api/UserRepo.cs",
          snippet: str = SRC_LINE, line: int = 3) -> dict:
    return {"class": cls, "owasp": "A03", "file": file, "line": line, "snippet": snippet,
            "explanation": "x", "fix_hint": "y", "cwe": "CWE-79"}


def _report(*, verdict: str = "🟢 GREEN", feat: object = f"{FEAT}-Demo", mode: str = "full",
            fail_on: str = "critical", files_scanned: int = 1,
            items: dict[str, list[dict]] | None = None) -> dict:
    items = items or {}
    issues = {s: {"count": len(items.get(s, [])), "items": items.get(s, []),
                  "truncated": False, "total_in_bucket": len(items.get(s, []))}
              for s in ("critical", "serious", "moderate", "minor")}
    return {"FEAT": feat, "mode": "scan",
            "config": {"SecurityMode": mode, "SecurityFailOn": fail_on},
            "scan": {"files_scanned": files_scanned},
            "issues": issues,
            "summary": {"total_issues": sum(len(v) for v in items.values()),
                        "verdict": verdict}}


def _eval(root: Path, payload: dict) -> tuple[bool, dict]:
    return cli.evaluate_security_report(payload, FEAT, root)


def _write(root: Path, payload: dict) -> Path:
    p = root / "workspace" / ".sys" / ".validation" / f"{FEAT}-security-scan.json"
    p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return p


def _record(root: Path) -> int:
    return cli.main(["record-security", "--feat-number", str(FEAT), "--run-id", "run-s"])


def _last_details() -> dict:
    row = dg._fetch_rows(FEAT, "security")[-1]
    assert row["producer"] == "delivery_gate.py:record-security" and row["hmac"]
    return json.loads(row["details_json"])


# --------------------------------------------------------------------------- #
# Verdict / seuil
# --------------------------------------------------------------------------- #

def test_green_accepted_and_recorded(root):
    _write(root, _report())
    assert _record(root) == 0
    d = _last_details()
    assert d["verdict"] == "GREEN" and d["blocking_findings"] == 0
    assert d["unproven_findings"] == 0
    assert dg._semantic_problem("security", dg._fetch_rows(FEAT, "security")[-1]) is None


def test_red_refused(root, capsys):
    _write(root, _report(verdict="🔴 RED",
                         items={"critical": [_item("[SEC_XSS_RISK]")]}))
    assert _record(root) == 2
    assert "CAUSE: [SECURITY_RED]" in capsys.readouterr().err
    assert dg._fetch_rows(FEAT, "security")[-1]["passed"] == 0


def test_warn_below_threshold_accepted(root):
    ok, d = _eval(root, _report(verdict="🟡 WARN", fail_on="critical",
                                items={"serious": [_item("[SEC_IDOR]")],
                                       "moderate": [_item("[SEC_HEADERS_MISSING]",
                                                          snippet="absent ailleurs")]}))
    assert ok, d
    assert d["verdict"] == "YELLOW" and d["blocking_findings"] == 0
    assert d["unproven_findings"] == 0   # moderate non hard-blocking : pas de preuve exigée


def test_finding_at_threshold_refused(root):
    ok, d = _eval(root, _report(verdict="🟡 WARN", fail_on="serious",
                                items={"serious": [_item("[SEC_IDOR]")]}))
    assert not ok and d["blocking_findings"] == 1


def test_hard_blocking_class_in_minor_refused(root):
    ok, d = _eval(root, _report(verdict="🟡 WARN",
                                items={"minor": [_item("[SEC_SQL_INJECTION]")]}))
    assert not ok
    assert d["blocking_findings"] == 1 and d["error_class"] == "SECURITY_RED"


# --------------------------------------------------------------------------- #
# Preuve déterministe
# --------------------------------------------------------------------------- #

def test_snippet_absent_from_file_is_unproven(root, capsys):
    _write(root, _report(verdict="🟡 WARN",
                         items={"serious": [_item("[SEC_IDOR]",
                                                  snippet="return db.Users.Find(id);")]}))
    assert _record(root) == 2
    err = capsys.readouterr().err
    assert "CAUSE: [SECURITY_FINDING_UNPROVEN]" in err
    d = _last_details()
    assert d["unproven_findings"] == 1 and "snippet absent" in d["unproven"][0]["reason"]


def test_snippet_whitespace_is_normalized(root):
    loose = "  var sql  =   \"SELECT * FROM Users WHERE Name = '\"\n + name + \"'\";  "
    ok, d = _eval(root, _report(verdict="🟡 WARN", items={"serious": [_item(snippet=loose)]}))
    assert ok, d


def test_empty_snippet_is_unproven(root):
    ok, d = _eval(root, _report(verdict="🟡 WARN", items={"serious": [_item(snippet="  ")]}))
    assert not ok and d["unproven_findings"] == 1


@pytest.mark.parametrize("path", [
    "workspace/src/../../outside.cs",          # remonte hors de l'arbre
    "../outside.cs",
    "workspace/stack/stack.md",                # existe, mais hors workspace/src
    "workspace/src/Api/Missing.cs",            # sous workspace/src mais inexistant
])
def test_path_outside_src_or_missing_is_unproven(root, path):
    ok, d = _eval(root, _report(verdict="🟡 WARN",
                                items={"serious": [_item(file=path, snippet="SecurityMode")]}))
    assert not ok and d["unproven_findings"] == 1 and d["error_class"] == \
        "SECURITY_FINDING_UNPROVEN"


def test_absolute_path_outside_tree_is_unproven(root, tmp_path):
    ok, d = _eval(root, _report(verdict="🟡 WARN",
                                items={"serious": [_item(file=str(tmp_path / "outside.cs"))]}))
    assert not ok and "hors de workspace/src" in d["unproven"][0]["reason"]


def test_absolute_path_inside_src_is_accepted(root):
    p = root / "workspace" / "src" / "Api" / "UserRepo.cs"
    ok, d = _eval(root, _report(verdict="🟡 WARN", items={"serious": [_item(file=str(p))]}))
    assert ok, d


def test_symlink_leaving_src_is_unproven(root, tmp_path):
    link = root / "workspace" / "src" / "Api" / "link.cs"
    try:
        link.symlink_to(tmp_path / "outside.cs")
    except (OSError, NotImplementedError):
        pytest.skip("liens symboliques indisponibles sur cette machine")
    ok, d = _eval(root, _report(verdict="🟡 WARN",
                                items={"serious": [_item(file="workspace/src/Api/link.cs")]}))
    assert not ok and d["unproven_findings"] == 1


# --------------------------------------------------------------------------- #
# Rapport : FEAT, mode, présence, couverture du scan
# --------------------------------------------------------------------------- #

def test_other_feat_refused(root):
    ok, d = _eval(root, _report(feat=f"{FEAT + 1}-Other"))
    assert not ok and "attendu" in d["reason"]
    ok, _ = _eval(root, _report(feat=f"{FEAT}0-Prefix"))   # 70 ≠ 7 : préfixe ENTIER
    assert not ok


@pytest.mark.parametrize("mode", ["off", "manual"])
def test_security_mode_off_or_manual_refused(root, mode):
    ok, d = _eval(root, _report(mode=mode))
    assert not ok
    assert "/sdd-full exige la revue sécurité — mettre SecurityMode: full ou utiliser " \
           "/sdd-poc" in d["reason"]


def test_absent_report_refused(root, capsys):
    assert _record(root) == 2
    assert "CAUSE: [SECURITY_RED]" in capsys.readouterr().err
    row = dg._fetch_rows(FEAT, "security")[-1]
    assert row["passed"] == 0 and "illisible" in json.loads(row["details_json"])["reason"]


def test_absent_report_with_manual_mode_explains(root):
    (root / "workspace" / "stack" / "stack.md").write_text(
        "# Stack\n\n## Project Config\nSecurityMode: manual\n", encoding="utf-8")
    assert _record(root) == 2
    assert "SecurityMode: full" in _last_details()["reason"]


def test_files_scanned_zero_with_sources_refused(root):
    ok, d = _eval(root, _report(files_scanned=0))
    assert not ok and "files_scanned" in d["reason"]


def test_files_scanned_zero_without_sources_accepted(root):
    (root / "workspace" / "src" / "Api" / "UserRepo.cs").unlink()
    ok, d = _eval(root, _report(files_scanned=0))
    assert ok, d


def test_record_security_is_a_known_producer():
    assert "security" in dg.KNOWN_CHECKS
    assert "delivery_gate.py:record-security" in dg.PRODUCERS

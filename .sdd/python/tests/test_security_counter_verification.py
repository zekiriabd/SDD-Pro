"""Contre-vérification adversariale des findings sécurité bloquants (phase 2).

`record-security` retire un finding bloquant du compte UNIQUEMENT si
`{n}-adversarial.json` (lié au rapport lu par `security_report_sha256`) le
réfute : même classe + fichier + snippet normalisés, `refuted` true,
`confidence` ≥ 0.8, preuve ancrée sous workspace/src, classe réfutable.
Tout le reste est fail-closed. Un `security_missed[]` prouvé et bloquant compte.
"""
from __future__ import annotations

import hashlib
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

FEAT = 9
VULN = 'var url = request.Query["target"];'
GUARD = "if (!AllowedHosts.Contains(new Uri(url).Host)) return Results.Forbid();"
SECRET = 'const string ApiKey = "sk_live_123";'
OTHER = "var x = Load(id);"


@pytest.fixture()
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    r = tmp_path / "repo"
    for d in (".sdd/agents", ".sdd/commands", "workspace/stack",
              "workspace/.sys/.validation", "workspace/src/Api"):
        (r / d).mkdir(parents=True, exist_ok=True)
    (r / "workspace" / "stack" / "stack.md").write_text(
        "# Stack\n\n## Project Config\nSecurityMode: full\n", encoding="utf-8")
    (r / "workspace" / "src" / "Api" / "Proxy.cs").write_text(
        "class Proxy {\n  void Go() {\n    " + VULN + "\n    " + GUARD + "\n    "
        + SECRET + "\n    " + OTHER + "\n  }\n}\n", encoding="utf-8")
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


FILE = "workspace/src/Api/Proxy.cs"


def _item(cls: str = "[SEC_SSRF_RISK]", snippet: str = VULN, file: str = FILE) -> dict:
    return {"class": cls, "file": file, "line": 3, "snippet": snippet, "cwe": "CWE-918"}


def _report(items: dict[str, list[dict]], verdict: str = "🔴 RED") -> dict:
    issues = {s: {"count": len(items.get(s, [])), "items": items.get(s, [])}
              for s in ("critical", "serious", "moderate", "minor")}
    return {"FEAT": f"{FEAT}-Demo", "config": {"SecurityMode": "full",
                                              "SecurityFailOn": "critical"},
            "scan": {"files_scanned": 1}, "issues": issues,
            "summary": {"verdict": verdict}}


def _verif(finding: dict, *, refuted: object = True, confidence: object = 0.9,
           proof: object = None) -> dict:
    return {"finding": {k: finding[k] for k in ("class", "file", "line", "snippet")},
            "refuted": refuted, "confidence": confidence,
            "argument": "l'hôte est filtré par une allow-list avant tout appel sortant",
            "proof": {"file": FILE, "line": 4, "snippet": GUARD} if proof is None else proof}


def _val(root: Path) -> Path:
    return root / "workspace" / ".sys" / ".validation"


def _write_report(root: Path, payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    (_val(root) / f"{FEAT}-security-scan.json").write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


def _write_adv(root: Path, sha: str | None, verifs: list[dict] | None = None,
               missed: list[dict] | None = None, raw: str | None = None) -> None:
    p = _val(root) / f"{FEAT}-adversarial.json"
    if raw is not None:
        p.write_text(raw, encoding="utf-8")
        return
    p.write_text(json.dumps({"feat": FEAT, "verdict": "informational", "attacks": [],
                             "security_report_sha256": sha,
                             "security_verifications": verifs or [],
                             "security_missed": missed or []}), encoding="utf-8")


def _record() -> int:
    return cli.main(["record-security", "--feat-number", str(FEAT), "--run-id", "run-cv"])


def _last_details() -> dict:
    return json.loads(dg._fetch_rows(FEAT, "security")[-1]["details_json"])


def _setup(root: Path, finding: dict, verif: dict | None, **kw) -> None:
    sha = _write_report(root, _report({"critical": [finding]}))
    _write_adv(root, kw.pop("sha", sha), [verif] if verif else [], **kw)


# --------------------------------------------------------------------------- #

def test_valid_refutation_makes_deliverable_and_is_traced(root):
    f = _item()
    _setup(root, f, _verif(f))
    assert _record() == 0
    d = _last_details()
    assert d["blocking_findings"] == 0
    assert d["verdict_reported"] == "RED" and d["verdict"] == "YELLOW"
    assert "SECURITY_FINDING_REFUTED" in d["verdict_note"]
    assert d["adversarial"]["status"] == "used"
    [r] = d["refuted_findings"]
    assert r["class"] == "[SEC_SSRF_RISK]" and r["confidence"] == 0.9
    assert r["proof"]["file"] == FILE and "AllowedHosts" in r["proof"]["snippet"]
    assert dg._semantic_problem("security", dg._fetch_rows(FEAT, "security")[-1]) is None
    log = (dg.audit_dir_path() / dg.AUDIT_LOG_NAME).read_text(encoding="utf-8")
    assert '"event": "security_finding_refuted"' in log


def test_confidence_079_still_blocking(root):
    f = _item()
    _setup(root, f, _verif(f, confidence=0.79))
    assert _record() == 2
    d = _last_details()
    assert d["blocking_findings"] == 1 and d["refuted_findings"] == []
    assert "confidence 0.79" in d["refutations_rejected"][0]["reason"]


@pytest.mark.parametrize("proof", [
    {},                                                       # preuve vide
    "pas un objet",                                          # preuve non dict
    {"file": FILE, "snippet": "AllowedHosts.ContainsKey(x)"},  # snippet introuvable
    {"file": "workspace/stack/stack.md", "snippet": "SecurityMode"},  # hors src
])
def test_missing_or_unfound_proof_still_blocking(root, proof):
    f = _item()
    _setup(root, f, _verif(f, proof=proof))
    assert _record() == 2
    d = _last_details()
    assert d["blocking_findings"] == 1 and d["refuted_findings"] == []
    assert d["refutations_rejected"]


@pytest.mark.parametrize("cls,snippet", [("[SEC_SECRET_HARDCODED]", SECRET),
                                         ("[SEC_SQL_INJECTION]", OTHER)])
def test_never_refutable_class_still_blocking(root, cls, snippet):
    f = _item(cls, snippet=snippet)
    _setup(root, f, _verif(f, confidence=1.0))
    assert _record() == 2
    d = _last_details()
    assert d["blocking_findings"] == 1
    assert "non réfutable" in d["refutations_rejected"][0]["reason"]


def test_sha_mismatch_ignores_refutation(root):
    f = _item()
    _setup(root, f, _verif(f), sha="0" * 64)
    assert _record() == 2
    d = _last_details()
    assert d["adversarial"]["status"] == "ignored"
    assert "security_report_sha256" in d["adversarial"]["reason"]
    assert d["blocking_findings"] == 1 and d["refuted_findings"] == []
    assert "contre-vérification adversariale ignorée" in d["reason"]
    log = (dg.audit_dir_path() / dg.AUDIT_LOG_NAME).read_text(encoding="utf-8")
    assert "security_counter_verification_ignored" in log


@pytest.mark.parametrize("raw", ["{pas du json", "[1, 2]",
                                 '{"security_report_sha256": "SHA", '
                                 '"security_verifications": "x"}'])
def test_invalid_adversarial_json_ignored(root, raw):
    sha = _write_report(root, _report({"critical": [_item()]}))
    _write_adv(root, None, raw=raw.replace("SHA", sha))
    assert _record() == 2
    d = _last_details()
    assert d["adversarial"]["status"] == "ignored" and d["blocking_findings"] == 1


@pytest.mark.parametrize("mutate", [
    lambda v: v["finding"].update({"class": "[SEC_BROKEN_AUTHZ]"}),
    lambda v: v["finding"].update({"file": "workspace/src/Api/Other.cs"}),
    lambda v: v["finding"].update({"snippet": OTHER}),
])
def test_wrong_finding_match_ignored(root, mutate):
    f = _item()
    v = _verif(f)
    mutate(v)
    _setup(root, f, v)
    assert _record() == 2
    d = _last_details()
    assert d["blocking_findings"] == 1 and d["refuted_findings"] == []
    assert d["adversarial"]["unmatched_verifications"] == 1


def test_match_normalizes_whitespace_and_path(root):
    f = _item()
    v = _verif(f)
    v["finding"]["snippet"] = "  var url =\n request.Query[\"target\"];  "
    v["finding"]["file"] = "./" + FILE.replace("/", "\\")
    v["finding"]["class"] = "SEC_SSRF_RISK"
    _setup(root, f, v)
    assert _record() == 0


def test_contradicting_verifications_keep_blocking(root):
    f = _item()
    sha = _write_report(root, _report({"critical": [f]}))
    _write_adv(root, sha, [_verif(f), _verif(f, refuted=False)])
    assert _record() == 2


def test_hidden_blocking_findings_not_refutable(root):
    """Un bucket annonçant plus de findings qu'il n'en montre reste bloquant."""
    f = _item()
    payload = _report({"critical": [f]})
    payload["issues"]["critical"]["count"] = 2
    sha = _write_report(root, payload)
    _write_adv(root, sha, [_verif(f)])
    assert _record() == 2
    d = _last_details()
    assert d["blocking_findings"] == 1 and len(d["refuted_findings"]) == 1
    assert d["verdict"] == "RED"


def test_proven_missed_finding_blocks(root):
    sha = _write_report(root, _report({}, verdict="🟢 GREEN"))
    missed = {"class": "[SEC_BROKEN_AUTHZ]", "severity": "minor", "file": FILE,
              "line": 6, "snippet": OTHER}
    _write_adv(root, sha, missed=[missed])
    assert _record() == 2
    d = _last_details()
    assert d["blocking_findings"] == 1 and d["missed_findings"][0]["class"] == \
        "[SEC_BROKEN_AUTHZ]"
    assert "manqué" in d["reason"]


def test_unproven_or_minor_missed_finding_ignored(root):
    sha = _write_report(root, _report({}, verdict="🟢 GREEN"))
    _write_adv(root, sha, missed=[
        {"class": "[SEC_BROKEN_AUTHZ]", "severity": "critical", "file": FILE,
         "snippet": "absent du code"},
        {"class": "[SEC_HEADERS_MISSING]", "severity": "minor", "file": FILE,
         "snippet": OTHER}])
    assert _record() == 0
    d = _last_details()
    assert d["missed_findings"] == [] and len(d["missed_ignored"]) == 2


def test_no_adversarial_file_keeps_phase1_behaviour(root):
    _write_report(root, _report({"critical": [_item()]}))
    assert _record() == 2
    assert _last_details()["adversarial"]["status"] == "absent"


def test_security_blockers_lists_items_and_sha(root, capsys):
    sha = _write_report(root, _report({"critical": [_item()],
                                       "minor": [_item("[SEC_SECRET_HARDCODED]", SECRET)]}))
    assert cli.main(["security-blockers", "--feat-number", str(FEAT)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["security_report_sha256"] == sha and out["blocking_total"] == 2
    assert {b["class"]: b["refutable"] for b in out["blocking"]} == {
        "[SEC_SSRF_RISK]": True, "[SEC_SECRET_HARDCODED]": False}
    assert dg._fetch_rows(FEAT, "security") == []        # lecture seule

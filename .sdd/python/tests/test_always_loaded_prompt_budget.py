"""Budget des deux prompts chargés dans CHAQUE session et CHAQUE sous-agent.

Le fichier-mémoire CLAUDE.md (généré depuis `.sdd/entrypoint-body.md`) et la
rule output-protocol de la façade (générée depuis `.sdd/rules/output-protocol.md`,
seule rule sans frontmatter `paths:`) sont injectés 15 à 20 fois par FEAT.
Allègement 2026-12-11 : 16,4 Ko + 16,6 Ko -> ~7,7 Ko + ~5,5 Ko ; le détail est
parti dans `.sdd/docs/framework-reference.md` et
`.sdd/docs/output-protocol-reference.md` (Read on-demand).

Ce test verrouille :
- l'entrypoint à <= 155 lignes (budget de l'ADR `governance-major-prompts-trim`) ;
- `output-protocol.md` à <= 6 Ko ;
- la présence des sections normatives citées ailleurs dans `.sdd/`
  (§2.4, §3, §4, §7.2, §7.3, §7.5, §10.bis) et des contrats parsés par
  build_loop / hooks (format ERROR 3L, labels fermés).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.smoke

SDD_HOME = Path(__file__).resolve().parents[2]  # .sdd/
ENTRYPOINT = SDD_HOME / "entrypoint-body.md"
OUTPUT_PROTOCOL = SDD_HOME / "rules" / "output-protocol.md"

ENTRYPOINT_MAX_LINES = 155
OUTPUT_PROTOCOL_MAX_BYTES = 6 * 1024

LABELS = (
    "ANALYSIS", "ELICITOR", "ROUTER", "PO", "VALIDATE", "PLAN", "ARCH",
    "CONSTITUTION", "DEV-BACKEND", "DEV-FRONTEND", "QA", "CODE-REVIEW",
    "SPEC-REVIEW", "SECURITY", "ARCH-REVIEW", "ADV-REVIEW", "REVERSE",
    "SPECBOOK", "DONE",
)


def _text(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def test_entrypoint_line_budget():
    n = len(_text(ENTRYPOINT).splitlines())
    assert n <= ENTRYPOINT_MAX_LINES, (
        f"entrypoint-body.md = {n} lignes > {ENTRYPOINT_MAX_LINES} "
        f"(chargé dans chaque session : déplacer le détail vers "
        f".sdd/docs/framework-reference.md)"
    )


def test_output_protocol_byte_budget():
    size = len(OUTPUT_PROTOCOL.read_bytes())
    assert size <= OUTPUT_PROTOCOL_MAX_BYTES, (
        f"output-protocol.md = {size} o > {OUTPUT_PROTOCOL_MAX_BYTES} o "
        f"(rule universelle : exemples et historique -> "
        f".sdd/docs/output-protocol-reference.md)"
    )


def test_output_protocol_keeps_cited_sections():
    text = _text(OUTPUT_PROTOCOL)
    for sec in ("2.4", "3", "4", "5", "7.2", "7.3", "7.5", "8", "9", "10", "10.bis"):
        assert re.search(rf"^#{{2,3}} {re.escape(sec)}[ .]", text, re.M), (
            f"output-protocol.md : section §{sec} absente (citée ailleurs dans .sdd/)"
        )


def test_output_protocol_keeps_machine_contracts():
    text = _text(OUTPUT_PROTOCOL)
    # Format ERROR 3L disque (build_loop + hooks).
    assert re.search(r"^ERROR: .+\nCAUSE: \[\{CLASS\}\] .+\nFIX: .+$", text, re.M)
    assert "[UNKNOWN]" in text
    for label in LABELS:
        assert f"[{label}]" in text, f"label [{label}] absent de la liste fermée"
    for env in ("SDD_CHAT_VERBOSE", "SDD_CHAT_MINIMAL"):
        assert env in text


def test_reference_docs_exist_and_are_pointed():
    assert (SDD_HOME / "docs" / "output-protocol-reference.md").is_file()
    assert (SDD_HOME / "docs" / "framework-reference.md").is_file()
    assert "output-protocol-reference.md" in _text(OUTPUT_PROTOCOL)
    assert "framework-reference.md" in _text(ENTRYPOINT)

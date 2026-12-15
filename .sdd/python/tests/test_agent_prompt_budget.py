"""Budget des 5 prompts d'agents allégés le 2026-12-11 + intégrité des pointeurs.

Allègement 2026-12-11 : arch, dev-frontend, dev-backend, qa et po ont perdu
~21 Ko au total. Le détail n'a pas été supprimé : il a été DÉPLACÉ vers des
références lues à la demande (`.sdd/docs/arch/*.md` pour arch,
`.sdd/docs/agents/{agent}-reference.md` pour les quatre autres). Chaque
endroit allégé porte un pointeur `@.sdd/docs/...` avec sa condition de
lecture.

Ce test verrouille :
- la taille de chaque agent à sa taille post-allègement + 5 % (octets, fins de
  ligne normalisées en LF pour ne pas dépendre du checkout) ;
- l'existence de chaque fichier ciblé par un pointeur `@.sdd/docs/...` des 5
  agents (un pointeur cassé = une consigne normative perdue) ;
- la présence, dans chaque agent, du pointeur vers SA référence, et la
  présence de conditions de lecture (« À lire si ») dans chaque référence.

Dépassement de budget : déplacer le détail vers la référence de l'agent,
pas relever le plafond.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.smoke

SDD_HOME = Path(__file__).resolve().parents[2]  # .sdd/
AGENTS_DIR = SDD_HOME / "agents"

#: Taille post-allègement (octets LF) × 1,05, arrondie à l'entier inférieur.
AGENT_MAX_BYTES: dict[str, int] = {
    "arch": 26_880,          # 25 600 o après allègement (avant : 29 714 o CRLF)
    "dev-frontend": 24_633,  # 23 460 o (avant : 27 760 o)
    "dev-backend": 22_566,   # 21 492 o (avant : 25 938 o)
    "qa": 22_983,            # 21 889 o (avant : 25 810 o)
    "po": 20_426,            # 19 454 o (avant : 24 228 o)
}

#: Référence(s) lue(s) à la demande que chaque agent DOIT pointer.
AGENT_REFERENCES: dict[str, tuple[str, ...]] = {
    "arch": (
        "docs/arch/phase-a-config-propagation.md",
        "docs/arch/phase-b-db-scaffolding.md",
        "docs/arch/phase-c-claude-md-generation.md",
    ),
    "dev-frontend": ("docs/agents/dev-frontend-reference.md",),
    "dev-backend": ("docs/agents/dev-backend-reference.md",),
    "qa": ("docs/agents/qa-reference.md",),
    "po": ("docs/agents/po-reference.md",),
}

_DOC_POINTER_RE = re.compile(r"@\.sdd/(docs/[A-Za-z0-9_./-]+?\.md)")


def _text(p: Path) -> str:
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


@pytest.mark.parametrize("agent", sorted(AGENT_MAX_BYTES))
def test_agent_prompt_byte_budget(agent: str) -> None:
    size = len(_text(AGENTS_DIR / f"{agent}.md").encode("utf-8"))
    limit = AGENT_MAX_BYTES[agent]
    assert size <= limit, (
        f"agents/{agent}.md = {size} o > {limit} o (budget = taille "
        f"post-allègement 2026-12-11 + 5 %). Déplacer le détail vers "
        f"{', '.join(AGENT_REFERENCES[agent])} avec un pointeur conditionnel."
    )


@pytest.mark.parametrize("agent", sorted(AGENT_MAX_BYTES))
def test_agent_doc_pointers_resolve(agent: str) -> None:
    text = _text(AGENTS_DIR / f"{agent}.md")
    pointers = set(_DOC_POINTER_RE.findall(text))
    assert pointers, f"agents/{agent}.md ne pointe vers aucun @.sdd/docs/..."
    missing = sorted(p for p in pointers if not (SDD_HOME / p).is_file())
    assert not missing, (
        f"agents/{agent}.md pointe vers des fichiers absents : {missing}"
    )


@pytest.mark.parametrize("agent", sorted(AGENT_REFERENCES))
def test_agent_points_to_its_reference(agent: str) -> None:
    text = _text(AGENTS_DIR / f"{agent}.md")
    for ref in AGENT_REFERENCES[agent]:
        assert f"@.sdd/{ref}" in text, (
            f"agents/{agent}.md ne pointe plus vers @.sdd/{ref} : le détail "
            f"déplacé y devient injoignable"
        )


@pytest.mark.parametrize(
    "ref",
    sorted({r for refs in AGENT_REFERENCES.values() for r in refs
            if r.startswith("docs/agents/")}),
)
def test_reference_sections_state_when_to_read(ref: str) -> None:
    text = _text(SDD_HOME / ref)
    sections = re.findall(r"^## .+$", text, re.M)
    conditions = re.findall(r"\*\*À lire si\*\*", text)
    assert sections, f"{ref} : aucune section ##"
    assert len(conditions) >= len(sections), (
        f"{ref} : {len(sections)} sections mais {len(conditions)} conditions "
        f"« À lire si » — l'agent doit savoir QUAND lire chaque section"
    )

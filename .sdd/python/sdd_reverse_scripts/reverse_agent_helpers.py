"""reverse_agent_helpers.py — CLI des helpers appelés par les agents reverse.

Pourquoi (2026-12-11) : `reverse-tech-analyst` et `reverse-ui-extractor`
appelaient ces helpers par `python -c "…"`. Le hook `confine_reverse_agents`
refuse désormais tout interpréteur inline pour les agents `reverse-*`
(anti-injection : du code inline est exactement ce qu'un legacy piégé ferait
écrire). Ce script expose les mêmes appels sous une invocation par chemin de
fichier, seule forme acceptée par le hook.

Invocation (depuis la racine du dépôt) ::

    python .sdd/python/sdd_reverse_scripts/reverse_agent_helpers.py lock-acquire --lock workspace/feats/.alloc.lock --owner reverse-tech-analyst-U-3 [--ttl 1800]
    python .sdd/python/sdd_reverse_scripts/reverse_agent_helpers.py lock-release --lock workspace/feats/.alloc.lock --owner reverse-tech-analyst-U-3
    python .sdd/python/sdd_reverse_scripts/reverse_agent_helpers.py ui-palette --project workspace/old/{P}
    python .sdd/python/sdd_reverse_scripts/reverse_agent_helpers.py ui-parse --template workspace/old/{P}/Login.aspx

Exit codes : `lock-acquire` / `lock-release` renvoient tel quel le code de
`sdd_reverse.file_locks_local` (0 acquis/libéré, 1 détenu, 2 stale repris,
3 erreur I/O). `ui-*` : 0 OK (JSON sur stdout), 2 chemin introuvable.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sdd_reverse.console_safe import ensure_console_safe  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reverse_agent_helpers")
    sub = parser.add_subparsers(dest="cmd", required=True)

    acq = sub.add_parser("lock-acquire", help="acquire_lock (allocation 3a, mode legacy)")
    acq.add_argument("--lock", required=True)
    acq.add_argument("--owner", required=True)
    acq.add_argument("--ttl", type=int, default=1800)

    rel = sub.add_parser("lock-release", help="release_lock")
    rel.add_argument("--lock", required=True)
    rel.add_argument("--owner", required=True)

    pal = sub.add_parser("ui-palette", help="palette CSS du projet legacy (JSON)")
    pal.add_argument("--project", required=True)

    prs = sub.add_parser("ui-parse", help="structure normalisée d'un template UI (JSON)")
    prs.add_argument("--template", required=True)

    args = parser.parse_args(argv)
    ensure_console_safe()

    if args.cmd == "lock-acquire":
        from sdd_reverse.file_locks_local import acquire_lock
        return acquire_lock(args.lock, args.owner, ttl=args.ttl)
    if args.cmd == "lock-release":
        from sdd_reverse.file_locks_local import release_lock
        return release_lock(args.lock, args.owner)
    if args.cmd == "ui-palette":
        project = Path(args.project)
        if not project.is_dir():
            print(f"ERROR: project root not found: {project}", file=sys.stderr)
            return 2
        from sdd_reverse.css_palette_extractor import extract_palette
        from sdd_reverse.paths import language_signatures_path
        from sdd_reverse.scan_legacy import load_signatures, scan_project
        sr = scan_project(project, load_signatures(language_signatures_path()))
        print(json.dumps(extract_palette(project, sr), indent=2, ensure_ascii=False))
        return 0
    template = Path(args.template)
    if not template.is_file():
        print(f"ERROR: template not found: {template}", file=sys.stderr)
        return 2
    from sdd_reverse.ui_template_parser import parse_template
    print(json.dumps(parse_template(template), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

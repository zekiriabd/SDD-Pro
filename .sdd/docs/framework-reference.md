# SDD_Pro — référence du point d'entrée (Read on-demand)

> Détails sortis de `.sdd/entrypoint-body.md` (donc de `.claude/CLAUDE.md`,
> `.codex/AGENTS.md`, `.gemini/GEMINI.md`) le 2026-12-11 pour tenir le budget
> de 155 lignes (ADR `governance-major-prompts-trim`), verrouillé par
> `tests/test_always_loaded_prompt_budget.py`. Les numéros de section reprennent
> ceux du point d'entrée.

## 0. Version et notes d'audit datées

- **v7.0.0 GA — désignation datée du 2026-06-07** (audit CTO closure :
  20 Critical + 38 Major fermés, taxonomie 193 classes, 13 combos SLA).
  v6.10.4-LTS conservée pour projets legacy. Cf. `VERSIONING.md` + `CHANGELOG.md`.
- **Aucun tag git n'existe pour cette version** (`git tag --list` vide, vérifié
  audit 2026-08-29). La version est portée par la documentation et le
  CHANGELOG — ne pas s'appuyer sur `git describe` ni sur un checkout `v7.0.0`
  dans un script ou un pipeline CI.
- Budget du point d'entrée : 257 lignes / 23 Ko → 237 lignes / 16 Ko (trim
  2026-11-07, narration des batches stacks déplacée dans
  `validated-combos.md §0.2`) → ≤ 155 lignes (2026-12-11, ce document).

## 1. Nommage — rappels détaillés

`{Name}` des artefacts à 3 segments : la console (`workspace/console`) affiche
le titre in-file `# US-{m}: …`, mais l'arborescence disque doit rester lisible
**sans ouvrir les fichiers** — d'où le slug distinctif obligatoire (audit
nommage 2026-06-16).

FEAT de migration Flyway (2026-06-30) : `flyway migrate` puis re-scaffolding DB
par arch (Phase B STEP 8.5) à chaque `/sdd-full` ou `/sdd-poc` ; idempotent via
`flyway_schema_history`. SSoT : `.sdd/rules/library-and-stack.md §C.6`.

## 3. Commandes — détail

### 3.1 Flags

Flags `/sdd-full` : `--force`, `--rebuild-arch`, `--resume`, `--manual-gates`,
`--no-manual-gates`, `--manual-gates=us,plan`, `--plan`, `--no-plan-on-warn`,
`--no-validate` (le parallélisme se règle via `MaxParallel:` en Project Config —
pas de flag `--max-parallel` sur `/sdd-full`, audit 2026-06-11 M8).
Flags `/dev-run` : `--rebuild-arch`, `--resume`, `--max-parallel N`,
`--unsequenced`, `--legacy-auditor-parallel`.
⚠️ `--no-validate`, `--unsequenced`, `--legacy-auditor-parallel`
**désactivent des protections** (bypass audit-loggués). Détail : `.sdd/commands/*.md`.

### 3.2 Reverse engineering (19 commandes, module optionnel legacy→FEAT)

- `/sdd-reverse-full` (orchestrateur), `/sdd-reverse {U-N}`,
  `/sdd-reverse-{init,inventory,audit,analyze,stories,feat,crosscut,review,ui,status,synth}`.
- 3 phases optionnelles emprunt Reversa (2026-06-12) : `/sdd-reverse-paradigm`
  (gap paradigme + curation), `/sdd-reverse-parity` (specs Gherkin de parité),
  `/sdd-reverse-questions` (boucle validation humaine, `--ingest`).
- 3 db-reverse (**base de données → FEAT**, lecture seule via
  `stack.md ## Active Database`) : `/sdd-db-context` (**Phase 0 obligatoire**
  2026-08-26 — Database Context versionné : faits déterministes puis
  interprétation par `reverse-db-architect`, packs de contexte par objet),
  `/sdd-db-reverse-full` (tous les objets SQL) et `/sdd-db-reverse {objet}`
  (un objet) — procédures + fonctions + vues + triggers (+ packages Oracle),
  1 objet SQL = 1 US, 1 module = 1 FEAT. Dispatch **par vagues de dépendance**
  (tout appelé analysé avant son appelant) vers les 4 analystes spécialisés.

### 3.3 Moteurs SGBD (db-reverse)

4 moteurs (2026-07-24 ; downgrade PostgreSQL audit 2026-08-29) : SQL Server
(live-validé — preuves de runs réels), PostgreSQL + Oracle + MySQL/MariaDB
(scaffold-validés, runtime live pending). PostgreSQL était annoncé
« live-validé » à tort : l'audit du module db-reverse porte une réserve
explicite jamais levée — aucun run n'a été exécuté contre une base PostgreSQL
réelle. SSoT : `reverse-engineering-workflow.md`, `reverse-db-audit-2026-07.md`,
`reverse-proc-engineering.audit.md`, `.sdd/rules/reverse-engineering.md`.

## 4. Agents — détail

Modèle = `model_tier` résolu par `providers/*.yaml` ; `effort:` par agent
(`high` : dev-*, arch, 3 reverse ; `medium` : le reste). `specbook-writer`
vulgarise la FEAT en langage humain (cache `workspace/docs/.sys/sections/`).

Reverse (16, manifest autonome `loader.reverse.yml`) : `reverse-inventory`,
`reverse-tech-auditor`, `reverse-tech-analyst`, `reverse-us-writer`,
`reverse-feat-composer`, `reverse-ui-extractor`, `reverse-completeness-reviewer`,
`reverse-paradigm-advisor`, `reverse-parity-inspector`, `reverse-clarifier`,
`reverse-sql-analyst` (procédures stockées), `reverse-sql-function-analyst`,
`reverse-sql-view-analyst`, `reverse-sql-trigger-analyst` (spécialistes par
famille d'objet SQL, 2026-08-26), `reverse-db-architect` (Phase 0.B :
interprétation de la base — hypothèses uniquement, jamais de faits),
`reverse-sql-feat-composer` (synthèse métier d'un module ; défaut pour les
modules complexes depuis 2026-08-26).

Scripts déterministes (0 token) : `complexity_router.py` (rubric
`docs/rubrics/complexity-router-scoring.md`), `phase_planner.py`.
Détail modèles + retraits v7.0.0 (`a11y`/`perf`/`dashboard`/`*-strict`) :
`architecture.md §2-§3`.

## 5. Règles — inventaire et chargement

`.sdd/rules/` (12 fichiers) : 5 consolidées (`build-and-loop`, `quality`,
`ownership`, `library-and-stack`, `error-classification`) ; 1 protocole chat
`output-protocol.md` (+ statusline `sdd_admin.statusline`, référence détaillée
`output-protocol-reference.md`) ; 1 hoist `dev-shared-preflight.md` (STEP
0-1.bis dev-backend/frontend) ; 2 orchestration auditors
(`auditor-orchestration.md` two-stage gate + `auditor-coordination.md` matrice
ownership findings) ; 1 annexe `error-classification-legacy.md`
(`[A11Y_*]`/`[PERF_*]` ingest CI) ; 1 module reverse `reverse-engineering.md` ;
1 socle SQL `db-reverse-tsql.md` (sémantique partagée des 5 agents du reverse
base de données — pièges `MERGE`/`OUTPUT`/`inserted`/`NULL`, atomicité, erreurs
→ AC négatifs, équivalences T-SQL / PL-pgSQL / PL-SQL / MySQL).

**Chargement paresseux** : 11 des 12 rules portent une frontmatter `paths:` ;
seule `output-protocol.md` est inconditionnelle. `build-and-loop.md` et
`dev-shared-preflight.md` ne sont jamais auto-injectées (Read borné explicite).
Fixe mesuré par sous-agent : 2026-11-07 ≈ 31 Ko (CLAUDE.md 16 Ko +
output-protocol 15 Ko) ; 2026-12-11 ≈ 15 Ko après allègement. S'y ajoutent les
Reads de STEP contexte et les rules path-scoped injectées au contact de
`workspace/src/**` (`ownership` 26 Ko, `library-and-stack` 35 Ko, `quality`
20 Ko). Vérification : `/memory` dans une session fraîche.

## 6. Stacks et combos SLA

**28 🟢 (validated / bench-validated) + 28 🟡 = 56** (recount 2026-09-02). Liste
des 🟡, historique des batches 2026-09-02 (mobiles, backend, fullstack, nouvelle
catégorie `desktop/`) et tiers : `validated-combos.md §0-§2`. Check
`stack-md-headers` de `framework_smoke.py` = WARN (pas FAIL) sur drift de compte.

**13 combos SLA** : C1-C2 `validated`, C3-C13 `bench-validated runtime` (SSoT
`.sdd/templates/combos.json`, hook `preflight_stack_combo`, bypass audit-loggué
`SDD_ALLOW_UNTESTED_COMBO=1`). Un stack 🟡 n'est jamais vendu seul (exception
GOV-C1 : `archi/ddd` dans C2). ⚠️ Badges obtenus sur la génération de modèles
4.x — **non re-benchés en 5.5** (`validated-combos.md §0.1`).

## 9. Démarrage rapide — compléments

- `bootstrap.py [--combo c1|c2|c3|c4|c5|custom] [--dry-run|--auto-init]` —
  détail `python bootstrap.py --help`.
- Phase 0 Discovery (projets > 3 FEATs) : copier
  `.sdd/templates/product-brief.template.md` ou `prfaq.template.md` dans
  `workspace/discovery/`. Anti-derive : une FEAT qui ne sert pas une promesse
  de la Discovery est probablement du scope creep.
- `workspace/stack/stack.md` n'est PAS versionné (décision Tech Lead
  2026-11-14 — `.gitignore` exclut `workspace/`, verrouillé par
  `test_generated_project_gitignore_template.py`). Préférer malgré tout des
  placeholders `${VAR}` pour les secrets : un fichier local se copie, se
  partage et se sauvegarde.

## 10. Pour aller plus loin — index complet

- **Architecture & workflow** : `{architecture,workflow,conventions,quickstart,gates-map}.md`
- **Onboarding** : `{glossary,hooks-and-protections,config-precedence,po-guide,ux-designer-guide}.md`
- **Élicitation** : `brainstorming-techniques.md` (15 techniques, emprunt BMad)
- **Gouvernance** : `{VERSIONING,CHANGELOG,MIGRATION,WORKING-AGREEMENT}.md`
- **Commercial / DSI** : `{WHY-SDD-PRO,COMPLIANCE,SLA,KNOWN-LIMITATIONS}.md`
- **ROI & roadmap** : `{poc-roi-methodology,roadmap-v7-v8,cache-strategy,validated-combos,orphan-cleanup-policy}.md`
- **Skills auto-triggered** : `.sdd/skills/`, émis vers `.claude/skills/` par
  `harness_build.py --skills-only` — 13 skills (`using-sddpro`,
  `starting-a-new-feat`, `starting-a-reverse-eng`, `debugging-failed-pipeline`,
  `test-driven-development`, `frontend-design`, `webapp-testing`, `a11y-local`,
  `sarif-parsing`, `semgrep`, `codeql`, `insecure-defaults`, `c4-model`) —
  inventaire : `.sdd/skills-manifest.yaml`.
- **Invariants** : `.sdd/INVARIANTS.yml` — 20 contrats load-bearing (two-stage
  gate, file ownership, cost cap, schema strict, TDD test-first, harness-parity…)
  avec l'enforcer de chacun ; `tests/test_invariants_manifest.py` vérifie que
  chaque enforcer existe. Retirer un enforcer sans mettre à jour le manifest =
  FAIL au smoke.
- **Python** : `.sdd/python/README.md`

### 10.1 Multi-harness / multi-provider

Réel, testé, **volontairement gaté** (documenté depuis l'audit 2026-08-29) :
`.sdd/harness_build.py` transpile le foyer neutre `.sdd/` vers 4 adaptateurs —
`claude-code` (façade `.claude/`, la seule utilisée au quotidien), `codex`
(`.codex/prompts/`), `gemini-cli` (`.gemini/commands/`), `antigravity`.
Providers : `.sdd/providers/*.yaml` (`anthropic`, `openai`, `google`,
`moonshot` : `tier_map`, `pricing`, rétention télémétrie). Tout combo
harnais/provider non-Claude/Anthropic est marqué **`COMBO UNTESTED`** et bloqué
par le hook `preflight_stack_combo` (bypass audit-loggué
`SDD_ALLOW_UNTESTED_COMBO=1`) — présence ≠ support. Parité façade ↔ foyer :
`tests/test_harness_facade_parity.py` (invariant `harness-parity`,
`severity: critical`). Guides : `harness-codex.md`, `harness-gemini.md`.

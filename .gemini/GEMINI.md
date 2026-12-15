# GENERATED FROM .sdd/ — DO NOT EDIT

<!-- Harness: gemini-cli — protection_level: B (.sdd/capability-matrix.yml). at_include: emulated — pas de lazy-load @file en memoire : les refs @-includes du corps sont reecrites vers .sdd/... ; les charger explicitement (Read) avant usage. -->

# SDD_Pro v7.0.0 GA — FEAT-Driven Development pour Claude Code

> Framework SDD strict : FEAT → User Stories → Code (back/front parallèle).
> Lecture sélective, anti-derive, isolation par US et famille.
> Version : `.sdd/docs/VERSIONING.md` (aucun tag git — ne pas utiliser `git describe`).

> **Slim entry point** : budget ≤ 155 lignes (ADR `governance-major-prompts-trim`,
> verrouillé par `test_always_loaded_prompt_budget.py`). Détails (flags, reverse,
> SGBD, stacks, combos, multi-harness, notes d'audit) : `.sdd/docs/framework-reference.md`.

---

## 1. Convention de nommage (CRITIQUE)

Basename `{n}-{m}-{Name}` identique à travers tous les artefacts :

| Artefact | Chemin |
|---|---|
| FEAT | `workspace/feats/{n}-{FeatName}.md` |
| Mockup HTML | `workspace/ui/{n}-{m}-{Name}.html` (optionnel) |
| User Story | `workspace/us/{n}-{m}-{Name}.md` |
| Code généré | `workspace/src/{AppName\|BackendName\|LibName}/...` |
| Plan technique | `workspace/plans/{n}-{m}-{Name}.{back\|front}.md` |

`{Name}` : Capitale initiale, pas d'accents, tirets pour espaces (`Auth`,
`Reset-Password`). Alias `FrontendName` accepté pour `AppName`.

> **`{FeatName}` ≠ `{Name}` (CRITIQUE)** : la FEAT `{n}-{FeatName}.md` porte le
> nom de la **famille** (ex. `1-Avoir`). Le `{Name}` des artefacts à 3 segments
> (US, mockup, plan) est un **slug de capability DISTINCTIF par US** — verbe
> d'action + objet métier dérivé du titre de l'US, jamais le nom de la FEAT
> répété. Deux US d'une même FEAT ne partagent **JAMAIS** le même `{Name}`.
> - ✅ `1-1-Consulter-Fiche-Avoir.md`, `1-2-Piloter-Acces-Actions.md`
> - ❌ `1-1-Avoir.md`, `1-2-Avoir.md` (nom de FEAT répété — anti-pattern)
>
> La ligne `ID: {n}-{m}-{Name}` dans l'US **doit** matcher le basename ;
> `Parent FEAT: {n}-{FeatName}` pointe vers la FEAT (nom de famille).

> **FEAT de migration Flyway** : un nom de FEAT matchant `(?i)flyway` déclenche
> à chaque `/sdd-full` ou `/sdd-poc` `flyway migrate` PUIS le re-scaffolding DB
> par arch. **Seule** dérogation à `[DB_STRUCTURE_CHANGE_FORBIDDEN]`. SSoT :
> `.sdd/rules/library-and-stack.md §C.6`.

## 2. IDs stables dans la FEAT (CRITIQUE)

`## Functional Needs`, `## Functional Deliverables`, `## Business Rules`,
`## Acceptance Criteria` portent des IDs stables `SFD-N`, `FD-N`, `BR-N`,
`AC-N`. Jamais réordonner après génération US. Ajout = `+1`. Retrait =
supprimer ligne ET régénérer les US. `Covers` réfèrent par valeur.

## 3. Commandes (41 : 13 user-facing + 9 internes [debug] + 19 reverse)

**User-facing** (orchestrantes, gèrent pré-conditions et idempotence) :

| Commande | Phase | Rôle |
|---|---|---|
| `/sdd-bootstrap` | 0 | Init projet greenfield (génère stack.md + workspace/) |
| `/feat-generate [Nom]` | 1 | Cadrage FEAT + bootstrap constitution |
| `/feat-validate {n} [--json]` | 2.6 | Readiness Gate déterministe 0-token (IDs, stacks, mockups, AC coverage — GO/NO-GO bloquant) |
| `/sdd-full {n}` | 2→5 | Pipeline complet A→Z (strict, prod-ready) |
| `/sdd-poc {n}` | 1→4 | Pipeline minimaliste POC (skip US/QA/review/API-gate) |
| `/dev-run {n}` | 4 | Orchestrateur dev (arch+DB → back → API gate → front) |
| `/qa-generate {n}` | 5 | Tests + coverage + quality scan |
| `/sdd-review {n}` | audit | Audit consolidé (style Sonar, bloquant RED) — two-stage |
| `/sdd-status [{n}]` | diagnostic | État pipeline brut (read-only) |
| `/sdd-help [{n}\|"question"]` | guidance | Aide contextuelle "what's next" (read-only) |
| `/sdd-discover-stack` | onboarding | Scan repo brownfield → `stack.md.candidate` |
| `/sdd-serve` | runtime | Backend + front + console parallèle |
| `/sdd-kill-server` | runtime | Arrête backend + front + console |

**Internes** (9, debug — préférer un orchestrateur) : `/us-generate`,
`/arch-init`, `/dev-plan`, `/dev-backend`, `/dev-frontend`, `/doc-refresh`,
`/feat-deepen`, `/sdd-profile`, `/spec-book`. Flags (dont les bypass
`--no-validate`, `--unsequenced`, `--legacy-auditor-parallel`, audit-loggués) :
`.sdd/docs/framework-reference.md §3.1` et `.sdd/commands/*.md`.

**Reverse engineering** (19, module optionnel legacy→FEAT et base de données
→FEAT) : `/sdd-reverse-full`, `/sdd-reverse*`, `/sdd-db-context`,
`/sdd-db-reverse-full`, `/sdd-db-reverse {objet}`. Détail et moteurs SGBD :
`.sdd/docs/framework-reference.md §3.2-§3.3`.

## 4. Agents (29 : 13 LLM forward + 16 reverse, + 1 rubric déterministe)

- **Cœur** : `po`, `arch` (tier `balanced`) ; `dev-backend`, `dev-frontend` (tier `deep`).
- **Support** : `elicitor`, `constitutioner`, `qa`, `specbook-writer`.
- **Auditors** : `code-reviewer`, `security-reviewer`, `spec-compliance-reviewer`, `arch-reviewer`, `adversarial-reviewer` (opt-out).
- **Reverse** (16, `loader.reverse.yml`) : `reverse-*` — liste : `.sdd/docs/framework-reference.md §4`.
- **Scripts 0 token** : `complexity_router.py`, `phase_planner.py`.

Modèles, `effort:` et retraits v7.0.0 : `.sdd/docs/architecture.md §2-§3`.

## 5. Règles & Templates

`.sdd/rules/` (12 fichiers) : 5 consolidées (`build-and-loop`, `quality`,
`ownership`, `library-and-stack`, `error-classification`), 1 protocole chat
`output-protocol.md`, 1 hoist `dev-shared-preflight.md`, 2 orchestration
auditors, 1 annexe, 1 module reverse, 1 socle SQL. Inventaire :
`.sdd/docs/framework-reference.md §5`.

**Chargement paresseux** : 11 des 12 rules ont une frontmatter `paths:` ; seule
`output-protocol.md` est inconditionnelle (elle porte le noyau
error-classification §7.3/§7.5 ; taxonomie complète via `.sdd/digests/`).
Principes : `.sdd/docs/principles/{source-first,us-granularity}.md`.
Templates : `.sdd/docs/conventions.md §14-§15`.

## 6. Stacks

56 stacks actifs (28 🟢 + 28 🟡 ; SSoT = entête `Validation:` de chaque `.md`)
et 13 combos SLA (SSoT `.sdd/templates/combos.json`, bypass audit-loggué
`SDD_ALLOW_UNTESTED_COMBO=1`). Un stack 🟡 n'est jamais vendu seul. Détail :
`.sdd/docs/framework-reference.md §6` et `.sdd/docs/validated-combos.md`.

## 7. Conventions strictes

Anti-derive, ERROR 3L disque, idempotence, lecture sélective, parallélisme borné
(`MaxParallel: 3`), plan inline, capabilities core vs on-demand, chat executive 1L
(`.sdd/rules/output-protocol.md`) — **en pipeline, tableau d'avancement
obligatoire à chaque étape, seul (§2.4)**, gates manuels opt-in. Détail :
`.sdd/docs/conventions.md §1-§13`.

## 8. Loader manifest

`.sdd/loader.yml` = miroir reads/writes par agent (SSoT, ADR `governance-major-config-ssot`).

## 9. Démarrage rapide

0. Greenfield : `python bootstrap.py` (ou `/sdd-bootstrap`). Brownfield :
   `/sdd-discover-stack`. Projets > 3 FEATs : Phase 0 Discovery facultative
   (`.sdd/templates/product-brief.template.md` → `workspace/discovery/`).
1. Éditer `workspace/stack/stack.md` (SSoT unique, non versionné — ports,
   `DB_PASSWORD`, `AUTH_JWT_SECRET`, `AZ_TENANTID` ; arch propage en
   `appsettings.json` / `application.yml`). Préférer des placeholders `${VAR}`
   pour les secrets.
2. `/feat-generate Auth` (3-6 questions). Optionnel : mockups HTML dans `workspace/ui/`.
3. `/sdd-full 1` → `/sdd-status [{n}]` (état brut) ou `/sdd-help [{n}]`
   ("what's next"). Cookbook 10 min : `.sdd/docs/cookbook.md`.

## 10. Pour aller plus loin

- `.sdd/docs/quickstart.md` — variantes complètes du démarrage
- `.sdd/docs/{architecture,workflow,gates-map}.md` — architecture et pipeline
- `.sdd/docs/framework-reference.md` — détails sortis de ce fichier + index complet des docs
- `.sdd/INVARIANTS.yml` — contrats load-bearing et leurs enforcers
- `.sdd/python/README.md` — outillage Python

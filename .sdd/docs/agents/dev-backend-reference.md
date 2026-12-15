# dev-backend — référence lue à la demande

> Détail extrait de `agents/dev-backend.md` (allègement du prompt, 2026-12-11).
> L'agent garde les STEPs, les STOP, les formats de sortie et les classes
> d'erreur ; ce fichier porte les justifications et les exemples par stack.
> Chaque section indique **quand** l'agent la lit.

## §1 Pourquoi ces lectures en STEP 3 (justifications)

**À lire si** tu hésites à lire un fichier non listé, ou à lire un stack en
entier.

- **Ordre `stable → semi → volatile`** : maximise le préfixe de cache
  Anthropic (TTL 5 min, cf. `docs/cache-strategy.md`). La numérotation logique
  des items est conservée pour les cross-refs externes ; l'ordre physique suit
  le `cache_layer` de `loader.yml`.
- **`build-and-loop.md` Partie B §1.bis → §7.8 seulement** : la Partie A (API
  Gate) appartient à qa et le §1 (context budget) est déjà exécuté en STEP 0.5 ;
  ~12 Ko économisés sur 29 Ko.
- **Stacks en fallback seulement** : un stack backend pèse 30-60 Ko ; en
  lecture normale le `CLAUDE.md` projet suffit pour ~90 % des décisions (un
  `CLAUDE.md` par projet depuis SDD_Pro v2.5, plus de `PROJECT.md` unique).
- **`stack.md` non relu** : `## Project Config` (`BackendName`, …) et les
  sélecteurs `## Active Tech Specs / Auth Specs` sont en mémoire depuis le gate
  STEP 0.
- **Schema slice (Levier 4)** : `workspace/db/schema-slice-{n}-{m}.json`
  (tables référencées par l'US + FK transitive, généré par
  `python -m sdd_scripts.generate_schema_slice` avant spawn) préserve les
  contrats FK ; DTOs/Mappers restent corrects.
- **Mockup HTML passif** : `<form>` → endpoint POST, `<table>` →
  listing/pagination, exports/imports ; jamais de markup côté backend.
- **Rules inlinées (v5.0)** : `library-and-stack.md` (Partie A) n'est plus lue
  en STEP 3 ; sa substance est dans **Inline Rules** de l'agent.

## §2 Configuration consommée par le code généré — API par stack (STEP 3.1)

**À lire si** tu génères du code qui lit la DB ou la config auth.

| Stack | Lecture native de la config |
|---|---|
| .NET | `IConfiguration.GetConnectionString("Default")`, section `AzureAd` (cf. `dotnet-minimalapi.md §5.1`) |
| Spring | `@Value("${spring.datasource.*}")`, `@Value("${azure.ad.*}")` (cf. `kotlin-spring-boot.md §4.2`, `auth/azure-ad.md §5.1 Piege 7`) |
| Node | `config.get("db")`, `config.get("azure.ad")` (npm `config`, cf. `node-express.md §8.2`) |
| Python | `from app.config import db_settings, azure_settings` (pydantic-settings, cf. `python-fastapi.md §3.1`) |

Les valeurs sont peuplées par `arch` Phase A — STEP 4.5 depuis `## Active
Database` et `## Active Auth Specs` de `workspace/stack/stack.md`.

## §3 Circuit-breaker coût — justification (STEP 8)

**À lire si** le downgrade Opus → Sonnet se déclenche et doit être expliqué.

Avant la dernière itération (`iter == BuildLoopMaxIter`), si le cumul USD du
build_loop sur l'US dépasse `BuildLoopMaxCostUsd * 0.5` (défaut $7.50), la
dernière tentative tourne sur Sonnet 5.5 (≈5× moins cher qu'Opus 5.5).
Post-mortem (audit M4, 2026-06-06) : les erreurs `[BUILD_CORRECTIBLE]` qui
survivent à 2 retries Opus sont rarement résolues par un 3e retry Opus
identique ; un changement de modèle apporte une perspective nouvelle pour un
coût moindre.

Valeurs de `BuildLoopMaxIter` : `1` = build one-shot strict ; `10` = maximum
permissif (stacks complexes avec cascades DI) ; défaut `3` (rétrocompatible v4).

## §4 Helper métadonnées plan v2 — pourquoi le trap (STEP 5.2)

**À lire si** `compute_plan_metadata.py` échoue.

Sans métadonnées fraîches, `validate_plan.py` en aval marquerait
`strict-ready=true` par défaut → plan corrompu silencieux (audit M6,
2026-06-07). D'où le fail-fast : jamais de plan v2 si `$META_YAML` est vide ou
si l'exit code ≠ 0. Le bloc YAML contient `plan-schema-version: 2`,
`generated-at`, `us-hash: sha256:...`, `claude-md-hash: sha256:...`,
`capabilities-triggered`, `strict-ready: true`.

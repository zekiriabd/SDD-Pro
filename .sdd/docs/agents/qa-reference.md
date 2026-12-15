# qa — référence lue à la demande

> Détail extrait de `agents/qa.md` (allègement du prompt, 2026-12-11).
> L'agent garde les STEPs, les STOP, le bloc final, les statuts et les classes
> d'erreur ; ce fichier porte les cas particuliers, les justifications et la
> correspondance avec les statuts legacy. Chaque section indique **quand**
> l'agent la lit.

## §1 Statuts canoniques ↔ legacy (STEP 10)

**À lire si** un caller, un JSON ou un rapport utilise encore
`GREEN`/`YELLOW`/`RED`.

| Canonique (v7.0.0+, `build-and-loop.md §A.1.3`) | Legacy | Condition |
|---|---|---|
| `PASS` | `GREEN` | tous tests passent + coverage OK + 0 quality error |
| `WARN` | `YELLOW` | tests pass, mais coverage < seuil OU quality errors |
| `FAIL` | `RED` | ≥ 1 test échoué OU compilation des tests échoue |
| `SKIPPED` | — | aucun test à exécuter (FEAT sans code testable OU `QAMode: off`) |
| `INFRA_BLOCKED` | — | runner absent OU init des fixtures en échec |

- `FAIL` couvre aussi l'échec de compilation de tests **préexistants**
  (`compileTestKotlin` / `tsc --noEmit`) : alignement
  `error-classification.md §1.7`, `[QA_TEST_FAILED]` = FAIL bloquant.
- `INFRA_BLOCKED` (`[QA_FRAMEWORK_MISSING]` / `[QA_INIT_FAILED]`) est distinct
  d'un FAIL fonctionnel.
- Le JSON transitoire `api-tests` (`workspace/.sys/.validation/{n}-api-tests.json`,
  ingéré puis supprimé par `ingest_agent_report.py`) émet **les deux** dans
  `summary` : `status` canonique ET `verdict` legacy (backward-compat).

## §2 Régression cross-FEAT par refactoring (STEP 10)

**À lire si** `compileTestKotlin` / `tsc` / `pytest --collect-only` échoue
sur des fichiers de tests **préexistants** à cause d'un refactoring upstream
(signature de constructeur changée, interface étendue).

Émettre :
```
ERROR: qa feat-{n} — régression test compile
CAUSE: [QA_TEST_FAILED] {N} tests préexistants ne compilent plus (signatures changées par refactoring FEAT antérieur)
FIX: re-aligner les test fixtures sur les signatures actuelles OU /qa-generate {n-1} pour régénérer les tests cassés
```

Verdict = **RED** (`FAIL`). Le Tech Lead arbitre : (a) corrige à la main les
signatures des tests cassés ; (b) supprime + régénère via `/qa-generate` sur
la FEAT antérieure ; (c) marque les tests obsolètes `@Disabled` avec
justification. Auto-fix par l'agent hors scope (roadmap v7.2+).

## §3 Où vit le gating RED (STEP 10)

**À lire si** tu te demandes pourquoi l'agent ne STOP pas sur RED.

- L'agent qa termine sans STOP sur GREEN / YELLOW / RED fonctionnels et rend
  la main au caller avec le verdict dans `console.db` (`qa_coverage`,
  `qa_quality`, `qa_api_tests`) et dans le bloc final chat.
- `/qa-generate {n}` standalone (`commands/qa-generate.md` STEP 7) lit
  `console.db` après l'agent et **exit 1** si RED — fail-fast pour un caller
  scriptable.
- `/sdd-full {n}` (`commands/sdd-full.md`, post-STEP 4.5) lit le même verdict
  et STOP + ERROR `[QA_FAIL_BLOCKING_SDD_FULL]` si RED ; bypass
  `QaFailOnSddFull: false` (audit-loggué).
- Composabilité : l'agent reste un audit pur ; les commands décident des
  gates. Aucun caller ne doit supposer que l'agent STOP sur RED — toujours lire
  `console.db` via `query_console_db.py` ou les exit codes des commands.

## §4 Acceptance Gate : pourquoi un script et pas un hook (STEP 9.bis)

**À lire si** tu dois expliquer la durée du STEP 9.bis.

Le check peut durer plusieurs minutes (`npm test`, `dotnet build`) ; les hooks
Claude Code doivent rester `< 5s`. Le script tourne dans la fenêtre de temps
de l'agent, le hook `SubagentStop` matcher=qa ne fait que lire le verdict JSON
(< 100 ms). Exit `3` couvre aussi le verdict `unresolved` : `stack.md` absent
→ mode `AcceptanceGate` indéterminable (audit C1 2026-08-29 : un fichier de
config absent n'est PAS un `AcceptanceGate: off` implicite). Cf. docstring de
`sdd_scripts/validate_acceptance.py`.

## §5 Stacks QA « special-purpose » (STEP 2.4)

**À lire si** un stack QA actif n'est pas un framework de test classique.

| Stack | Sections à lire | Particularité |
|---|---|---|
| `code-quality` | §2 Activation, §3 Catégories analysées, §5 Output | script déterministe `quality_scan.py`, pas de §3 Init |
| `mutation-testing` (opt-in) | §1 Activation, §2 Tooling | Read on-demand en STEP 8.5 |
| `playwright` (opt-in E2E) | §1 Activation, §2 Tooling, §3 Layout généré | Read on-demand en STEP 8.bis |

Stacks « test framework » classiques (`dotnet-xunit`, `kotlin-junit`,
`node-vitest`, `python-pytest`, `angular-jasmine`, `blazor-bunit`) : §3 Init
Commands, §5 Test patterns, §6 Run commands, §7 Coverage output format.

## §6 Empreinte tokens cible

**À lire si** tu dois estimer le coût d'une invocation qa.

Tests BE/FE : ~5-8 Ko par US ; coverage parsing et quality scan : 0 token
(Python) ; rapport : ~2-3 Ko par FEAT.

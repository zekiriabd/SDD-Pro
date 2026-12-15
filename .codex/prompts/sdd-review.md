<!-- GENERATED FROM .sdd/ (commande /sdd-review) — DO NOT EDIT -->
<!-- /sdd-review — Audit qualité consolidé par FEAT (style Sonar) -->
<!-- ============================================================ -->
<!-- IMPORTANT — SPAWN SEMANTICS UNDER CODEX (audit R10 2026-07-26) -->
<!-- Toute mention `Task tool (subagent_type=X)`, `Agent(X)`, ou    -->
<!-- « spawn agent X » dans le corps ci-dessous est une INSTRUCTION -->
<!-- Claude-Code-native. Sous Codex/Gemini, ces spawns ne sont PAS  -->
<!-- des tools disponibles ; l'émulation passe par la CLI wrapper : -->
<!--                                                                -->
<!--   python .sdd/python/sdd_scripts/spawn_agent_cli.py \         -->
<!--       --agent <name>                                           -->
<!--       --task-file <path>   (ou --task "...")                 -->
<!--       [--harness codex|gemini-cli|claude-code]                 -->
<!--       [--provider openai|google|anthropic|moonshot]            -->
<!--       [--tier deep|balanced|fast]                              -->
<!--       [--schema-file <path.json>]                              -->
<!--                                                                -->
<!-- Le wrapper renvoie du JSON canonique sur stdout : { ok,        -->
<!-- parsed, raw, error_class, schema_errors, attempts, ... }.      -->
<!-- Voir .sdd/python/sdd_lib/spawn_agent.py (isolation cwd,        -->
<!-- parallélisme borné à MaxParallel, retry-on-schema-fail).       -->
<!-- Sub-agents intra-session Claude = 0 tokens ; ici = tokens du   -->
<!-- LLM cible directement + coût réseau.                           -->
<!-- ============================================================ -->
<!-- Arguments SDD passés via $ARGUMENTS (ex. numéro de FEAT). -->

Arguments: $ARGUMENTS

# /sdd-review — Audit qualité consolidé par FEAT (style Sonar)

<!-- @llm-only-flags-file : la plupart des flags CLI de cette commande slash sont interprétés par Claude. Exception : `--no-spec-gate` ET `--feat-number/--skip-scans/--ensure-scans/--fail-on/--json/--no-adversarial` (selon contexte) sont parsés par sdd_review.py argparse. Le test smoke vérifie l'union (Python OR @llm-only). -->


**Phase A — rapport seul, 0 auto-fix.** Re-run du scan déterministe
[`quality_scan.py`](.sdd/python/sdd_scripts/quality_scan.py), agrégation
des findings de tous les auditeurs déjà persistés dans
[`console.db`](workspace/db/console.db) (qa_quality, qa_code_review,
qa_security, qa_a11y, qa_performance, qa_spec_compliance), **triage
déterministe par owner** (backend / frontend / shared / unknown) basé sur
le path, calcul du verdict 🟢/🟡/🔴 contre `ReviewFailOn`, persistance dans
`validation_reports(report_type='review')`. Rendu Markdown **à la demande**
(aucun fichier, 2026-07-06) : `query_console_db.py review --feat {n} --format md`.

**Phase B (à venir v7.2)** : auto-fix loop (dispatcher `dispatch_fixes.py`
écrit, non encore wired à une commande user-facing).

**Phase C (✅ déjà câblée v7.0.0)** : agent `arch-reviewer` (Pattern + Layers
+ ADRs) auto-invoqué par `/sdd-full` (phase `auditor_batch`, après `qa`) et `/sdd-review`
STEP 3.0. Cf. `agents/arch-reviewer.md`.

---

## Usage

```bash
/sdd-review {n}                       # audit FEAT {n}, verdict + report
/sdd-review {n} --skip-scans          # lecture DB seule (sans re-scan)
/sdd-review {n} --ensure-scans        # v7.0.0 : exit 3 si une source QA obligatoire manque
/sdd-review {n} --fail-on critical    # override seuil (info|minor|moderate|serious|critical)
/sdd-review {n} --json                # sortie JSON pour CI/tooling
/sdd-review {n} --no-adversarial      # v7.1 : skip adversarial-reviewer (actif par défaut)
/sdd-review {n} --no-spec-gate        # v7.0.0+ : skip Stage A spec-compliance gate (legacy comportement parallèle)
```

`--ensure-scans` (v7.0.0, codex audit follow-up) : exige que toutes les
sources auditeur obligatoires soient présentes dans `console.db` avant
de produire le verdict consolidé. Évite le faux 🟢 GREEN quand un agent
auditor a simplement été oublié pour cette FEAT.

| Source | Requise par défaut | Conditionnelle |
|---|:---:|---|
| `quality` (quality_scan.py) | ✅ | — |
| `code-review` (code-reviewer agent) | ✅ | — |
| `security` (security-reviewer agent, mode scan) | ✅ | — |
| `spec` (spec-compliance-reviewer agent) | ✅ | — |
| `arch` (arch-reviewer agent) | optionnel | requise SI `ArchReviewMode: full` |
| `a11y` (deprecated v7.0.0) | optionnel | jamais requise — agent supprimé |
| `perf` (deprecated v7.0.0) | optionnel | jamais requise — agent supprimé |

Exit code `3` avec `[REVIEW_SOURCES_MISSING]` + liste exacte des
invocations à lancer pour combler les manques.

Argument **obligatoire** : `{n}` (entier ≥ 1, numéro de FEAT).

---

## STEP 1 — Valider l'argument

Si argument absent →
```
ERROR: /sdd-review — argument manquant
CAUSE: [INVALID_ARG] aucun numéro de FEAT fourni
FIX: relancer /sdd-review {n} (ex. /sdd-review 1)
```

Si non numérique →
```
ERROR: /sdd-review — argument invalide
CAUSE: [INVALID_ARG] "{argument}" n'est pas un entier
FIX: relancer /sdd-review {n}
```

Si FEAT inconnue (aucun fichier `workspace/feats/{n}-*.md`) →
```
ERROR: /sdd-review {n} — FEAT inconnue
CAUSE: [FEAT_NOT_FOUND] aucun fichier workspace/feats/{n}-*.md
FIX: relancer /feat-generate ou utiliser un numéro existant
```

---

## STEP 2 — Lire la configuration (layered)

Read `## Project Config` de [`workspace/stack/stack.md`](workspace/stack/stack.md)
via `read_layered_config()`. Clés relevantes (toutes optionnelles) :

```yaml
ReviewFailOn:      serious   # défaut: serious (info|minor|moderate|serious|critical)
ReviewMode:        full      # défaut: full (full|scans-only|read-only)
ArchReviewMode:    manual    # défaut: manual (full|manual|off)
ArchReviewFailOn:  serious   # défaut: serious
```

Si `ReviewMode: read-only` → forcer `--skip-scans` (pas de re-run quality_scan).

Si `ArchReviewMode: full` → spawn agent `arch-reviewer` au STEP 3.0 ci-dessous
(batch fallback standalone — fix référence audit 2026-08-30, ex-« STEP 3.5 »
qui désigne la persistance interne de `sdd_review.py`).

Sauf `AdversarialReviewMode: off` OU flag CLI `--no-adversarial` → spawn agent
`adversarial-reviewer` au STEP 4.5 (post-agrégation, opt-out, jamais bloquant).

---

## STEP 2.5 — Triage déterministe pré-reviewers (0 token, audit 2026-06-11)

Avant de spawner le moindre reviewer LLM, exécuter le triage déterministe
(câblage prévu par T2.8 — resté « suggested » jusqu'à l'audit 2026-06-11) :

```bash
python .sdd/python/sdd_scripts/triage_quality.py   --feat-number {n} --fail-on {ReviewFailOn} --threshold 5
```

| Exit | Sens | Action |
|---|---|---|
| `0` | triage GREEN/YELLOW — les reviewers LLM peuvent apporter un signal | continuer STEP 3.0.bis normalement |
| `2` | triage RED — `quality_scan.py` a déjà ≥ 5 findings ≥ seuil : le verdict consolidé sera RED quoi qu'il arrive | **skip les reviewers LLM** (STEP 3.0.bis + Stage B), aller directement STEP 3 (agrégation sur findings déterministes). Émettre `🔴 [CODE-REVIEW/SKIP] Triage RED — reviewers LLM économisés (~150k tokens), corriger les findings quality_scan d'abord.` |
| `3` | `[INFRA_BLOCKED]` DB inaccessible / quality_scan KO | WARN 1L + continuer (le triage est une optimisation, jamais un gate bloquant) |

Anti-derive : le triage n'écrase aucun rapport — il évite seulement de payer
~150k tokens de reviewers quand le verdict est déjà mécaniquement RED.

---

## STEP 3.0.bis — `spec-compliance-reviewer` (gate two-stage)

**Pattern v7.0.0+ (two-stage, emprunt superpowers)** : avant d'agréger les
findings code/security/arch, vérifier que la spec est respectée. Si le code
n'implémente pas les ACs, agréger des findings code/security/arch est
prématuré (le code sera réécrit, les findings deviennent obsolètes).

**Producteur unique dans le flux `/sdd-full` (MA-1)** : si `SDD_RUN_ID` est
présent (on est dans un run orchestré) ET que le rapport
`workspace/.sys/.validation/{n}-spec-compliance.json` du run courant
existe, alors `/sdd-review` est un **lecteur pur** : il lit le verdict et
**skip le re-spawn** de `spec-compliance-reviewer`. Le producteur unique est
la phase `auditor_batch` de `/sdd-full` (Stage A) — re-spawner ici produirait un 2ᵉ/3ᵉ verdict
redondant pour la même FEAT dans le même run. Aller directement à la lecture
du verdict ci-dessous.

Sinon (fallback standalone : `/sdd-review {n}` lancé seul, sans `SDD_RUN_ID`),
vérification rapide avant spawn (lecture déterministe DB) :

```bash
python .sdd/python/sdd_scripts/query_console_db.py spec-compliance-present \
  --feat {n} [--max-age-hours 24]
# exit 0 = entrée FRAÎCHE présente (< 24h, défaut) → SKIP fallback
# exit 1 = aucune entrée fraîche → spawn fallback ci-dessous
```

Si exit 1 (aucune entrée spec-compliance fraîche dans `qa_spec_compliance`)
ET pas de rapport du run courant, spawner l'agent en fallback :

```
Agent: spec-compliance-reviewer
  prompt: "Audit FEAT {n} — verification AC-by-AC (cf. agents/spec-compliance-reviewer.md). Mode gate two-stage. FailOn={SpecComplianceFailOn}"
```

Lecture du verdict produit (`{n}-spec-compliance.json` → `summary.verdict`) :

| Verdict spec | Action |
|---|---|
| 🟢 GREEN | → STEP 3.0 (arch-reviewer) + STEP 3 (aggregator) |
| 🟡 WARN | → STEP 3.0 + STEP 3 + propager warning verdict consolidé |
| 🔴 RED | STOP early — bloc 3.0.bis.STOP (économie : pas d'agrégation inutile) |

### STEP 3.0.bis.STOP — Format STOP sur spec RED

```
🔴 /sdd-review {n} — spec-compliance gate RED ({NV} ACs non vérifiées)

Verdict spec-compliance : 🔴 RED ({V}/{T} ACs verified)
Rapport : workspace/.sys/.validation/{n}-spec-compliance.md

⊘ arch-reviewer + agrégation code/security/quality : skipped (gate failed)
   Rationale : agréger des findings sur du code qui ne respecte pas la spec
   produit un rapport trompeur. Corriger d'abord la spec.

Débloquer :
  1. Lire {n}-spec-compliance.md §Findings (ACs not_verified + suggestions)
  2. Corriger (/dev-{backend|frontend} {n}-{m} ou édit manuel)
  3. Relancer /sdd-review {n} (idempotent : re-run gate puis agrégation)

Bypass : `--no-spec-gate` (rapport agrégat même si spec RED — déconseillé)
ou baisser SpecComplianceFailOn en Project Config.
```

**Skip légitime** :
- `SpecComplianceMode: off` Project Config → skip gate, continuer
- Flag CLI `--no-spec-gate` → skip gate (audit-loggué)
- `phases.spec_compliance.enabled == false` (FEAT sans AC testable strict)

---

## STEP 3.0 — Reviewers LLM en parallèle (fallback standalone)

**Fallback standalone uniquement** (`/sdd-review {n}` invoqué directement, hors
`/sdd-full`). Après que le gate spec-compliance est 🟢/🟡 (STEP 3.0.bis),
vérifier quels reviewers sont absents ou stale dans `console.db` (TTL 24h)
et les spawner **simultanément** en un seul message multi-`Agent`.

> **Principe** : la phase `auditor_batch` de `/sdd-full` fait déjà ce batch en parallèle lors du
> pipeline complet (cf. `.sdd/rules/auditor-orchestration.md §4`). Le fallback
> standalone ici reproduit exactement le même comportement pour les appels
> `/sdd-review` isolés (sans run préalable). Si toutes les sources sont fraîches
> en DB, ce step est un no-op pur (0 token — vérifications déterministes seules).

### Vérifications fraîcheur (0 token, avant tout spawn)

```bash
python .sdd/python/sdd_scripts/query_console_db.py code-review-present  --feat {n} [--max-age-hours 24]
python .sdd/python/sdd_scripts/query_console_db.py security-present      --feat {n} [--max-age-hours 24]
python .sdd/python/sdd_scripts/query_console_db.py arch-review-present   --feat {n} [--max-age-hours 24]
# exit 0 = entrée FRAÎCHE présente (< 24h) → SKIP
# exit 1 = absente ou stale            → à spawner
```

> **TTL 24h (audit C4 closure 2026-06-07)** : au-delà, le code a probablement
> changé. Override : `--max-age-hours 0` (no TTL) ou valeur custom.

### Batch parallèle (un seul message, appels Agent simultanés)

Construire `BATCH` = liste des reviewers dont la check renvoie exit 1 :

| Condition | Agent ajouté au BATCH |
|---|---|
| `code-review-present` exit 1 | `code-reviewer` |
| `security-present` exit 1 | `security-reviewer` |
| `arch-review-present` exit 1 ET `ArchReviewMode: full` | `arch-reviewer` |

Si `BATCH == []` → aucun spawn (toutes sources fraîches), passer directement à STEP 3.

Sinon dispatcher **tous les agents du BATCH en parallèle** (un seul message
multi-`Agent`, paths d'écriture disjoints, même pattern que §4.1 `auditor-orchestration.md`) :

```
Agent (parallèle): code-reviewer
  prompt: "Audit FEAT {n} — code patterns + anti-patterns (cf. agents/code-reviewer.md).
           Mode standalone /sdd-review. FailOn={CodeReviewFailOn}"

Agent (parallèle): security-reviewer
  prompt: "Audit FEAT {n} — OWASP Top 10, mode scan (cf. agents/security-reviewer.md).
           Mode standalone /sdd-review. FailOn={SecurityFailOn}"

Agent (parallèle): arch-reviewer  [si dans BATCH]
  prompt: "Audit FEAT {n} — Pattern + Layers + ADRs (cf. agents/arch-reviewer.md).
           FailOn={ArchReviewFailOn}"
```

Attendre la fin de TOUS les agents avant de continuer.

**Stage C — contre-vérification sécurité** (`.sdd/rules/auditor-orchestration.md §4.2.bis`) :
si `security-scan` ≠ 🟢 et `AdversarialReviewMode` ≠ `off`, et que
`delivery_gate.py security-blockers --feat-number {n}` rapporte
`blocking_total > 0` → spawn `adversarial-reviewer` (prompt « Contre-vérification
sécurité FEAT {n} — mode security-verify ») **avant** STEP 2.9 : ses réfutations
prouvées ne comptent que si `record-security` s'exécute après lui.

Sur skip (`ArchReviewMode in (manual, off)`) → `arch-reviewer` absent du BATCH,
les findings `[ARCH_*]` ne seront pas présents dans l'agrégation.

Échec d'un agent (timeout, erreur infra) → WARN dans le récap final,
continuer STEP 3 (rapport partiel non bloquant). `arch-reviewer` n'est
jamais bloquant par design.

---

## STEP 2.9 — Preuves spec-compliance + sécurité (avant le verdict)

Le verdict final de `sdd_review.py` (STEP 3) consulte le gate de livraison :
enregistrer d'abord les preuves (les scripts lisent eux-mêmes les rapports
Stage A / Stage B ; `record-security` re-vérifie chaque finding grave contre
`workspace/src`, et exige `SecurityMode: full`) :

```bash
python .sdd/python/sdd_scripts/delivery_gate.py record-spec --feat-number {n} --report workspace/.sys/.validation/{n}-spec-compliance.json --run-id "$SDD_RUN_ID"
python .sdd/python/sdd_scripts/delivery_gate.py record-security --feat-number {n} --report workspace/.sys/.validation/{n}-security-scan.json --run-id "$SDD_RUN_ID"
```

## STEP 3 — Exécuter l'orchestrateur Python (déterministe)

```bash
python .sdd/python/sdd_scripts/sdd_review.py \
  --feat-number {n} \
  [--skip-scans] \
  [--ensure-scans] \
  [--fail-on {info|minor|moderate|serious|critical}] \
  [--json]
```

Exit codes :
- `0` → 🟢 GREEN ou 🟡 YELLOW (verdict sous le seuil) **et** livraison autorisée
- `1` → 🔴 RED (verdict ≥ ReviewFailOn **ou** gate de livraison refusé —
  `quality_verdict` garde le verdict d'audit, `delivery_gate` le détail)
- `2` → erreur infra (FEAT absente, DB inaccessible, args malformés)
- `3` → `--ensure-scans` actif et au moins une source obligatoire manquante (v7.0.0)

Le script effectue automatiquement :
1. **STEP 3.1** — Re-run `quality_scan.py --feat-number {n}` (sauf `--skip-scans`)
   → refresh table `qa_quality`
2. **STEP 3.2** — Read DB : qa_quality + qa_code_review + qa_security
   (mode=`scan`) + qa_a11y + qa_performance + qa_spec_compliance (verdict
   ≠ `verified`) où `feat_n = {n}`
3. **STEP 3.3** — Pour chaque finding, classifier l'owner via
   `triage_issues.classify_path()` :
   - `workspace/src/{BackendName}/**`  → backend
   - `workspace/src/{AppName}/**`      → frontend
   - `workspace/src/{LibName}/**`      → shared
   - autre                                     → unknown
4. **STEP 3.4** — Verdict :
   - 🔴 RED si ≥ 1 finding `critical`/`blocker` OU ≥ 1 ≥ `ReviewFailOn`
   - 🟡 YELLOW si findings sous le seuil mais non vides
   - 🟢 GREEN sinon
5. **STEP 3.4.bis** — Gate de livraison : GREEN/YELLOW →
   `authorize_delivery(workflow="sdd-review")` (via `sdd_lib.delivery_wiring`,
   fail-closed) ; refus → verdict final RED `[DELIVERY_GATE_BLOCKED]`.
6. **STEP 3.5** — Persister `validation_reports` (report_type=`review`).
   Aucun fichier écrit ; rapport rendu à la demande via
   `query_console_db.py review --feat {n} --format md`.

---

## STEP 3.9 — Gate de livraison review (OBLIGATOIRE, `.sdd/docs/delivery-gates.md`)

Avant tout verdict final : la conformité spec doit être **prouvée** (rapport
Stage A enregistré par le script, jamais recopié par l'orchestrateur), sur un
build et des tests réellement exécutés — y compris en `AuditorBatchMode:
legacy-parallel` / `SDD_BYPASS_TWO_STAGE=1` (vitesse, pas dispense de preuve) :

```bash
# record-spec + record-security : faits en STEP 2.9 ; le verdict de sdd_review.py intègre déjà ce
# gate — authorize reste la confirmation explicite avant tout [DONE]
python .sdd/python/sdd_scripts/delivery_gate.py authorize --feat-number {n} --workflow sdd-review --run-id "$SDD_RUN_ID" --json
```

Exit ≠ 0 → `🔴 [DONE/FAIL] FEAT {n} — [DELIVERY_GATE_BLOCKED] …` ; **aucun
`[DONE]`** ni `[DONE/WARN]`. Preuve build/tests manquante : `verify_build.py` /
`verify_tests.py --coverage` (cf. `/qa-generate`).

---

## STEP 4 — Restituer le résultat dans le chat

**Format compressé** (cf. mémoire utilisateur — 1L succès, 2L max erreur) :

🟢 GREEN :
```
🟢 /sdd-review FEAT {n}: 0 findings → GREEN (rapport: query_console_db.py review --feat {n} --format md)
```

🟡 YELLOW :
```
🟡 /sdd-review FEAT {n}: {N} findings (0 ≥ {fail_on}) → YELLOW
   owner: {back:N, front:M} | source: {quality:X, code-review:Y, ...}
   → query_console_db.py review --feat {n} --format md
```

🔴 RED :
```
🔴 /sdd-review FEAT {n}: {N} findings ({T} ≥ {fail_on}) → RED
CAUSE: [REVIEW_VERDICT_RED] {T} findings critical/serious à corriger
FIX: lire `query_console_db.py review --feat {n} --format md` §"Findings déclenchants" puis dispatcher
```

---

## STEP 4.5 — Spawn `adversarial-reviewer` (opt-out, post-agrégation)

Sauf `--no-adversarial` (CLI) OU `AdversarialReviewMode: off` (config),
**et uniquement après** que le rapport consolidé est persisté en base
(`validation_reports` report_type='review' ; l'agent le lit via
`query_console_db.py review --feat {n}` comme précondition) :

```
Agent: adversarial-reviewer
  prompt: "Audit FEAT {n} — avocat du diable post-/sdd-review (cf. agents/adversarial-reviewer.md)."
```

- L'agent produit `workspace/.sys/.validation/{n}-adversarial.json`
  puis appelle `ingest_agent_report --type adversarial --keep-json` qui insère dans
  `validation_reports(report_type='adversarial', verdict='informational')`.
  Seul `security_verifications[]` / `security_missed[]` (contre-vérification
  Stage C) est relu par `record-security` ; les `[ADV_*]` restent informatifs.
- **Verdict consolidé inchangé** : les `[ADV_*]` ne sont PAS agrégés
  dans `validation_reports(report_type='review')` ni dans l'exit code.
  C'est un canal séparé consultable via :
  ```bash
  # Audit final 2026-06-07 (BROKEN-4 closure) : query_console_db.py n'expose
  # pas `--raw-sql` (subcommands explicites uniquement). Pour consulter le
  # canal adversarial, utiliser sqlite3 CLI directement, en lecture seule
  # (`-readonly` obligatoire — hook block_state_forgery, [STATE_FORGERY_BLOCKED]) :
  sqlite3 -readonly workspace/db/console.db \
    "SELECT feat_number, verdict, payload_json FROM validation_reports
     WHERE report_type='adversarial' AND feat_number={n}
     ORDER BY id DESC LIMIT 1"
  ```
- Échec adversarial-reviewer (timeout, erreur infra) → WARN dans le
  récap final, ne bloque jamais (par design).
- Skip légitime via `--no-adversarial` (CLI) OU `AdversarialReviewMode: off` (config) —
  message court `adversarial-reviewer feat-{n}: skipped (opt-out)`.

---

## STEP 5 — Suite manuelle (auto-fix Phase B à venir)

Phase C (arch-reviewer) est câblée via le two-stage gate (cf. STEP 3.0.bis +
STEP 3.0 ci-dessus et la phase `auditor_batch` de `/sdd-full`). Tant que
Phase B (auto-fix dispatcher `dispatch_fixes.py`, à venir v7.2) n'est pas
livrée, le Tech Lead arbitre les findings :

1. Consulter `query_console_db.py review --feat {n} --format md` — colonne **Owner**
   = quel agent dispatcher
2. Pour **backend** issues : `/dev-backend {n}-{m}` (re-spawn idempotent)
   ou édit manuel
3. Pour **frontend** issues : `/dev-frontend {n}-{m}` ou édit manuel
4. Re-run `/sdd-review {n}` jusqu'à convergence

---

## Configuration `## Project Config`

```yaml
# Defaults conservateurs
ReviewMode:                 full        # full | scans-only | read-only
ReviewFailOn:               serious     # info | minor | moderate | serious | critical
AdversarialReviewMode:      full        # off | full (R1, v7.1) — opt-out via --no-adversarial
AdversarialMinAttacks:      5
AdversarialMaxAttacks:      10
```

| Clé | Défaut | Effet |
|---|---|---|
| `ReviewMode` | `full` | `full` = re-scan + read DB ; `scans-only` = re-scan + skip DB read ; `read-only` = pas de re-scan |
| `ReviewFailOn` | `serious` | Seuil de bascule 🟡 → 🔴. `critical` = très permissif, `info` = très strict |
| `AdversarialReviewMode` | `full` | `off` = jamais ; `full` = auto-invoke à chaque `/sdd-review` (défaut) ; bypass : `--no-adversarial` CLI |
| `AdversarialMinAttacks` | `5` | Plancher cible (warn `coverage_warning: true` si moins) |
| `AdversarialMaxAttacks` | `10` | Plafond strict (verdict toujours informational) |

---

## Lectures utiles

- `query_console_db.py review --feat {n}` — JSON résumé du dernier run
- `query_console_db.py review --feat {n} --format md` — rapport humain rendu à la demande
- `validation_reports` table avec `report_type='review'`

---

## Anti-derive

- ❌ JAMAIS d'auto-fix en Phase A (rapport seul)
- ❌ JAMAIS de modification du code applicatif (`workspace/src/`)
- ❌ JAMAIS de ré-écriture des findings dans qa_quality / qa_code_review /
  qa_security / etc. — l'orchestrateur LIT, AGRÈGE, mais ne TOUCHE PAS aux
  tables des auditeurs sources
- ❌ JAMAIS de `--force` pour bypasser un verdict RED (corriger les
  findings puis re-lancer)

---

## Coordination avec autres commandes

| Avant | `/sdd-review` | Après |
|---|---|---|
| `/qa-generate` | ⚠️ pas obligatoire mais recommandé (quality + coverage déjà à jour) | — |
| `/dev-run` | ne lance plus d'auditeurs (2026-11-07) ; `/sdd-review` exige `qa` enregistré (hook `enforce_phase_order`, bypass `SDD_ALLOW_PHASE_SKIP=1` audit-loggué) | — |
| `/sdd-full` | tout fait : qa + two-stage auditors | rapport consolidé déjà produit ; auto-fix (Phase B `--fix`) à venir v7.2 |

`/sdd-review` est **idempotent** : re-runs lisent l'état actuel de la DB,
overwrites la ligne `validation_reports` précédente (via
`replace_validation_reports`).

---

## Chat Output Protocol

> **OBLIGATOIRE (décision Tech Lead 2026-11-13, `output-protocol.md §2.4`)** :
> pendant toute la commande, l'orchestrateur affiche à **chaque** point
> d'avancement le **tableau d'avancement** (Étape | %, mêmes lignes du début à
> la fin, seuls les `%` et l'état changent), **et rien d'autre autour** : ni
> lignes `[AGENT] … (X%)`, ni log d'action, ni récap intermédiaire. Seules
> exceptions sous le tableau : erreur bloquante (§7.2) ou action requise de
> l'utilisateur. Le tableau prime sur la granularité « 1 ligne par update »
> ci-dessous.

> Cette commande applique strictement `.sdd/rules/output-protocol.md`.
> Substance non dupliquée — la règle est SSoT.

**Labels canoniques émis** : `[CODE-REVIEW]`, `[SPEC-REVIEW]`,
`[ARCH-REVIEW]`, `[ADV-REVIEW]` (opt-in), `[SECURITY]`, `[DONE]`
(cf. output-protocol.md §3)
**Plage de progression couverte** : `88-100%` (cf. output-protocol.md §4)

**Granularité cible** : 5-7 updates (agrégation 5 sources : arch +
code + security-scan + spec + quality, puis verdict consolidé style
Sonar).

**Interdits stricts** (cf. §5 du protocole) :
- chemins de fichiers internes (`workspace/...`, `.claude/...`)
- détail des findings par source (compteurs par sévérité suffisent)
- stdout/stderr de bash, JSON dumps sdd_review.py
- snippets de code citées

**Verdict consolidé** : 1 ligne avec emoji style Sonar. Exemple :
`[CODE-REVIEW] Verdict consolidé: 0 critical, 5 serious, 12 moderate — 🟡 WARN. (99%)`.
En cas de RED bloquant : `🔴 [DONE/FAIL] FEAT {n} — [REVIEW_VERDICT_RED] → query_console_db.py review --feat {n} --format md. (99%)`.

**Verdict final** : 1 ligne `[DONE]` (🟢) / `[DONE/WARN]` (🟡) /
`[DONE/FAIL]` (🔴) (cf. §9.1). Pas de "next steps" après (cf. §9.3).

**Bypass debug** : `SDD_CHAT_VERBOSE=1` → mode legacy verbose (§10).

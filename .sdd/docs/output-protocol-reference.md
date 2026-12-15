# Output Protocol — référence détaillée (Read on-demand)

> Complément de la règle `@.sdd/rules/output-protocol.md` (seule rule
> inconditionnelle, chargée par chaque session et chaque sous-agent).
> Allègement 2026-12-11 : la règle ne garde que le normatif (format 1L, labels,
> tableau §2.4, ERROR 3L §7.3, noyau §7.5, interdits, `[DONE]`, bypass) ; les
> exemples, plages détaillées et l'historique vivent ici. Les numéros de section
> ci-dessous reprennent ceux de la règle.

## 1. Historique et périmètre

**Chat** = sortie texte visible par l'utilisateur dans Claude Code (terminal,
VSCode, web). Producteurs concernés : Claude (orchestration), sous-agents SDD,
**executive 1L** depuis v7.0.0. Scripts Python (stdout JSON) et hooks (feedback
bloquant) inchangés.

**Avant v7.0.0** (verbose, 9 lignes) : "Let me read...", "Reads workspace/...",
`{exit: 0, ...}`, etc. **Après** (executive, 2 lignes) :
`[PO] Découpage FEAT en User Stories... (8%)` puis
`[PO] FEAT 1-Auth → 2 US identifiées. (12%)`.

Agents concernés (13 LLM) : `po`, `arch`, `dev-backend`, `dev-frontend`, `qa`,
`elicitor`, `constitutioner`, `specbook-writer`, `code-reviewer`,
`security-reviewer`, `spec-compliance-reviewer`, `arch-reviewer`,
`adversarial-reviewer`, + les 13 commandes user-facing et Claude orchestrateur.
`complexity_router.py` (script déterministe, 0 token) émet `[ROUTER]`.

Audit tokens 2026-08-30 : `error-classification.md` est passée path-scoped
(digests par agent = canal nominal) ; la règle output-protocol porte depuis le
**noyau universel** error-classification (§7.3/§7.5).

## 2. Exemples de format

### 2.1 Update standard

Valides :
```
[PO] Découpage FEAT en User Stories... (8%)
[ARCH] Bootstrap projets et scaffolding DB... (24%)
[DEV-BACKEND] Implémentation endpoints US 1-1... (48%)
[QA] Validation API Gate (tests in-memory)... (82%)
[DONE] FEAT 1-Auth livrée. (100%)
```

Invalides : `[po] reading FEAT file...` (minuscule, anglais),
`[PO] Read workspace/feats/1-Auth.md` (chemin interne),
`[PO] User Stories generated successfully!` (pas de %, pas de gérondif).

### 2.2 Update résultat
```
[PO] 2 User Stories créées (1-1-Login, 1-2-Reset). (12%)
[DEV-BACKEND] Backend US 1-1 livré, build vert. (54%)
[QA] Coverage 82% ≥ seuil 80%, verdict 🟢. (88%)
```

## 3. Labels — sources et phases

| Label chat | Agent / Commande source | Phase pipeline |
|---|---|---|
| `[ANALYSIS]` | `/feat-generate` (élicitation initiale) | 1 |
| `[ELICITOR]` | agent `elicitor` (`/feat-deepen`) | 1.5 |
| `[ROUTER]` | `sdd_scripts/complexity_router.py` (rubric `docs/rubrics/complexity-router-scoring.md`, opt-in STEP 0 `/sdd-full`) | 1.8 |
| `[PO]` | agent `po` (`/us-generate`) | 2 |
| `[VALIDATE]` | `/feat-validate` (Readiness Gate) | 2.6 |
| `[PLAN]` | `/dev-plan` + agents `dev-*` en mode `:plan` | 2.7 |
| `[ARCH]` | agent `arch` (`/arch-init`) — bootstrap + scaffolding DB | 3 |
| `[CONSTITUTION]` | agent `constitutioner` (Phase B finalize post-arch) | 3.5 |
| `[DEV-BACKEND]` | agent `dev-backend` (`/dev-backend`) | 4 |
| `[DEV-FRONTEND]` | agent `dev-frontend` (`/dev-frontend`) | 4 |
| `[QA]` | agent `qa` (`/qa-generate`) + API Gate | 4-5 |
| `[CODE-REVIEW]` | agent `code-reviewer` | 5 |
| `[SPEC-REVIEW]` | agent `spec-compliance-reviewer` | 5 |
| `[SECURITY]` | agent `security-reviewer` | 5 |
| `[ARCH-REVIEW]` | agent `arch-reviewer` | 5 |
| `[ADV-REVIEW]` | agent `adversarial-reviewer` (opt-out — skip avec `--no-adversarial`) | 5 |
| `[REVERSE]` | les 16 agents `reverse-*` + 19 commandes `/sdd-reverse*` + `/sdd-db-*` (suffixes et format : `rules/reverse-engineering.md §7`) | reverse 1-4 |
| `[SPECBOOK]` | agent `specbook-writer` (`/spec-book`, cache `workspace/docs/.sys/sections/`) | 5 (post-livraison) |
| `[DONE]` | verdict final pipeline | 100% |

Historique : `[ROUTER]` et `[REVERSE]` ajoutés à l'audit 2026-06-11,
`[SPECBOOK]` le 2026-07-25. `[REVIEW]` (générique) supprimé v7.0.0-alpha —
matcher désormais `^\[(?:CODE|SPEC|ARCH|ADV)-REVIEW\]`. `[ARCH]` reste réservé
à l'agent `arch` ; la finalisation par `constitutioner` émet `[CONSTITUTION]`.

Exemples de suffixes : `[DEV-BACKEND/FIXING]`, `[QA/WARN]`, `[ARCH/SKIP]`.

## 4. Plages de progression (table détaillée)

| Phase | Label dominant | Plage % |
|---|---|---|
| Analyse FEAT | `[ANALYSIS]` | 0-5 |
| Élicitation | `[ELICITOR]` | 5-8 |
| User Stories | `[PO]` | 8-12 |
| Readiness gate | `[VALIDATE]` | 12-15 |
| Planning technique | `[PLAN]` | 15-22 |
| Architecture + DB | `[ARCH]` | 22-32 |
| Finalize ADRs + constitution | `[CONSTITUTION]` | 32-36 |
| Backend (ALL US) | `[DEV-BACKEND]` | 36-58 |
| API Gate (in-memory) | `[QA]` (gate API) | 58-66 |
| Frontend (ALL US) | `[DEV-FRONTEND]` | 66-78 |
| QA (tests + coverage) | `[QA]` | 78-88 |
| Code review | `[CODE-REVIEW]` | 88-91 |
| Spec compliance | `[SPEC-REVIEW]` | 91-94 |
| Security review | `[SECURITY]` | 94-96 |
| Arch review | `[ARCH-REVIEW]` | 96-98 |
| Adversarial review (opt-out, défaut) | `[ADV-REVIEW]` | 98-99 (jamais 100% — réservé `[DONE]`) |
| Verdict final | `[DONE]` | 100 |

Invocation isolée (ex. `/dev-backend 1-1` hors `/sdd-full`) : 0%→100% sur scope local.

## 5. Interdits — exemples détaillés

| Catégorie | Exemples interdits |
|---|---|
| **Logs/traces** | "Reading file...", chemins internes (`workspace/...`, `.claude/...`), stdout/stderr bruts, stack traces, JSON dumps, commandes bash, liste de Read/Edited |
| **Implémentation** | Noms de classes/méthodes/composants, versions libs, lignes de code, diffs, SQL de migrations, routes HTTP (`POST /api/...`) |
| **Métadonnées** | Context budget (`24.3 KB`), tokens/coûts USD, preflight `A1 OK`, cache hit/miss, audit logs internes |
| **Narration** | "Let me check...", "I'll now...", "Done. Now moving on...", réflexions internes, listes à puces > 3 items |

## 6. Patterns autorisés — détail

- **Updates de progression** : 1 ligne par STEP majeure, cible **3-6 updates/invocation** (plus = bruit)
- **Compteurs métier** : `2 User Stories créées`, `5 endpoints livrés`, `47/47 tests passés`, `coverage 82%`, verdict `🟢/🟡/🔴`
- **IDs métier** : `FEAT 1-Auth`, `US 1-1-Login`, `AC-3 non couverte`, classe d'erreur `[QA_COVERAGE_GAP]`
- **Pointeurs source** (debug Tech Lead) : 1 pointeur max sans contenu, ex. `[QA/FAIL] Tests échec sur US 1-2 → console.db qa_api_tests (query_console_db.py feat-stats --feat 1 --format md). (84%)`

## 7. Erreurs — exemples

### 7.1 Séparation des surfaces

| Surface | Format | Audience |
|---|---|---|
| **Chat** | 1 ligne compressée avec classe `[CLASS]` | Tech Lead (vue live) |
| **Disque** | 3 lignes `ERROR / CAUSE / FIX` complet | `build_loop`, hooks, dashboards, audit post-hoc |

### 7.2 Chat (1 ligne)
```
🔴 [DEV-BACKEND/FAIL] Build US 1-2 — [BUILD_BLOCKING] cycle DI détecté → stderr build_loop (voir chat). (48%)
🔴 [QA/FAIL] Coverage US 1-1 — [QA_COVERAGE_GAP] 62% < seuil 80% → console.db qa_coverage (query_console_db.py coverage --feat 1 --format md). (84%)
🔴 [VALIDATE/FAIL] FEAT 1 NO-GO — [READINESS_NO_GO] 2 ACs sans Given/When/Then → workspace/.sys/.validation/1-readiness.md. (15%)
```

### 7.3 Historique du format disque
Format canonique ex-`error-classification.md §2`, déplacé dans la règle
output-protocol à l'audit tokens 2026-08-30 (§2 là-bas en garde le squelette
côté taxonomie).

### 7.4 Verdicts intermédiaires (🟡 WARN non bloquant)
```
🟡 [QA/WARN] API Gate US 1-1 — couverture endpoints partielle (12/16) → continue. (66%)
🟡 [CODE-REVIEW/WARN] Code review FEAT 1 — 3 issues serious mais < seuil. (94%)
```

## 8. `build_loop` — exemples
```
[DEV-BACKEND/FIXING] Correction erreur compilation (iter 1/3)... (48%)
🔴 [DEV-BACKEND/FAIL] US 1-2 — [BUILD_LOOP_EXHAUSTED] 3/3 iters sans convergence → stderr build_loop (voir chat). (48%)
```
Le `%` ne progresse pas pendant les retries : le Tech Lead voit que le coût
monte sans avancement. Échec terminal = `[BUILD_LOOP_EXHAUSTED]` (iters) ou
`[BUILD_LOOP_COST_EXCEEDED]` (cap $).

## 9. Verdicts finaux — exemples
```
[DONE] FEAT 1-Auth livrée — 🟢 GREEN (2 US, 47 tests, coverage 82%, 0 issue critique). (100%)
[DONE/WARN] FEAT 1-Auth livrée — 🟡 WARN (3 issues serious, voir query_console_db.py review --feat 1 --format md). (100%)
[DONE/FAIL] FEAT 1-Auth — 🔴 RED, pipeline interrompu — voir query_console_db.py review --feat 1 --format md. (66%)
```

## 11. Enforcement

**Périmètre** : les 13 agents LLM + `complexity_router.py` (`[ROUTER]`), les 13
commandes user-facing (cf. `entrypoint-body.md §3`), et Claude orchestrateur.
**Enforcement** : prompt-side (règle auto-injectée) + revue humaine. Hook
`PreOutputHook` runtime = follow-up hors scope (cf. roadmap).

> **Règle mentale** : "Le Tech Lead voit l'avancement métier ; le disque garde
> le détail technique. Pas de `[AGENT]` + résumé + % → pas de sortie en chat."

## 12. Pointeurs

- `build-and-loop.md §1.3` — statuts QA API Gate (PASS/WARN/FAIL/SKIPPED/INFRA_BLOCKED)
- `quality.md §A` — verdict coverage 🟢/🟡/🔴
- `CLAUDE.md §7` — conventions strictes (chat output minimal)
- `docs/conventions.md` — TOC règles cross-cutting
- `docs/output-protocol-minimal.md` — mode `SDD_CHAT_MINIMAL=1`

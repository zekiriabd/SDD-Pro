# Error Classification — digest for `security-reviewer`
> **GENERATED — do not edit.** Slice of `@.claude/rules/error-classification.md` for the `security-reviewer` agent (audit 2026-06-12, block 5). Regenerate via `python .sdd/python/sdd_admin/sync_error_class_digests.py`.
>
> Contains the §0 quick-ref (full 16-family map) + this agent's families + the universal format/loop sections. For a class OUTSIDE this slice, §0 names its family — Read the full file on-demand (rule `build-and-loop.md §8`).
## 0. Quick reference — 16 familles (209 classes)

| # | Famille | Classes | Émetteur principal | Comportement build_loop |
|---|---|---:|---|---|
| §1.1 | **Runtime** (`[NETWORK]`/`[AUTH]`/`[PERMISSION]`/`[NOT_FOUND]`/`[TIMEOUT]`/`[DISK]`/`[ENV_*]`/`[INFRA_BLOCKED]`) | 9 | tous | STOP |
| §1.2 | **Pipeline** (`[STACK_MALFORMED]`/`[FEAT_*]`/`[PLAN_*]`/`[READINESS_*]`/`[INVALID_*]`/`[POC_*]`/`[PO_HASH_*]`/...) | 27 | po, arch, validate_plan.py | STOP |
| §1.3 | **Contrat ownership** (`[PRESERVES_VIOLATED]`/`[ADDS_VIOLATED]`/`[LAYER_VIOLATION]`/`[FILE_*]`/`[US_*]`/`[DB_STRUCTURE_CHANGE_FORBIDDEN]`/`[REVIEWER_CONFINEMENT_VIOLATION]`) | 15 | dev-*, arch, set_us_status.py, confine_reviewers | STOP |
| §1.4 | **Build** (`[BUILD_*]`/`[DEP_MISSING]`/`[CIRCULAR_DEP]`) | 5 | dev-* | **ITÈRE** sur `[BUILD_CORRECTIBLE]` uniquement |
| §1.5 | **Anti-derive** (`[DERIVE_VIOLATION]`/`[STACK_LIBRARY_*]`/`[REFACTOR_HORS_SCOPE]`/...) | 7 | dev-* | STOP |
| §1.6 | **UI fidelity** (`[UI_FIDELITY_GAP]`/`[UI_TOKEN_VIOLATION]`/`[FRONTEND_BACKEND_CONTRACT_GAP]`) | 3 | dev-frontend | STOP/retry |
| §1.7 | **QA** (`[QA_TEST_FAILED]`/`[QA_COVERAGE_GAP]`/`[QA_OWNERSHIP_*]`/`[ACCEPTANCE_GATE_FAILED]`/`[ACCEPTANCE_REPORT_MISSING]`/`[DELIVERY_GATE_BLOCKED]`/...) | 12 | qa | STOP (RED bloquant) |
| §1.8 | **Parallélisme** (`[LIBNAME_LOCK_HELD]`/`[LOCK_HELD]`/`[LIBNAME_SIGNATURE_CONFLICT]`/`[LIBNAME_LOCK_INVALID_ARG]`) | 4 | dev-* | STOP |
| §1.9 | **A11Y** (`[A11Y_*]`) — héritage, réactivé via `ingest_axe.py` | 11 | CI ingest (Lighthouse/axe) | report only |
| §1.10 | **Code Review** (`[REVIEW_*]`) — `code-reviewer` agent | 12 | code-reviewer | report only (verdict 🟢/🟡/🔴) |
| §1.11 | **Security** (`[SEC_*]`/`[SECURITY_RED]`/`[SECURITY_FINDING_UNPROVEN]`/`[SECURITY_FINDING_REFUTED]`) — OWASP Top 10 2021 + gate de livraison | 26 | security-reviewer, delivery_gate.py record-security | report only + 8 hard-blocking ; gate livraison bloquante |
| §1.12 | **Perf** (`[PERF_*]`) — héritage, réactivé via `ingest_lighthouse.py` | 16 | CI ingest | report only |
| §1.13 | **Spec Compliance** (`[SPEC_*]`) — AC-by-AC verification | 9 | spec-compliance-reviewer | report only |
| §1.14 | **Tooling/Governance** (`[SCAN_*]`/`[DISCOVER_*]`/`[CHECKPOINT_*]`/`[CONFIG_*]`/`[PROFILE_*]`/`[DRIFT_*]`/`[ARCH_*]`/`[REVIEW_*]`/`[AUDITOR_RUNTIME_ERROR]`/`[STACK_COMBO_*]`/`[FRAMEWORK_PROTECTED]`/`[ENV_BYPASS_BLOCKED]`/`[STATE_FORGERY_BLOCKED]`/`[PRICING_UNKNOWN]`/`[SECRET_PROVIDER_LEAK_RISK]`/`[PACK_UNUSABLE]`/`[PLAN_SCOPED_SRC]`/`[HOOK_CRASH]`/`[SPAWN_*]`/hooks préflight) | 46 | scripts mono-shot + hooks | mostly info, qq. bloquantes |
| §1.15 | **Adversarial** (`[ADV_*]`) — opt-out (actif par défaut, `--no-adversarial` pour skip) | 6 | adversarial-reviewer | informational |
| §1.16 | **Inconnue** (`[UNKNOWN]`) | 1 | fallback | report only |

**Verdict consolidé** (§1.10-1.13) dépend du seuil `{Kind}FailOn` du
Project Config (`info|minor|moderate|serious|critical`). Voir §3.1 pour
le tableau d'actions par famille.

---

## 1. Familles pertinentes
### 1.1 Runtime (env, infra, dépendances)

| Préfixe | Usage | Phase |
|---|---|---|
| `[NETWORK]` | Timeout, firewall, VPN, service unreachable | DB scan, smoke, package fetch |
| `[AUTH]` | Login failed, expired token, invalid credentials | DB scan, gh, npm publish |
| `[PERMISSION]` | Droits insuffisants, FS read-only, sudo required | DB scan, FS write, init |
| `[NOT_FOUND]` | Database / file / package / endpoint absent | Tous |
| `[TIMEOUT]` | Smoke timeout, build_loop timeout, command timeout | Smoke, build, init |
| `[DISK]` | No space left, disk full, FS error | File write |
| `[ENV_MISSING]` | Env var requise absente | DB env vars, secrets |
| `[ENV_PROPAGATION_FAILED]` | Env vars shell parent invisibles dans sub-agent Bash | arch Phase B via tool `Agent` |
| `[INFRA_BLOCKED]` | Échec d'infrastructure générique (test runner absent, env de test cassé, disk, sentinel illisible) — distinct d'une régression code : « je n'ai pas pu exécuter », pas « le code est cassé ». Émis transversalement (`complexity_router.py`, `protect_framework.py`, `validate_acceptance.py`, `resolve_us_hash_sentinel.py`, `/sdd-bootstrap`). | tous (mono-shot) |

> **Post-mortem `[ENV_PROPAGATION_FAILED]` (2026-05-11)** : sub-agent
> Bash peut ne pas hériter des env vars du shell parent. Stratégies de
> récupération (préférence décroissante) :
> 1. `.env` projet + lib dotenv natif (`DotNetEnv`/`spring-dotenv`/
>    `python-dotenv`) — découple du shell parent (PRÉFÉRÉ)
> 2. Export explicite par sous-commande (`env DB_HOST=$DB_HOST cmd`)
> 3. Échec total → ERROR, jamais skip silencieux de Phase B (load-bearing
>    pour cohérence entities ↔ DB).
### 1.11 Security (OWASP Top 10 2021, depuis v6.3.2)

Émis par l'agent `security-reviewer` (Sonnet 5.5, modes `threat-model` +
`scan`). Chaque classe porte une **sévérité** ordinale + une référence
**OWASP** et **CWE** quand applicable. Le verdict 🟢/🟡/🔴 dépend du
seuil `SecurityFailOn` du Project Config, sauf classes hard-blocking.

| Préfixe | OWASP | CWE | Sévérité | Mode |
|---|---|---|---|---|
| `[SEC_SECRET_HARDCODED]` | A02/A07 | CWE-798 | critical (hard-blocking) | scan §5.1 |
| `[SEC_SECRET_DEV_CONFIG]` | A05 | CWE-798 | moderate | scan §5.1 (downgrade pour dev configs) |
| `[SEC_SQL_INJECTION]` | A03 | CWE-89 | critical (hard-blocking) | scan §5.2 |
| `[SEC_COMMAND_INJECTION]` | A03 | CWE-78 | critical (hard-blocking) | scan §5.2 |
| `[SEC_XSS_RISK]` | A03 | CWE-79 | critical (back) / serious (front) | scan §5.3 |
| `[SEC_BROKEN_AUTHZ]` | A01 | CWE-862 | critical (hard-blocking) | scan §5.4 |
| `[SEC_BROKEN_AUTHN]` | A07 | CWE-287 | critical (hard-blocking) | scan §5.4 |
| `[SEC_IDOR]` | A01 | CWE-639 | serious | scan §5.4 |
| `[SEC_CRYPTO_WEAK]` | A02 | CWE-327 | serious | scan §5.5 |
| `[SEC_CRYPTO_NO_SALT]` | A02 | CWE-759 | serious | scan §5.5 |
| `[SEC_RANDOM_INSECURE]` | A02 | CWE-338 | serious | scan §5.5 |
| `[SEC_CORS_PERMISSIVE]` | A05 | CWE-942 | serious | scan §5.6 |
| `[SEC_HEADERS_MISSING]` | A05 | CWE-693 | moderate | scan §5.6 |
| `[SEC_DEV_ENDPOINTS_EXPOSED]` | A05 | CWE-1188 | serious | scan §5.6 |
| `[SEC_JWT_MISCONFIG]` | A07 | CWE-1004 | critical (hard-blocking) | scan §5.7 |
| `[SEC_COOKIE_INSECURE]` | A07 | CWE-614 | serious | scan §5.7 |
| `[SEC_PASSWORD_WEAK_POLICY]` | A07 | CWE-521 | moderate | scan §5.7 |
| `[SEC_DESERIALIZATION_UNSAFE]` | A08 | CWE-502 | critical (hard-blocking) | scan §5.8 |
| `[SEC_LOGGING_SECRETS]` | A09 | CWE-532 | serious | scan §5.9 |
| `[SEC_STACK_TRACE_EXPOSED]` | A09 | CWE-209 | serious | scan §5.9 |
| `[SEC_SSRF_RISK]` | A10 | CWE-918 | critical (hard-blocking) | scan §5.10 |
| `[SEC_ENV_VAR_FORBIDDEN]` | A05 | CWE-1188 | serious | scan §5.11 (audit 2026-06-06) |
| `[SEC_CORS_MISSING]` | A05 | CWE-942 | serious | scan §5.6 (audit 2026-06-07 — backend SPA-facing sans config CORS, cf. `library-and-stack.md §B.5`) |

**Hard-blocking systématique** (8 classes — override `SecurityFailOn`) :
`[SEC_SECRET_HARDCODED]`, `[SEC_SQL_INJECTION]`, `[SEC_COMMAND_INJECTION]`,
`[SEC_BROKEN_AUTHZ]`, `[SEC_BROKEN_AUTHN]`, `[SEC_DESERIALIZATION_UNSAFE]`,
`[SEC_JWT_MISCONFIG]`, `[SEC_SSRF_RISK]`. Substance : `agents/security-reviewer.md §7.3`.

**Gate de livraison sécurité** (`sdd_scripts/delivery_gate.py record-security`, check
`security` requis par `/sdd-full` et `/sdd-review`, 2026-12-11) :

| Préfixe | Sens | Bloquant |
|---|---|:---:|
| `[SECURITY_RED]` | Rapport `{n}-security-scan.json` refusé : absent/illisible, autre FEAT, `SecurityMode` off/manual, verdict RED, finding ≥ `SecurityFailOn` ou classe hard-blocking (toute sévérité), `scan.files_scanned` = 0 avec des sources | OUI (aucun bypass) |
| `[SECURITY_FINDING_UNPROVEN]` | Finding critical/serious/hard-blocking non ancré dans le code : `file` hors `workspace/src` (`..`, absolu hors arbre, lien sortant) ou absent, ou `snippet` vide / introuvable dans le fichier (espaces normalisés). Fail-closed : relancer `security-reviewer` | OUI (aucun bypass) |
| `[SECURITY_FINDING_REFUTED]` | Informatif : finding bloquant retiré du compte car réfuté par `adversarial-reviewer` (`{n}-adversarial.json` `security_verifications[]`, `security_report_sha256` = rapport lu, `refuted` true, `confidence` ≥ 0.8, preuve ancrée sous `workspace/src`). Jamais pour `[SEC_SECRET_HARDCODED]` / `[SEC_SQL_INJECTION]`. Tracé dans `details.refuted_findings` + `delivery-gate.jsonl` ; verdict RED → YELLOW effectif si 0 bloquant restant | NON (trace) |

**Audit 2026-06-06 — `[SEC_ENV_VAR_FORBIDDEN]`** : code applicatif lisant
directement les env vars (`Environment.GetEnvironmentVariable("DB_*")`,
`process.env.DB_*`, `os.environ["DB_*"]`, `@Value("${DB_*}")`) pour les clés
provisionnées via `stack.md` (DB, AUTH_JWT, AZ_*, SMTP_*). Contredit Pattern B
(stack.md = SSoT, arch peuple les configs natives en clair). Le code doit
lire la config native (`IConfiguration`, `@Value` sur les clés `spring.datasource.*`,
`config.get('db.password')`, `Settings().db_password`) — jamais les env vars
directement. Cf. `agents/arch.md §STEP 4.5`, `rules/library-and-stack.md §1.0`.

**Coordination avec code-reviewer** : `[REVIEW_SECRETS_HARDCODED]` (§1.10)
est dé-dupliqué par `security-reviewer.md §6` quand `code-review.json`
existe — évite double-rapport sur les mêmes file+line.

**Mode `threat-model`** (pré-dev) émet uniquement des items
**informationnels** (verdict `"informational"`, jamais 🔴/🟡/🟢).
Chaque threat porte une catégorie STRIDE (`Spoofing`/`Tampering`/
`Repudiation`/`InfoDisclosure`/`DoS`/`Elevation`) + control recommandé.
### 1.16 Inconnue

| Préfixe | Usage |
|---|---|
| `[UNKNOWN]` | Erreur non classifiable (stderr brut, exception non gérée) |

---
## 2. Format obligatoire

**Noyau universel déplacé** (audit tokens 2026-08-30) : le format canonique —
chat 1L (`🔴 [AGENT/FAIL] … [CLASS] …`) et rapport 3L disque
(`ERROR / CAUSE / FIX`) avec exemple `[BUILD_CORRECTIBLE]` — est porté par
**`output-protocol.md §7`** (§7.2 chat, §7.3 disque + exemple, §7.5 noyau),
rule inconditionnelle auto-injectée dans tout contexte. Rappel du squelette
rapport (persisté en base `console.db` ou stderr ; ex-`workspace/qa/...`,
`.sys/.validation/...`) :
```
ERROR: {feat/us/task or pipeline-step} failed
CAUSE: [{CLASS}] {détail 1L}
FIX: {action 1L}
```
`[BUILD_CORRECTIBLE]` itère, `[BUILD_BLOCKING]` fail-fast — comportements §1.4,
décision mécanique §3.

---
## 3. Comportement `build_loop` selon classe

Une seule classe déclenche une itération `build_loop` :

| Itère ? | Classe(s) | Action |
|:---:|---|---|
| **OUI** (max `BuildLoopMaxIter`) | `[BUILD_CORRECTIBLE]` | Re-dispatch agent avec stderr |
| NON | tout le reste | STOP, ERROR au Tech Lead — voir tableau §3.1 |
## 5. Règle mentale

**"Pas de bloc ERROR sans préfixe `[CLASS]`. Si rien ne matche → `[UNKNOWN]`."**

Reprise verbatim dans `output-protocol.md §7.5` (canal universel — auto-injecté
partout). Discipline qui permet à `build_loop` de décider mécaniquement, aux
scripts de classer sans LLM, au dashboard de visualiser par cause-racine.

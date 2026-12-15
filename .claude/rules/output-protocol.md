# Règle — Output Protocol (chat executive, v7.0.0)

> Seule rule inconditionnelle (chargée par chaque session et sous-agent) : ne
> garder ici que le normatif. Exemples, plages détaillées, historique :
> `@.sdd/docs/output-protocol-reference.md` (Read on-demand, mêmes n° de §).
> Porte aussi le noyau error-classification (§7.3/§7.5).

## 1. Périmètre

Chat = texte visible par l'utilisateur. Concerne Claude orchestrateur, les 13
agents LLM et les 13 commandes user-facing. N'impacte PAS les fichiers disque
(rapports, ledgers, ADRs), le stdout des scripts, ni le format ERROR 3L (§7.3).

## 2. Format canonique

### 2.1 Update (1 ligne)
```
[AGENT] Action courte au gérondif... (PROGRESS%)
```
Label §3 en majuscules entre crochets ; 3-10 mots métier (pas de technique) ;
entier 0-100 suivi de `%` entre parenthèses ; 1 ligne stricte.

### 2.2 Résultat (1 ligne, post-step)
`[AGENT] Résultat factuel sans détail. (PROGRESS%)`

### 2.3 Verdict final
`[DONE] FEAT {n}-{Name} livrée — {🟢 GREEN|🟡 WARN|🔴 RED}. (100%)` — rien
après, sauf bloc ERROR si 🔴 (§7).

### 2.4 Tableau d'avancement — orchestrateur de pipeline (décision Tech Lead 2026-11-13)

Pendant un pipeline multi-phases (`/sdd-full`, `/dev-run`, `/qa-generate`,
`/sdd-review`), Claude orchestrateur réémet à chaque point d'avancement **un
tableau Markdown stable**, au lieu de lignes `[AGENT] … (X%)` :

```
| Étape | % |
|---|---|
| FEAT + User Stories | 100 % |
| Contrôle de préparation | 100 % (GO) |
| Plans techniques | 60 % |
| Code | 0 % |
| Tests (QA) | 0 % |
| Revues | 0 % |
| Livraison | 0 % |
```

- Mêmes lignes, même ordre tout le run : seuls `%` et état (`GO`, `🟢`,
  `🟡 WARN`, `🔴`, `2/3 US`…) changent ; phase sautée = `— (sautée)`.
- Libellés métier (ni agent, ni commande, ni chemin).
- Le tableau seul. Exceptions, sous le tableau : erreur bloquante (§7.2) ou
  action requise de l'utilisateur (gate, checkpoint, question).
- `%` = avancement de la phase (2 US sur 3 → `67 %`), monotone sauf `[…/FIXING]`.
- Fin : dernier tableau puis la ligne `[DONE]` (§9).

Sous-agents : format 1 ligne §2.1-§2.3. Bypass : §10 / §10.bis.

## 3. Labels autorisés (liste fermée, 19)

`[ANALYSIS]` `[ELICITOR]` `[ROUTER]` `[PO]` `[VALIDATE]` `[PLAN]` `[ARCH]`
`[CONSTITUTION]` `[DEV-BACKEND]` `[DEV-FRONTEND]` `[QA]` `[CODE-REVIEW]`
`[SPEC-REVIEW]` `[SECURITY]` `[ARCH-REVIEW]` `[ADV-REVIEW]` `[REVERSE]`
`[SPECBOOK]` `[DONE]`. Aucun autre label. Suffixes d'état : `/FIXING`
(itération de correction), `/SKIP`, `/WARN` (🟡, continue), `/FAIL` (🔴, STOP).

## 4. Progression

Monotone croissante sur un run (sauf `[…/FIXING]`). Plages : ANALYSIS 0-5 ·
ELICITOR 5-8 · PO 8-12 · VALIDATE 12-15 · PLAN 15-22 · ARCH 22-32 ·
CONSTITUTION 32-36 · DEV-BACKEND 36-58 · QA API Gate 58-66 · DEV-FRONTEND 66-78 ·
QA 78-88 · CODE-REVIEW 88-91 · SPEC-REVIEW 91-94 · SECURITY 94-96 ·
ARCH-REVIEW 96-98 · ADV-REVIEW 98-99 · DONE 100. Invocation isolée : 0→100.

## 5. Interdits en chat

- logs, chemins internes, stdout/stderr, stack traces, JSON, commandes shell ;
- code : classes, versions de libs, diffs, SQL, routes HTTP ;
- métadonnées : budget de contexte, tokens, coûts, cache, preflight ;
- narration (« Let me… », « I'll now… »), listes de plus de 3 puces ;
- label hors §3, ligne dupliquée, saut direct à `[DONE]`.

Exception : `iter X/Y` uniquement dans `[…/FIXING]`.

## 6. Autorisé

3-6 updates par invocation ; compteurs et IDs métier (`FEAT 1-Auth`,
`47/47 tests`, `[QA_COVERAGE_GAP]`) ; au plus 1 pointeur source sans contenu.

## 7. Erreurs : chat 1L, disque 3L

### 7.2 Chat (1 ligne)
```
🔴 [AGENT/FAIL] {résumé} — [CLASS_PREFIX] {détail 1L} → {pointer rapport}. ({PROGRESS%})
```

### 7.3 Format ERROR sur disque (3 lignes — SSoT universel)
```
ERROR: {feat/us/task or pipeline-step} failed
CAUSE: [{CLASS}] {détail 1L}
FIX: {action 1L}
```
Exemple :
```
ERROR: dev-backend 1-2 build failed (iter 1/3)
CAUSE: [BUILD_CORRECTIBLE] missing import 'SIM.Backend.Services.IBebeService' in BebesEndpoints.cs:1
FIX: add 'using SIM.Backend.Services;'
```
**DOIT** rester intact (parsé par build_loop et les hooks).

### 7.5 Noyau universel error-classification

- Format : chat 1L §7.2, disque 3L §7.3.
- Règle mentale : *« Pas de bloc ERROR sans préfixe `[CLASS]`. Si rien ne
  matche → `[UNKNOWN]`. »* — décision mécanique build_loop, classement 0-LLM.
- Taxonomie complète : `@.sdd/rules/error-classification.md` (Read
  on-demand) ; tranche par agent : `.sdd/digests/error-classification.{agent}.md`
  (Read en STEP contexte — canal nominal des 13 agents).

## 8. Itérations `build_loop`

Chaque itération (≤ `BuildLoopMaxIter`, défaut 3) est visible :
`[AGENT/FIXING] … (iter 1/3)... (X%)`, `%` figé pendant les retries. Échec
terminal (`[BUILD_LOOP_EXHAUSTED]`, `[BUILD_LOOP_COST_EXCEEDED]`) : format §7.2.

## 9. `[DONE]`

Une seule ligne finale : `[DONE]`, `[DONE/WARN]` ou `[DONE/FAIL]` + verdict
agrégé + `(X%)`. Sous orchestration, elle suit le dernier tableau §2.4. Après
elle, aucune ligne (ni « next steps », ni « feel free to ask »).

## 10. Bypass `SDD_CHAT_VERBOSE=1`

Rétablit le mode verbeux pré-v7.0.0 (debug). Sinon : executive strict.

## 10.bis Mode minimal `SDD_CHAT_MINIMAL=1`

CI/CD : 1 ligne de résultat par agent, erreurs/warnings conservés ; `VERBOSE`
gagne sur collision. Détail : `@.sdd/docs/output-protocol-minimal.md`.

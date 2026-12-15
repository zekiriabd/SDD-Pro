# po — référence lue à la demande

> Détail extrait de `agents/po.md` (allègement du prompt, 2026-12-11).
> L'agent garde les STEPs, les STOP, le format des fichiers US, la ligne de
> confirmation et les classes d'erreur ; ce fichier porte les procédures
> conditionnelles détaillées et leurs justifications. Chaque section indique
> **quand** l'agent la lit.

## §1 Auto-bootstrap de `constitution.md` (STEP 8.5.0)

**À lire si** `workspace/.sys/.context/constitution.md` est **absent** au
STEP 8.5.

Procédure idempotente (durcie 2026-05-21, plus de skip silencieux — corrige le
`[CONST-MISSING]` chronique des projets dont les FEATs sont déposées à la main
sans passer par `/feat-generate`) :

1. Read `.sdd/templates/constitution.template.md`.
2. Substituer les placeholders :
   - `{ProjectName}` ← valeur `AppName` (ou `ProjectName`) du
     `## Project Config` de `workspace/stack/stack.md`, fallback
     `Unnamed-Project` si absent ;
   - `{YYYY-MM-DD}` ← date du jour (UTC).
3. Write `workspace/.sys/.context/constitution.md` (`mkdir -p` du parent).
4. Logguer `constitution§1: bootstrapped (auto, FEAT {n} déclencheur)`.
5. Continuer STEP 8.5 normalement : le fichier existe, les acteurs de la FEAT
   sont ajoutés en §3 via 8.5.1.

**Pourquoi PO** : `/feat-generate` est l'owner principal du bootstrap
(`.sdd/rules/ownership.md §B.1`). Quand les FEATs arrivent directement dans
`workspace/feats/`, PO est le premier agent à pouvoir créer le fichier (il a
déjà les acteurs de la FEAT en mémoire). Cette responsabilité secondaire est
idempotente et ne casse pas le contrat owner-principal.

## §2 Placeholders bootstrap du tableau §3 (STEP 8.5.1)

**À lire si** le tableau §3 contient une ligne dont la 1ʳᵉ cellule ressemble
à un placeholder, ou si le read-back 8.5.4 échoue.

Formats reconnus comme placeholder (à **remplacer** par Edit, pas append) :
- `<a completer par agent PO>` (format observé sur le run 1-pvlist) ;
- `<acteur-1>`, `<acteur-2>`, `<acteur-N>` (format de
  `templates/constitution.template.md`) ;
- regex générique : la cellule entière vaut `<...>` ou `` `<...>` ``
  (chevrons + contenu, backticks optionnels).

Exemple de remplacement :
```
AVANT :
| `<a completer par agent PO>` | <role> | - |

APRÈS (1er acteur) :
| `{acteur1}` | {rôle extrait FEAT} | `{n}-{FeatName}` |
```

Origine du read-back 8.5.4 (v3.1.3) : sur le run audité 1-pvlist, le
placeholder n'a pas été détecté, l'Edit n'a pas matché et le STEP a été
sauté sans erreur ; §3 est resté vide pendant tout le projet.

## §3 Sentinel `Parent FEAT hash` — chemins de résolution (STEP 8)

**À lire si** le sentinel `sha256:COMPUTE_REQUIRED` n'est pas résolu en aval
(`[FEAT_HASH_MISMATCH]` chez `dev-*` ou les auditors).

Le hash sha256 est calculé par un script déterministe, jamais par le LLM
(0 token, pas d'erreur de formatage). Deux chemins redondants :

1. **Nominal** : `/us-generate` STEP 3.0 invoque
   `sdd_scripts/resolve_us_hash_sentinel.py --feat-number {n}` (≈50 ms) qui
   patche les fichiers US.
2. **Filet** : hook `SubagentStop matcher=po` → même script en
   `--auto-detect`, pour `po` invoqué hors `/us-generate` (`Agent: po`
   standalone, debug, orchestrateur custom). Idempotent : no-op si déjà résolu.

Sans ce filet, tous les downstream émettraient `[FEAT_HASH_MISMATCH]`, car
`COMPUTE_REQUIRED` n'est pas 8 hex chars. Un mismatch en aval signifie que la
FEAT a changé après la génération des US : le Tech Lead relance
`/us-generate {n}` (idempotent).

## §4 Sections d'élicitation post-`/feat-deepen` (STEP 4)

**À lire si** la FEAT contient `## Pre-mortem`, `## Red Team`,
`## Edge Cases`, `## Risks` ou `## Stakeholder Mapping`.

- `## Pre-mortem` (FAIL-N) : chaque échec anticipé → au moins 1 AC de
  mitigation ou test négatif.
- `## Red Team` : chaque vecteur d'attaque → une AC sécurité (auth,
  validation, rate limit…).
- `## Edge Cases` (EDGE-N) : chaque edge case → AC d'une US, ou listé en
  `## Out of Scope`.
- `## Risks` (RISK-N) : informatif ; mapping US ↔ RISK dans le frontmatter
  `Mitigates:` des US concernées.
- `## Stakeholder Mapping` (STK-N) : informatif ; aide à trancher les conflits
  d'acteurs.

AC dérivée suggérée : préfixe `AC-{N}: [from FAIL-{X}]` ou
`[from EDGE-{X}]` pour la traçabilité (correction du « cargo-cult elicitor »,
audit §6.11).

## §5 Bypass `--allow-large-feat` (STEP 5)

**À lire si** `SDD_ALLOW_LARGE_FEAT=1` ou si `/us-generate` reçoit
`--allow-large-feat`.

- Env var `SDD_ALLOW_LARGE_FEAT=1` pour ce run uniquement ;
  `UsGranularityHardCap` ignoré (cap effectif = 999).
- 1 ligne d'audit par usage dans `workspace/.sys/.audit/force-bypass.log`.
- Réservé aux FEATs métier légitimement très larges (catalogue produit ≥ 8
  flux distincts, dashboard multi-vue…) ; sinon préférer un split de FEAT.

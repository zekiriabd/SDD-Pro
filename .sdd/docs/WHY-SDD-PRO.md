# Pourquoi SDD Pro ? — Argumentaire CTO / DSI

> Document de présentation, version v7.1.2-dev. Il s'adresse aux Tech Leads, CTO et
> DSI qui doivent décider comment industrialiser le développement assisté par IA
> dans leur organisation. Tous les chiffres cités se recomptent dans le dépôt.

---

## 1. Le problème que SDD Pro résout

Un assistant de code part du code et essaie de remonter vers l'intention. Sur un
projet d'entreprise, cela produit des effets bien connus :

- la spécification reste implicite, dans un prompt ni versionné ni auditable ;
- l'écart entre l'intention métier et le code livré grandit sans que personne ne le voie ;
- rien ne garantit que chaque critère d'acceptation est couvert ;
- quand l'IA sort de son périmètre, il n'en reste aucune trace.

**SDD Pro impose la trajectoire inverse** : FEAT (besoin métier) → User Stories →
plans → code, chaque étape produisant un artefact versionné et chaque passage étant
contrôlé par un script déterministe (Python, 0 token LLM). Tout écart est qualifié
par une classe d'erreur, dans une taxonomie de **204 classes** `[CLASS]`.

---

## 2. Six atouts de SDD Pro

### 2.1 Des gates déterministes qui peuvent refuser de livrer

| Gate | Ce qu'elle garantit |
|---|---|
| **Readiness Gate** (`/feat-validate`) | Avant tout code : identifiants, stacks, maquettes et couverture des critères d'acceptation vérifiés. GO / NO-GO bloquant. |
| **API Gate** | Le frontend ne démarre que lorsque le contrat d'API du backend est vérifié. |
| **Seuil de couverture** (`CoverageMin`, 80 % par défaut) | Mesuré par script ; en dessous, verdict 🔴. |
| **Acceptance Gate** | Tests, lint, build et E2E contrôlés après la QA. |
| **Plafond de coût** (`MaxCostPerRun`, 50 $ par défaut) | Arrêt net de l'exécution au-delà du budget. |
| **Anti-contournement** | Les tentatives de forçage (variables d'environnement, cumul de dérogations) sont bloquées et journalisées. |
| **Gate de livraison** | `[DONE]` impossible sans preuves de readiness, build, tests, couverture et conformité, signées HMAC et rejouées si les sources ont changé. |

**Conséquence** : SDD Pro sait **refuser de livrer** quand la qualité n'est pas
atteinte, et il le dit avec une cause précise.

**88 scripts déterministes** et **24 hooks** portent ces contrôles. Ils ne
dépendent pas du jugement d'un LLM et ne consomment aucun token.

### 2.2 Des stacks maîtrisées (50 catalogues lisibles par machine)

Chaque stack dispose d'un fichier `{stack-id}.libs.json` qui déclare :

- des versions LTS figées (ni pré-version, ni version à support court, ni CVE connue) ;
- les bibliothèques de base, installées par l'architecte, et celles qui ne sont
  ajoutées qu'à la demande d'une capacité ;
- les plugins de build et le manifeste.

**Conséquence** : un projet généré par SDD Pro n'embarque pas une bibliothèque
choisie au hasard par le LLM. Le catalogue compte **56 fiches de stack** (28 🟢
validées, 28 🟡 expérimentales) et **13 combinaisons** sous engagement de service ;
hors de ces combinaisons, le hook `preflight_stack_combo` prévient, et toute
dérogation est tracée.

### 2.3 Une taxonomie d'erreurs structurée (204 classes `[CLASS]`)

Chaque erreur du pipeline porte un préfixe canonique (`[BUILD_CORRECTIBLE]`,
`[QA_COVERAGE_GAP]`, `[SEC_SQL_INJECTION]`, `[FILE_OWNERSHIP_NESTED]`…). Cela permet :

- une décision mécanique dans la boucle de build (itérer ou s'arrêter net) ;
- des tableaux de bord par cause racine ;
- des post-mortems comparables d'un projet à l'autre ;
- un rapprochement direct avec les référentiels de sécurité (OWASP, CWE).

### 2.4 Un cycle de développement complet, rôle par rôle

| Phase | Porteur dans SDD Pro |
|---|---|
| Découverte, élicitation | agent `elicitor` (15 techniques d'élicitation) |
| Découpage en User Stories | agent `po` |
| Architecture, constitution, scaffolding base de données | agents `arch` et `constitutioner` |
| Code backend et frontend, périmètres isolés | agents `dev-backend` et `dev-frontend`, matrice de propriété des fichiers |
| Tests, couverture, lint | agent `qa` |
| Conformité à la spécification, critère par critère | `spec-compliance-reviewer` (revue de premier temps) |
| Revue de code, de sécurité (OWASP) et d'architecture | `code-reviewer`, `security-reviewer`, `arch-reviewer` (second temps) |
| Contre-revue adversariale, **active par défaut** | `adversarial-reviewer` |
| Documentation métier vulgarisée | `specbook-writer` |

### 2.5 Une auditabilité industrielle, visible jusque dans l'IDE

- **`console.db` (SQLite)** : chaque exécution trace tokens, coût, gates et verdicts.
- **Barre d'état IDE** : phase courante, coût cumulé et tokens en temps réel
  (format `SDD F2:ARCH 💰$3.2 🔢18K`).
- **16 ADR versionnés** documentent les décisions structurantes.
- **49 invariants déclarés** (22 livraison + 27 reverse), chacun relié au code qui le
  fait respecter ; un test échoue si ce code disparaît.
- **Un `run_id` par exécution**, pour la reproductibilité.
- **`workspace/.sys/.audit/`** : piste d'audit des dérogations et des blocages.

### 2.6 Le reverse engineering : partir de l'existant

SDD Pro sait aussi partir de ce que l'organisation possède déjà, et c'est souvent là
que se trouve le budget réel d'une DSI.

| Capacité | Ce que fait SDD Pro |
|---|---|
| Base de données → spécifications | Procédures, fonctions, vues, triggers et packages deviennent chacun une User Story ; tables, contraintes, jobs et séquences sont introspectés. |
| Code legacy → FEATs | Escalier analyse technique → User Stories → FEAT, avec analyse de l'écart de paradigme et scénarios de parité. |
| Lecture seule garantie | Seules des requêtes de catalogue sont émises (`readonly_guard`). |
| Traçabilité `fichier:ligne` | Chaque élément pointe vers sa preuve, vérifiée sur disque. |
| Gate de confiance | La REVERSE-GATE bloque toute FEAT de confiance insuffisante avant réutilisation. |

**Argument DSI.** Une base de production porte des années de règles métier que plus
personne ne sait énoncer. SDD Pro les restitue sous forme de spécifications lisibles
par un PO, **sans jamais écrire dans la base** : l'interdit est porté par la classe
bloquante `[DB_STRUCTURE_CHANGE_FORBIDDEN]` et l'invariant `reverse-db-readonly`, et
le mot de passe n'est ni journalisé ni persisté.

**Argument économique.** Un routeur déterministe classe chaque objet SQL avant tout
appel LLM : les objets réellement simples (CRUD sans branche ni appel) produisent
leur User Story **mécaniquement, à coût nul**, soit 70 à 80 % d'un patrimoine
typique. Le budget LLM va uniquement là où il y a de la logique métier.

**Argument de rigueur.** Une phase 0 obligatoire (`/sdd-db-context`) construit une
compréhension globale et versionnée de la base avant tout découpage. Elle sépare
**structurellement** les faits, qui peuvent devenir des critères d'acceptation, des
hypothèses de l'architecte, qui ne le peuvent jamais. L'analyse est ensuite ordonnée
**par vagues** : tout objet appelé est analysé avant son appelant.
Détail : `@.sdd/docs/reverse-engineering-workflow.md`.

> ⚠️ **Réserve annoncée** : la phase 0 et l'ordonnancement par vagues sont validés
> hors ligne, sur corpus synthétiques ; les seuils seront recalibrés après le premier
> run contre une base de production réelle. SQL Server et PostgreSQL sont validés en
> conditions réelles ; Oracle et MySQL/MariaDB sont validés sur scaffold.

---

## 3. SDD Pro en un coup d'œil

| Critère | SDD Pro |
|---|---|
| Méthode | Cycle complet piloté par la spécification : FEAT → US → plans → code → revue → livraison |
| Agents | **29** : 13 pour la livraison (dont 5 relecteurs) et 16 pour le reverse engineering |
| Harness | Claude Code (référence, pipeline complet validé) ; façades générées pour OpenAI Codex, Gemini CLI et Antigravity (orchestration des sous-agents en cours) |
| Providers de modèles | 4 décrits : Anthropic, OpenAI, Google, Moonshot |
| Stacks | **56 fiches** (28 🟢 + 28 🟡), 13 combinaisons sous engagement |
| Contrôles déterministes | **88 scripts + 24 hooks** |
| Taxonomie d'erreurs | **204 classes** |
| Tests du framework | **3 856** tests automatisés |
| Reprise | `--resume` repart de l'état réel du projet |
| Plafond de coût | par exécution et pour la boucle de build |
| Piste d'audit | `console.db` (SQLite) + `workspace/.sys/.audit/` |
| Conformité | `COMPLIANCE.md` (RGPD, résidence des données, sécurité) |
| Hébergement | Local : le workspace reste sur vos postes |
| Licence | Apache 2.0 |
| Coût observé par FEAT | 15 à 30 $ selon la taille (mesures internes) |

---

## 4. Quand choisir SDD Pro

### SDD Pro est fait pour vous si :

- ✅ vous livrez des fonctionnalités **complètes** (backend, frontend, base de
  données, tests), et pas seulement des extraits de code ;
- ✅ vous avez besoin d'une **traçabilité auditable** (conformité, post-mortem,
  reproductibilité) ;
- ✅ vous travaillez avec **.NET, Kotlin/Java, Node ou Python** côté backend, et
  React, Vue, Angular ou Blazor côté frontend ;
- ✅ vous préférez des **gates qui bloquent** à une vitesse brute sans garde-fou ;
- ✅ vous voulez **suivre la phase et le coût en temps réel** sans quitter l'IDE ;
- ✅ vous avez un **patrimoine existant** (base de données, application legacy) à
  remettre sous spécification.

### SDD Pro n'est pas le meilleur choix si :

- vous cherchez un assistant de **pair-programming** ponctuel, sans pipeline ni
  spécification ;
- votre code cible est dans un langage pas encore couvert (Go, Rust, PHP, Ruby :
  prévus dans la feuille de route) ;
- votre priorité est l'exploration créative libre plutôt que la discipline de
  livraison : SDD Pro assume ce choix de rigueur.

---

## 5. Réponses aux objections courantes

### O1 — « Un bon fichier d'instructions pour l'IA ne suffit-il pas ? »
Un fichier d'instructions ne **bloque rien** : le LLM peut l'ignorer sans bruit.
SDD Pro ajoute des hooks qui interrompent l'exécution dès que le LLM dérive
(propriété des fichiers, bibliothèques non cataloguées, plafond de coût…). C'est
toute la différence entre une discipline **conseillée** et une discipline **imposée**.

### O2 — « Et la dépendance à un seul outil ? »
La logique du pipeline vit dans une couche neutre (`.sdd/`), compilée en façades par
harness : Claude Code est la référence, et des façades sont générées pour OpenAI
Codex, Gemini CLI et Antigravity. Quatre providers de modèles sont décrits
(`.sdd/providers/`). Surtout, le socle de valeur (88 scripts, 50 catalogues de stack,
taxonomie `[CLASS]`, 49 invariants) est du Python et du Markdown : **portable,
lisible, sans runtime propriétaire**.

### O3 — « On peut tout faire avec un bon prompt. »
L'expérience montre le contraire : un post-mortem interne (cf.
`library-and-stack.md §B.7`) documente 5 bugs d'exécution (CORS, templates stricts
sur les valeurs nulles, conversion de type des champs numériques…) qu'**une règle
écrite sur disque et vérifiée** prévient durablement. Un prompt ne survit pas au run
suivant.

### O4 — « Quel est le retour sur investissement mesuré ? »
Lors d'un PoC interne (combo C2, Kotlin + React), environ **3 heures de pilotage ont
livré 2 User Stories** estimées à **2 jours de travail manuel**, soit un gain de
l'ordre de **5 à 8 fois**, pour un coût observé de **22 $**. La variance du ROI sera
précisée par des mesures complémentaires (cf. `poc-roi-methodology.md`).

---

## 6. À qui s'adresse SDD Pro

1. **Tech Leads .NET, Java/Kotlin, Node, Python** qui veulent produire des
   fonctionnalités complètes et auditables.
2. **Directeurs de projet et DSI** qui ont besoin d'une traçabilité prête pour la
   conformité (cf. `COMPLIANCE.md`).
3. **Équipes orientées qualité** (TDD, revue de sécurité, OWASP) qui placent la
   fiabilité de la livraison avant la vitesse brute.
4. **Organisations avec un patrimoine existant** à documenter ou à moderniser.

---

## 7. Liens

- `@.sdd/docs/getting-started.md` — démarrage en 30 minutes
- `@.sdd/docs/validated-combos.md` — combinaisons sous engagement
- `@.sdd/docs/COMPLIANCE.md` — RGPD, sécurité, piste d'audit
- `@.sdd/docs/SLA.md` — engagements de service par combinaison
- `@.sdd/docs/KNOWN-LIMITATIONS.md` — ce que SDD Pro ne fait pas
- `@.sdd/docs/poc-roi-methodology.md` — méthode de validation d'une combinaison

---

*Document maintenu à chaque version majeure. Référencé depuis README.md.*

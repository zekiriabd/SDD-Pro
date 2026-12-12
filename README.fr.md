# SDD Pro — Le développement piloté par la spécification, industrialisé

**Du besoin métier au code livré, sans rien laisser au hasard : chaque ligne de code
remonte à une spécification validée, et rien n'est livré sans preuve.**

> 🌍 [English](README.md) · 🇫🇷 Français · 🇸🇦 [العربية](README.ar.md)
> Version **v7.1.2-dev** — [CHANGELOG](.sdd/docs/CHANGELOG.md) · [Politique de versions](.sdd/docs/VERSIONING.md)

---

## 🎬 Voir SDD Pro en action

| Langue | Vidéo |
|---|---|
| 🇫🇷 Français | [▶ Présentation de SDD Pro](https://www.youtube.com/watch?v=35Ugyr7sqY8&list=PLRBNX51aep04&index=16) |
| 🇬🇧 English | [▶ SDD Pro walkthrough](https://www.youtube.com/watch?v=UDji3-kZDz0&list=PLRBNX51aep04&index=15) |
| 🇸🇦 العربية | [▶ عرض SDD Pro](https://www.youtube.com/watch?v=TeQDdhZJVPk&list=PLRBNX51aep04&index=1) |

---

## En 30 secondes

Un assistant de code seul part du code et devine l'intention. **SDD Pro fait
l'inverse** : il part de la spécification et verrouille chaque étape par des
contrôles automatiques, exécutés par des scripts et non par le jugement d'un LLM.

```
FEAT — le besoin métier, versionné avec le code
  └─ User Stories — identifiants stables, critères d'acceptation traçables
       └─ Plans techniques — fichiers, couches, contrats d'API
            └─ Code — backend d'abord → API Gate → frontend
                 └─ Tests + revue en deux temps + contre-revue adversariale
                      └─ Livraison autorisée uniquement sur preuves signées
```

| Le risque habituel | La réponse de SDD Pro |
|---|---|
| La spécification vit dans un prompt, puis s'oublie | Elle vit dans un fichier versionné avec le code, et chaque artefact y remonte |
| L'IA « improvise » hors de son périmètre | Matrice de propriété des fichiers : toute écriture hors périmètre est **bloquée** |
| Le frontend appelle une API qui n'existe pas | **API Gate** : le frontend ne démarre qu'une fois le contrat backend vérifié |
| La couverture de tests est déclarative | `CoverageMin` (80 % par défaut) mesuré par script : en dessous, c'est 🔴 |
| « Les tests passent », sur parole | Build, tests et couverture **ré-exécutés** et enregistrés comme preuves signées (HMAC) |
| La facture LLM se découvre après coup | Plafond de coût par exécution (`MaxCostPerRun`, 50 $ par défaut) : arrêt net |
| Le code existant est une boîte noire | Reverse engineering du code legacy **et** de la base de données, en lecture seule |

---

## Ce qui fait la force de SDD Pro

### 1. Une chaîne de traçabilité complète
Chaque décision vit dans un fichier `.md` versionné : FEAT, User Story, plan, ADR.
Aucun état caché dans la mémoire du LLM. Un critère d'acceptation se suit jusqu'au
code et au test qui le couvrent, et une reprise après interruption (`--resume`)
repart de l'état réel du projet.

### 2. Des portes déterministes, pas des promesses
Les étapes critiques sont tenues par du code, pas par un prompt :

- **Readiness Gate** (`/feat-validate`) : avant tout code, un contrôle déterministe et
  gratuit en tokens vérifie identifiants, stacks, maquettes et couverture des
  critères d'acceptation. Verdict GO / NO-GO bloquant.
- **API Gate** : entre backend et frontend, le contrat d'API est testé.
- **Boucle de build** bornée (3 itérations par défaut, avec un plafond de coût dédié).
- **Gate de livraison** : `/sdd-full` ne peut annoncer « livré » que si readiness,
  build, tests, couverture et conformité à la spécification sont **prouvés**. Chaque
  preuve est signée avec une clé locale hors dépôt, et une preuve périmée (sources
  modifiées depuis) est rejouée. Détail : [delivery-gates.md](.sdd/docs/delivery-gates.md).

### 3. Une équipe d'agents spécialisés, chacun dans son couloir
**13 agents** couvrent le cycle de livraison : élicitation, Product Owner, architecte,
constitution du projet, développeurs backend et frontend, QA, rédacteur du
spec-book, et **5 relecteurs** (conformité à la spec, code, sécurité, architecture,
adversarial). La revue se fait en **deux temps** : la conformité à la spécification
d'abord, puis la qualité du code, la sécurité et l'architecture. Une **contre-revue
adversariale**, active par défaut, cherche ensuite activement à casser le résultat.

### 4. Des protections actives à chaque appel d'outil
**24 hooks** surveillent l'exécution en temps réel : ordre des phases, propriété des
fichiers, tests écrits avant le code (TDD), confinement des relecteurs, accès aux
secrets, détection de secrets avant écriture, tentatives de contournement par
variables d'environnement, budget de contexte, plafond de coût, combinaisons de
stacks non validées, protection du framework lui-même.
Détail : [hooks-and-protections.md](.sdd/docs/hooks-and-protections.md).

### 5. Un coût maîtrisé et mesuré
- Plafond par exécution et plafond dédié à la boucle de build.
- **88 scripts déterministes** prennent en charge ce qui n'a pas besoin d'un LLM
  (validation, planification, preuves, inventaires) : zéro token.
- Télémétrie centralisée dans SQLite (`workspace/db/console.db`) : coût, tokens et
  phase par agent, plus une barre d'état dans l'IDE.
- Les agents sont déclarés par niveau de modèle (`fast` / `balanced` / `deep`) et non
  par nom de modèle ; un routeur de complexité optionnel (`ComplexityRouterMode: auto`)
  analyse la FEAT avant le pipeline.

### 6. Le patrimoine existant redevient une spécification
SDD Pro remonte un existant vers des FEATs exploitables par le même pipeline :

- **Base de données** : procédures, fonctions, vues, triggers et packages deviennent
  chacun une User Story. Tables, contraintes, jobs planifiés et séquences sont
  introspectés. Tout se fait **en lecture seule**, garantie par l'architecture : seules
  des requêtes de catalogue sont émises, et le mot de passe n'est jamais journalisé.
  SQL Server et PostgreSQL sont validés en conditions réelles ; Oracle et
  MySQL/MariaDB sont validés sur scaffold.
- **Code legacy** (WebForms, PHP, Delphi, monolithes…) : un escalier en trois marches,
  analyse technique fidèle → User Stories → FEAT, avec la preuve `fichier:ligne` de
  chaque élément, l'analyse de l'écart de paradigme, des scénarios de parité Gherkin
  et une boucle de questions au Tech Lead.
- **70 à 80 % des objets simples** d'une base sont traités mécaniquement, sans aucun
  token. Le LLM n'intervient que là où il y a de la logique métier.
- Une **REVERSE-GATE** n'admet dans le pipeline que les FEATs de confiance suffisante.

Détail : [reverse-engineering-workflow.md](.sdd/docs/reverse-engineering-workflow.md).

### 7. Un large catalogue de stacks, des combinaisons qualifiées
- **56 fiches de stack** : backend, frontend, design systems, QA, authentification,
  patterns d'architecture, fullstack, mobile, desktop. Chacune porte un statut
  explicite, 🟢 validé (28) ou 🟡 expérimental (28).
- **50 catalogues de dépendances** lisibles par machine (`.libs.json` : versions,
  CVE, support LTS).
- **13 combinaisons** de stacks sous engagement de service, dont deux validées de bout
  en bout. Hors de ces combinaisons, le hook `preflight_stack_combo` prévient.

### 8. Multi-harness et multi-provider
La logique du pipeline vit dans une couche neutre (`.sdd/`) compilée en façades par
harness :

| Harness | Statut |
|---|---|
| **Claude Code** | ✅ Référence, pipeline complet validé |
| **OpenAI Codex** | 🟡 Façade générée (commandes, mémoire) — orchestration des sous-agents en cours |
| **Gemini CLI** | 🟡 Façade générée — orchestration des sous-agents en cours |
| **Antigravity** | 🟡 Façade générée (partagée avec Gemini CLI) — orchestration des sous-agents en cours |

Quatre providers de modèles sont décrits (Anthropic, OpenAI, Google, Moonshot), avec
leurs tables de prix pour le plafond de coût.
Guide : [multi-llm-getting-started.md](.sdd/docs/multi-llm-getting-started.md).

---

## 🚀 Démarrage rapide

**Prérequis** : Python ≥ 3.10, un harness installé (Claude Code recommandé), et le
runtime de la stack choisie ([matrice des prérequis](.sdd/docs/prerequisites-matrix.md)).

```bash
python bootstrap.py                   # assistant interactif
python bootstrap.py --combo c1        # combinaison prédéfinie
python bootstrap.py --check-prereqs   # vérifier les prérequis
SDD_APP_NAME=MyApp SDD_COMBO=c1 python bootstrap.py --auto-init   # mode CI
```

Le bootstrap pose quelques questions (nom, stack, base de données,
authentification), génère la configuration du projet `workspace/stack/stack.md`
(local, jamais versionné), crée l'arborescence de travail, installe les dépendances
Python et lance un contrôle de santé final.

| Combo | Composition | Statut |
|---|---|:---:|
| **C1** | .NET Minimal API + React + shadcn + Azure AD + xUnit | 🟢 validée de bout en bout *(recommandée)* |
| **C2** | Kotlin Spring Boot + React + shadcn + Azure AD + JUnit | 🟢 validée de bout en bout |
| **C3 → C13** | Node Express, Python FastAPI, Kotlin, .NET × React, Vue, Angular, Blazor | 🟢 runtime mesuré |

Liste complète : [validated-combos.md](.sdd/docs/validated-combos.md) ·
source machine : [combos.json](.sdd/templates/combos.json).

### Premier cycle

1. Dans le harness : `/feat-generate <Nom>`, puis répondre aux questions d'élicitation.
2. *(Optionnel)* Déposer des maquettes HTML dans `workspace/ui/`.
3. `/sdd-full {n}` lance le pipeline complet, de la FEAT à la livraison.
4. `/sdd-status` donne l'état du pipeline, `/sdd-help` dit quoi faire ensuite.

Un dépôt existant ? `/sdd-discover-stack` détecte sa stack et propose une configuration.

---

## Les commandes principales

| Commande | Rôle |
|---|---|
| `/feat-generate`, `/feat-deepen` | Rédiger et approfondir une FEAT par élicitation guidée |
| `/feat-validate {n}` | Readiness Gate déterministe (GO / NO-GO) |
| `/sdd-full {n}` | Pipeline complet : US → plans → code → QA → revue → livraison |
| `/sdd-poc {n}` | Pipeline minimal pour une preuve de concept |
| `/sdd-review {n}` | Audit consolidé en deux temps, bloquant si 🔴 |
| `/spec-book {n}` | Documentation métier vulgarisée |
| `/sdd-status`, `/sdd-help` | État du pipeline et guidage « et maintenant ? » |
| `/sdd-serve`, `/sdd-kill-server` | Démarrer / arrêter backend, frontend et console |
| `/sdd-reverse-full`, `/sdd-db-context`, `/sdd-db-reverse-full` | Reverse engineering du code et de la base |

Référence complète : [commands-reference.md](.sdd/docs/commands-reference.md).

---

## 🗺️ Schémas

### Pipeline de livraison
![Pipeline de livraison — de la FEAT au code livré](https://i.imgur.com/UkbM1fw.jpeg)

### Reverse engineering du code legacy
![Reverse engineering — du code legacy à la FEAT](https://i.imgur.com/3pzuVfD.jpeg)

### Reverse engineering de la base de données
![Reverse engineering — de la base de données à la FEAT](https://i.imgur.com/tgk0721.jpeg)

---

## 📊 Console de pilotage

Une console web (React + Fastify) lit `console.db` et affiche les indicateurs du
projet : statut par FEAT, audit qualité noté de A à E, vulnérabilités, couverture,
coût, et décisions des gates manuelles. Elle se met à jour en direct.
La console est fournie avec la distribution ; le dossier `workspace/` n'est pas
versionné dans ce dépôt.

---

## 🔍 Des chiffres que vous pouvez recompter

| Élément | Nombre | Pour le vérifier |
|---|---:|---|
| Agents (13 livraison + 16 reverse) | **29** | `ls .sdd/agents` |
| Commandes | **41** | `ls .sdd/commands` |
| Hooks de protection | **24** | `ls .sdd/python/sdd_hooks` |
| Scripts déterministes (0 token) | **88** | `sdd_scripts/` + `sdd_reverse_scripts/` |
| Fiches de stack (28 🟢 + 28 🟡) | **56** | `.sdd/stacks/` |
| Catalogues de dépendances `.libs.json` | **50** | `find .sdd/stacks -name "*.libs.json"` |
| Combinaisons sous engagement | **13** | [combos.json](.sdd/templates/combos.json) |
| Classes d'erreur typées (16 familles) | **204** | [error-classification.md](.sdd/rules/error-classification.md) |
| Invariants déclarés et testés | **49** | `INVARIANTS.yml` + `INVARIANTS.reverse.yml` |
| Tests automatisés | **3 856** | `python -m pytest .sdd/python/tests -q` |

```bash
python .sdd/python/sdd_admin/framework_smoke.py   # contrôle de cohérence du framework
python -m pytest .sdd/python/tests -q             # suite de tests
```

Chaque contrat porteur (revue en deux temps, propriété des fichiers, plafond de coût,
TDD…) est déclaré dans [INVARIANTS.yml](.sdd/INVARIANTS.yml) avec le code qui le fait
respecter. Un test échoue si ce code disparaît.

---

## 📚 Documentation

| Pour… | Documents |
|---|---|
| **Démarrer** | [Premiers pas](.sdd/docs/getting-started.md) · [Quickstart](.sdd/docs/quickstart.md) · [Cookbook](.sdd/docs/cookbook.md) · [Glossaire](.sdd/docs/glossary.md) |
| **Utiliser** | [Commandes](.sdd/docs/commands-reference.md) · [Agents](.sdd/docs/agents-reference.md) · [Configuration](.sdd/docs/configuration-reference.md) · [Dépannage](.sdd/docs/troubleshooting.md) |
| **Décider** | [Pourquoi SDD Pro](.sdd/docs/WHY-SDD-PRO.md) · [Engagements de service](.sdd/docs/SLA.md) · [Conformité](.sdd/docs/COMPLIANCE.md) · [Limites connues](.sdd/docs/KNOWN-LIMITATIONS.md) · [Combinaisons validées](.sdd/docs/validated-combos.md) |
| **Comprendre** | [Architecture](.sdd/docs/architecture.md) · [Workflow](.sdd/docs/workflow.md) · [Gates de livraison](.sdd/docs/delivery-gates.md) · [ADR](.sdd/docs/adrs/) |
| **Le reverse** | [Workflow reverse](.sdd/docs/reverse-engineering-workflow.md) · [Règles](.sdd/rules/reverse-engineering.md) |

Point d'entrée de l'agent : [.claude/CLAUDE.md](.claude/CLAUDE.md) ·
hub de la documentation : [.sdd/docs/README.md](.sdd/docs/README.md).

---

## Transparence

SDD Pro publie ses limites : langages couverts, écarts d'exécution connus, dépendance
au modèle, taille de contexte. Elles sont listées dans
[KNOWN-LIMITATIONS.md](.sdd/docs/KNOWN-LIMITATIONS.md). Le code généré suit la stack
de votre projet ; SDD Pro n'impose aucun runtime applicatif.

---

## 📄 Licence

Apache 2.0 — voir [LICENSE](LICENSE).

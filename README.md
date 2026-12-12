# SDD Pro — Spec-Driven Development, industrialized

**From business need to shipped code, with nothing left to chance: every line of code
traces back to a validated specification, and nothing ships without proof.**

> 🌍 English · 🇫🇷 [Français](README.fr.md) · 🇸🇦 [العربية](README.ar.md)
> Version **v7.1.2-dev** — [CHANGELOG](.sdd/docs/CHANGELOG.md) · [Versioning policy](.sdd/docs/VERSIONING.md)

---

## 🎬 See SDD Pro in action

| Language | Video |
|---|---|
| 🇬🇧 English | [▶ SDD Pro walkthrough](https://www.youtube.com/watch?v=UDji3-kZDz0&list=PLRBNX51aep04&index=15) |
| 🇫🇷 Français | [▶ Présentation de SDD Pro](https://www.youtube.com/watch?v=35Ugyr7sqY8&list=PLRBNX51aep04&index=16) |
| 🇸🇦 العربية | [▶ عرض SDD Pro](https://www.youtube.com/watch?v=TeQDdhZJVPk&list=PLRBNX51aep04&index=1) |

---

## In 30 seconds

A coding assistant on its own starts from code and guesses the intent. **SDD Pro
works the other way round**: it starts from the specification and locks every step
with automated checks run by scripts, not by an LLM's judgment.

```
FEAT — the business need, versioned with the code
  └─ User Stories — stable IDs, traceable acceptance criteria
       └─ Technical plans — files, layers, API contracts
            └─ Code — backend first → API Gate → frontend
                 └─ Tests + two-stage review + adversarial counter-review
                      └─ Delivery allowed only on signed evidence
```

| The usual risk | How SDD Pro answers it |
|---|---|
| The spec lives in a prompt, then gets forgotten | It lives in a file versioned with the code, and every artifact traces back to it |
| The AI "improvises" outside its scope | File ownership matrix: any out-of-scope write is **blocked** |
| The frontend calls an API that does not exist | **API Gate**: the frontend starts only once the backend contract is verified |
| Test coverage is declarative | `CoverageMin` (80% by default) measured by script: below it, 🔴 |
| "Tests pass", on trust | Build, tests and coverage are **re-run** and recorded as signed (HMAC) evidence |
| The LLM bill shows up afterwards | Per-run cost cap (`MaxCostPerRun`, $50 by default): hard stop |
| Existing code is a black box | Reverse engineering of legacy code **and** databases, read-only |

---

## What makes SDD Pro strong

### 1. End-to-end traceability
Every decision lives in a versioned `.md` file: FEAT, User Story, plan, ADR. No state
hidden in the LLM's memory. An acceptance criterion can be followed down to the code
and the test that cover it, and resuming after an interruption (`--resume`) starts
from the project's real state.

### 2. Deterministic gates, not promises
Critical steps are enforced by code, not by a prompt:

- **Readiness Gate** (`/feat-validate`): before any code, a deterministic, zero-token
  check verifies IDs, stacks, mockups and acceptance-criteria coverage. Blocking
  GO / NO-GO verdict.
- **API Gate**: the API contract is tested between backend and frontend.
- Bounded **build loop** (3 iterations by default, with its own cost cap).
- **Delivery gate**: `/sdd-full` can only report "delivered" when readiness, build,
  tests, coverage and spec compliance are **proven**. Each piece of evidence is signed
  with a local key kept outside the repository, and stale evidence (sources changed
  since) is re-run. Details: [delivery-gates.md](.sdd/docs/delivery-gates.md).

### 3. A team of specialized agents, each in its own lane
**13 agents** cover the delivery cycle: elicitation, Product Owner, architect,
project constitution, backend and frontend developers, QA, spec-book writer, and
**5 reviewers** (spec compliance, code, security, architecture, adversarial). Review
happens in **two stages**: spec compliance first, then code quality, security and
architecture. An **adversarial counter-review**, on by default, then actively tries
to break the result.

### 4. Active protection on every tool call
**24 hooks** watch execution in real time: phase order, file ownership, tests written
before code (TDD), reviewer confinement, secret access, secret scanning before writes,
environment-variable bypass attempts, context budget, cost cap, unvalidated stack
combinations, and protection of the framework itself.
Details: [hooks-and-protections.md](.sdd/docs/hooks-and-protections.md).

### 5. Cost under control, and measured
- A per-run cap plus a dedicated cap for the build loop.
- **88 deterministic scripts** handle everything that does not need an LLM
  (validation, planning, evidence, inventories): zero tokens.
- Centralized telemetry in SQLite (`workspace/db/console.db`): cost, tokens and phase
  per agent, plus a status line in the IDE.
- Agents are declared by model tier (`fast` / `balanced` / `deep`), not by model name;
  an optional complexity router (`ComplexityRouterMode: auto`) analyses the FEAT before
  the pipeline runs.

### 6. Your existing assets become a specification again
SDD Pro turns an existing system into FEATs that the same pipeline can consume:

- **Databases**: stored procedures, functions, views, triggers and packages each
  become a User Story. Tables, constraints, scheduled jobs and sequences are
  introspected. Everything is **read-only** by architecture: only catalog queries are
  issued, and the password is never logged. SQL Server and PostgreSQL are validated
  live; Oracle and MySQL/MariaDB are scaffold-validated.
- **Legacy code** (WebForms, PHP, Delphi, monoliths…): a three-step staircase,
  faithful technical analysis → User Stories → FEAT, with `file:line` evidence for
  every item, paradigm-gap analysis, Gherkin parity scenarios and a question loop with
  the Tech Lead.
- **70–80% of the simple objects** in a database are handled mechanically, at zero
  token cost. The LLM is only called where there is business logic.
- A **REVERSE-GATE** only lets FEATs with sufficient confidence into the pipeline.

Details: [reverse-engineering-workflow.md](.sdd/docs/reverse-engineering-workflow.md).

### 7. A broad stack catalog, qualified combinations
- **56 stack sheets**: backend, frontend, design systems, QA, authentication,
  architecture patterns, fullstack, mobile, desktop. Each carries an explicit status,
  🟢 validated (28) or 🟡 experimental (28).
- **50 machine-readable dependency catalogs** (`.libs.json`: versions, CVEs, LTS
  support).
- **13 stack combinations** under service commitment, two of them validated end to
  end. Outside these combinations, the `preflight_stack_combo` hook warns you.

### 8. Multi-harness and multi-provider
The pipeline logic lives in a neutral layer (`.sdd/`) compiled into one facade per
harness:

| Harness | Status |
|---|---|
| **Claude Code** | ✅ Reference, full pipeline validated |
| **OpenAI Codex** | 🟡 Generated facade (commands, memory) — sub-agent orchestration in progress |
| **Gemini CLI** | 🟡 Generated facade — sub-agent orchestration in progress |
| **Antigravity** | 🟡 Generated facade (shared with Gemini CLI) — sub-agent orchestration in progress |

Four model providers are described (Anthropic, OpenAI, Google, Moonshot), with their
price tables for the cost cap.
Guide: [multi-llm-getting-started.md](.sdd/docs/multi-llm-getting-started.md).

---

## 🚀 Quickstart

**Prerequisites**: Python ≥ 3.10, a harness installed (Claude Code recommended), and
the runtime of your chosen stack ([prerequisites matrix](.sdd/docs/prerequisites-matrix.md)).

```bash
python bootstrap.py                   # interactive wizard
python bootstrap.py --combo c1        # predefined combination
python bootstrap.py --check-prereqs   # check prerequisites
SDD_APP_NAME=MyApp SDD_COMBO=c1 python bootstrap.py --auto-init   # CI mode
```

The bootstrap asks a few questions (name, stack, database, authentication),
generates the project configuration `workspace/stack/stack.md` (local, never
versioned), creates the working tree, installs the Python dependencies and runs a
final health check.

| Combo | Composition | Status |
|---|---|:---:|
| **C1** | .NET Minimal API + React + shadcn + Azure AD + xUnit | 🟢 validated end to end *(recommended)* |
| **C2** | Kotlin Spring Boot + React + shadcn + Azure AD + JUnit | 🟢 validated end to end |
| **C3 → C13** | Node Express, Python FastAPI, Kotlin, .NET × React, Vue, Angular, Blazor | 🟢 runtime benchmarked |

Full list: [validated-combos.md](.sdd/docs/validated-combos.md) ·
machine source: [combos.json](.sdd/templates/combos.json).

### First cycle

1. In the harness: `/feat-generate <Name>`, then answer the elicitation questions.
2. *(Optional)* Drop HTML mockups into `workspace/ui/`.
3. `/sdd-full {n}` runs the full pipeline, from FEAT to delivery.
4. `/sdd-status` shows the pipeline state, `/sdd-help` tells you what to do next.

Existing repository? `/sdd-discover-stack` detects its stack and proposes a configuration.

---

## Main commands

| Command | Purpose |
|---|---|
| `/feat-generate`, `/feat-deepen` | Write and deepen a FEAT through guided elicitation |
| `/feat-validate {n}` | Deterministic Readiness Gate (GO / NO-GO) |
| `/sdd-full {n}` | Full pipeline: US → plans → code → QA → review → delivery |
| `/sdd-poc {n}` | Minimal pipeline for a proof of concept |
| `/sdd-review {n}` | Consolidated two-stage audit, blocking on 🔴 |
| `/spec-book {n}` | Plain-language business documentation |
| `/sdd-status`, `/sdd-help` | Pipeline state and "what's next" guidance |
| `/sdd-serve`, `/sdd-kill-server` | Start / stop backend, frontend and console |
| `/sdd-reverse-full`, `/sdd-db-context`, `/sdd-db-reverse-full` | Reverse engineering of code and databases |

Full reference: [commands-reference.md](.sdd/docs/commands-reference.md).

---

## 🗺️ Diagrams

### Delivery pipeline
![Delivery pipeline — from FEAT to shipped code](https://i.imgur.com/UkbM1fw.jpeg)

### Legacy code reverse engineering
![Reverse engineering — from legacy code to FEAT](https://i.imgur.com/3pzuVfD.jpeg)

### Database reverse engineering
![Reverse engineering — from database to FEAT](https://i.imgur.com/tgk0721.jpeg)

---

## 📊 Control console

A web console (React + Fastify) reads `console.db` and shows the project's
indicators: status per FEAT, quality audit rated A to E, vulnerabilities, coverage,
cost, and manual gate decisions. It updates live.
The console ships with the distribution; the `workspace/` folder is not versioned in
this repository.

---

## 🔍 Numbers you can recount

| Item | Count | How to check |
|---|---:|---|
| Agents (13 delivery + 16 reverse) | **29** | `ls .sdd/agents` |
| Commands | **41** | `ls .sdd/commands` |
| Protection hooks | **24** | `ls .sdd/python/sdd_hooks` |
| Deterministic scripts (0 token) | **88** | `sdd_scripts/` + `sdd_reverse_scripts/` |
| Stack sheets (28 🟢 + 28 🟡) | **56** | `.sdd/stacks/` |
| `.libs.json` dependency catalogs | **50** | `find .sdd/stacks -name "*.libs.json"` |
| Combinations under commitment | **13** | [combos.json](.sdd/templates/combos.json) |
| Typed error classes (16 families) | **204** | [error-classification.md](.sdd/rules/error-classification.md) |
| Declared and tested invariants | **49** | `INVARIANTS.yml` + `INVARIANTS.reverse.yml` |
| Automated tests | **3,856** | `python -m pytest .sdd/python/tests -q` |

```bash
python .sdd/python/sdd_admin/framework_smoke.py   # framework consistency check
python -m pytest .sdd/python/tests -q             # test suite
```

Every load-bearing contract (two-stage review, file ownership, cost cap, TDD…) is
declared in [INVARIANTS.yml](.sdd/INVARIANTS.yml) together with the code that
enforces it. A test fails if that code disappears.

---

## 📚 Documentation

| To… | Documents |
|---|---|
| **Get started** | [Getting started](.sdd/docs/getting-started.en.md) · [Quickstart](.sdd/docs/quickstart.md) · [Cookbook](.sdd/docs/cookbook.md) · [Glossary](.sdd/docs/glossary.md) |
| **Use it** | [Commands](.sdd/docs/commands-reference.md) · [Agents](.sdd/docs/agents-reference.md) · [Configuration](.sdd/docs/configuration-reference.md) · [Troubleshooting](.sdd/docs/troubleshooting.md) |
| **Decide** | [Why SDD Pro (FR)](.sdd/docs/WHY-SDD-PRO.md) · [Service commitments](.sdd/docs/SLA.md) · [Compliance](.sdd/docs/COMPLIANCE.md) · [Known limitations](.sdd/docs/KNOWN-LIMITATIONS.md) · [Validated combinations](.sdd/docs/validated-combos.md) |
| **Understand** | [Architecture](.sdd/docs/architecture.md) · [Workflow](.sdd/docs/workflow.md) · [Delivery gates](.sdd/docs/delivery-gates.md) · [ADRs](.sdd/docs/adrs/) |
| **Reverse engineering** | [Reverse workflow](.sdd/docs/reverse-engineering-workflow.md) · [Rules](.sdd/rules/reverse-engineering.md) |

Most detailed documents are written in French. Agent entry point:
[.claude/CLAUDE.md](.claude/CLAUDE.md) · documentation hub:
[.sdd/docs/README.en.md](.sdd/docs/README.en.md).

---

## Transparency

SDD Pro publishes its limits: supported languages, known runtime gaps, model
dependency, context size. They are listed in
[KNOWN-LIMITATIONS.md](.sdd/docs/KNOWN-LIMITATIONS.md). Generated code follows your
project's stack; SDD Pro imposes no application runtime.

---

## 📄 License

Apache 2.0 — see [LICENSE](LICENSE).

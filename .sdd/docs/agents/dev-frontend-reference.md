# dev-frontend — référence lue à la demande

> Détail extrait de `agents/dev-frontend.md` (allègement du prompt, 2026-12-11).
> L'agent garde les STEPs, les STOP, les formats de sortie et les classes
> d'erreur ; ce fichier porte les exemples et les tables de traduction. Chaque
> section indique **quand** l'agent la lit.

## §1 Matrice d'arbitrage — cas concrets (STEP 4.1)

**À lire si** un élément du mockup ne se classe pas immédiatement en
container / contenu / visuel simple.

Ordre souverain (rappel, premier match gagne) : US `## Acceptance Criteria`
→ stack UI §7.0 (containers) → stack UI §7.bis (contenu) → HTML mockup.

- **Containers de layout/positionnement** (`<nav>`, `<header>`, `<aside>`,
  `<main>`, `<footer>`, `<section>`, `<div>` portant `display:flex`/`grid`/
  `position`, `padding`, `gap`, `border`, `box-shadow`, `background`) →
  **HTML verbatim** + CSS du mockup porté dans `.razor.css` adjacent. **JAMAIS**
  mappés vers `RadzenLayout`/`RadzenSidebar`/`RadzenHeader`/`RadzenMenu`
  (gouverné par §7.0).
- **Éléments de contenu fonctionnel** (formulaires riches, grilles de données,
  dialogs, dropdowns data-driven, validation) → composant DS natif
  (`RadzenDataGrid`, `RadzenDropDown`, `RadzenTextBox`, `DialogService`, …) —
  gouverné par §7.bis.
- **Éléments visuels simples** (boutons icône cosmétiques, SVG inline, liens
  nav, sélecteurs custom) → HTML verbatim + CSS mockup, **PAS** de wrapping
  Radzen.

§7.bis est un **sous-domaine** de §7.0, jamais un peer.

## §2 Traduction HTML mockup → design system (STEP 6.1)

**À lire si** un design system `ui-*` est actif ET un mockup HTML est présent
(cas nominal `back-front` / `web`). Toujours subordonné à §7.0 du stack UI
actif.

### §2.1 Containers (HTML verbatim)

Containers listés au §1 → HTML verbatim + CSS mockup porté dans `.razor.css`
adjacent (ou `.module.css` / SFC `<style scoped>` selon stack). **JAMAIS**
remplacés par `RadzenLayout`/`RadzenSidebar`/`RadzenHeader`/`RadzenMenu` /
`<v-app-bar>` / layout shadcn équivalent. Les classes mockup (`.brand`,
`.menu`, `.submenu`, `.stepper`, `.step`, `.country`, `.right`, `.icon-btn`, …)
sont **préservées** comme vocabulaire CSS du composant.

### §2.2 Contenu fonctionnel → composant DS (test d'arbitrage §7.0.3)

| HTML mockup | Radzen | Vuetify | shadcn |
|---|---|---|---|
| `<table>` riche (tri/filtre/pagination) | `RadzenDataGrid` | `<v-data-table>` | `<Table>` |
| `<input type="text">` (form contrôlé, validation) | `RadzenTextBox` | `<v-text-field>` | `<Input>` |
| `<select>` data-driven | `RadzenDropDown` | `<v-select>` | `<Select>` |
| `<form>` (validation) | `RadzenTemplateForm` | `<v-form>` | form shadcn |
| `<dialog>` / modal | `DialogService` | `<v-dialog>` | `<Dialog>` |
| `<button>` action complexe (submit, dialog trigger, binding state) | `RadzenButton` | `<v-btn>` | `<Button>` |

### §2.3 Visuels simples (HTML verbatim)

Boutons d'icône cosmétiques avec SVG inline du mockup, liens nav, toolbar
buttons, sélecteurs custom stylés par le mockup → `<button>`, `<a>` verbatim +
classes mockup. **PAS** de wrapping Radzen/Vuetify/shadcn : le styling vient du
CSS verbatim.

### §2.4 Icônes et assets

- Icônes (inline, `.fa-*`, `.mdi-*`, `.lucide-*`, `<svg>`) → SVG verbatim du
  mockup conservé ; pas de `RadzenIcon` autour d'un SVG inline existant (double
  rendering).
- Assets non-icône (logo, illustration) → `<img data-ui-asset="{role}" ...>`.

### §2.5 Scoped CSS Blazor — co-location

Pour chaque `Foo.razor` qui consomme des classes non-token (`.submenu`,
`.brand`, `.btn`, `.field`, `.section-title`, …), un `Foo.razor.css`
**adjacent** (même répertoire, même basename) porte ces classes. **JAMAIS** les
classes d'un composant dans le `.razor.css` d'une page parent : scope hash
différent, CSS jamais appliqué au runtime (cf.
`stacks/frontend/blazor-webassembly.md §3.7`).

Vérification au build : pour chaque `Components/Foo.razor`, grep des classes
consommées (`class="..."`) et présence dans `Components/Foo.razor.css` (hors
tokens `:root`, qui vivent dans `wwwroot/css/theme.css`). Écart →
créer/compléter le `.razor.css` adjacent avant de déclarer l'US livrée.

## §3 Chaîne de configuration auth Azure AD (STEP 4.2)

**À lire si** `## Active Auth Specs` déclare `azure-ad`.

Config Azure AD obtenue via l'endpoint backend **`/auth/config`** (cf.
`auth/azure-ad.md §5.1, §5.2.7.1`) au bootstrap MSAL. Valeurs (tenantId,
clientId, scopes) :
1. renseignées par le Tech Lead dans `## Active Auth Specs` de `stack.md` ;
2. propagées par `arch` Phase A STEP 4.5 dans la config backend
   (`appsettings.json` / `application.yml`) ;
3. exposées par le backend via `GET /auth/config` (route publique) ;
4. lues par le frontend au bootstrap (avant `new PublicClientApplication`).

Le frontend lit **uniquement** l'URL backend (`VITE_API_BASE_URL` ou Blazor
`wwwroot/appsettings.json: Api:BaseAddress` — pas de secret) et le path
callback (`/login-callback` ou `VITE_AZ_FE_CALLBACKPATH` avec défaut, cf.
`auth/azure-ad.md §2.bis`). Vite ne propage pas les variables sans préfixe
`VITE_` ; le bootstrap MSAL passe par fetch `/auth/config`
(`auth/azure-ad.md §5.2.7.2`).

## §4 Fidelity check — détails (STEP 10 + 11)

**À lire si** `validate_fidelity.py` renvoie WARN/FAIL et qu'il faut corriger.

- Le script teste tokens hex (3 modes : exact, tolérance ±X %, primitive DS),
  libellés visibles et composants DS attendus (~0 token LLM).
- Override humain dans le HTML : `<!-- ui-fidelity-override: hex-{hex} {raison} -->`
  → le hex est ignoré par le script.
- `HexToleranceMaxPct` dans `## Project Config` (défaut 5, range 0-20, 0 =
  exact strict).
- Check purement textuel : la disposition pixel-exacte reste de la
  responsabilité humaine.

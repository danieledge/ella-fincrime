# UI / UX: the investigation workbench

Status: plan, nothing built. Versions and licences were checked on 2026-12-06 against the npm registry and the
projects' own pages. Anything not verified is marked `[UNVERIFIED]`. Statements labelled **Judgement** are the
author's opinion, not cited fact.

## Contents

1. [Summary of recommendations](#1-summary-of-recommendations)
2. [Design principles for investigator tools](#2-design-principles-for-investigator-tools)
3. [Front-end stack](#3-front-end-stack)
4. [Generative UI: typed view specs](#4-generative-ui-typed-view-specs)
5. [Visual design direction](#5-visual-design-direction)
6. [Information architecture](#6-information-architecture)
7. [Screens](#7-screens)
8. [Cross-cutting behaviours](#8-cross-cutting-behaviours)
9. [Accessibility plan (WCAG 2.2 AA)](#9-accessibility-plan-wcag-22-aa)
10. [Performance budgets](#10-performance-budgets)
11. [State management](#11-state-management)
12. [Offline and air-gapped constraints](#12-offline-and-air-gapped-constraints)
13. [Internationalisation](#13-internationalisation)
14. [Design system, tokens and Storybook](#14-design-system-tokens-and-storybook)
15. [Usability-testing plan](#15-usability-testing-plan)
16. [Risks and open questions](#16-risks-and-open-questions)
17. [Sources](#17-sources)

---

## 1. Summary of recommendations

| Topic | Recommendation |
|---|---|
| Shape of the product | A dockable **investigation workbench**. Chat is one pane among graph, timeline, data explorer, evidence board and recommendation panes. |
| Framework | React 19 + Vite 8 single-page app in TypeScript; TanStack Router, Query, Table and Virtual. No server-side rendering. |
| Components | React Aria Components for behaviour and accessibility, styled with Tailwind v4 and distributed shadcn-style (source copied into the repo). Radix is the fallback for any gap. |
| Graph | Sigma.js 4 + graphology as the single link-analysis renderer. Cytoscape.js is used headlessly for a small number of layouts only if graphology cannot provide them. React Flow is used for the evidence board, not for link analysis. |
| Charts | Apache ECharts 6 (timeline, Sankey, heat map, calendar, order-book charts). |
| Grid and pivot | TanStack Table + TanStack Virtual for all ordinary tables; Perspective (WebAssembly) for pivot and very large result sets; DuckDB-WASM for in-browser ad hoc SQL over Parquet handles. AG Grid Community is not used, because every feature that would justify it is in the paid edition. |
| Map | MapLibre GL JS + deck.gl, with PMTiles base maps served from the platform's own origin. |
| Generative UI | The agent emits **typed view specs**, validated against JSON Schema on the server and again in the browser, and rendered by a fixed component registry. Transport is server-sent events carrying AG-UI event types. The agent never emits HTML, script or component code. |
| Anti-automation-bias | "Evidence before verdict" layout, optional "assess before reveal", confidence shown as bands with reasons, counter-evidence always displayed, disagreement is a first-class action. |
| Read-only | No control in the UI performs an action in a source system. The only outbound paths are copy to clipboard and file export of drafts, both audited and watermarked. |
| Accessibility | WCAG 2.2 level AA as a release gate, with a list-and-table equivalent for every graph and map. |

**Judgement.** The largest UI risk is not technology. It is building a persuasive answer machine that analysts
rubber-stamp. Sections 2 and 7.2 treat that as a design constraint that outranks polish.

---

## 2. Design principles for investigator tools

1. **Evidence first, conclusion second.** Every screen leads with records, flows and relationships. Conclusions sit
   beside or after the evidence and never replace it. A recommendation with no visible evidence does not render.
2. **Every claim is one click from its source.** Each sentence produced by the assistant carries citation chips
   (section 8.1) that open the underlying record, in the form in which it was retrieved, with the query that retrieved it.
3. **Advisory, visibly.** Machine-generated content has its own visual treatment ("machine ink", section 5.3) so it is
   never mistaken for a human decision or a source-system fact. The words "recommendation" and "draft" are used; the
   words "decision", "closed" and "filed" are reserved for what humans did in the source systems.
4. **Read-only is felt in the interface.** There are no assign, close, escalate or submit buttons. Where an analyst
   would expect one, the interface shows what the source system currently says and a "copy for case system" action.
5. **Calibrated confidence.** Confidence is shown as a band with the reasons it is not higher. Abstention
   ("insufficient evidence") is displayed as a normal, respectable outcome.
6. **Disagreement is cheap.** Overriding or correcting the assistant takes fewer keystrokes than accepting it without
   comment. Acceptance requires the analyst to confirm which evidence they reviewed.
7. **Show what was not checked.** Each recommendation lists sources that were unavailable, queries that timed out,
   result sets that were sampled, and indicators that could not be evaluated.
8. **Keyboard first, mouse complete.** Every action is reachable from the command palette and has a shortcut. Nothing
   requires drag-and-drop without a keyboard equivalent (also a WCAG 2.2 requirement, criterion 2.5.7).
9. **Density with calm.** Investigators want many rows and many panes. Density is achieved through typography,
   alignment and restraint, not through small text.
10. **Nothing leaves by accident.** No subject-facing output exists. Exports are drafts, watermarked, logged, and
    restricted by policy. The interface never proposes customer-contact wording (tipping-off safeguard).
11. **State is addressable.** Every view (graph layout, filters, selection, time window) serialises to a URL or a saved
    view so that a reviewer or auditor can see exactly what the analyst saw.
12. **Deterministic engines do the analysis.** Numbers on screen come from DuckDB, graph algorithms or source systems,
    never from text generated by a language model. View specs reference data handles; the model does not type figures
    into charts.

### 2.1 Anti-automation-bias patterns

| Pattern | What the interface does | When it applies |
|---|---|---|
| Assess before reveal | The recommendation pane is collapsed and blurred. The analyst records a provisional view (one of the dispositions plus a one-line reason) before the assistant's view is revealed. Both are stored. | Policy-driven: always in shadow mode and for a configurable sample of alerts (default 10%) in live use; always for trainee roles. |
| Evidence before verdict | The triage workspace orders content: alert facts, then evidence for, then evidence against, then the recommendation. The disposition label is below the fold of the recommendation pane by default. | Always. |
| Two-sided evidence | "Supports suspicion" and "Mitigates suspicion" columns are both always rendered. An empty column shows "none found" with the list of checks performed. | Always. |
| Confidence bands | Three bands (low, moderate, high), each with text reasons and the calibration statistic for that band from the last validation run (for example "in validation, 91% of high-confidence close recommendations matched the final human disposition"). No percentages to one decimal place. | Always. |
| Friction on bulk agreement | No "accept all". Agreement is per alert and requires ticking the evidence items reviewed, or stating "reviewed independently". | Always. |
| Seeded checks | QA can inject known-outcome synthetic alerts into a queue; the interface is identical. Results feed the governance dashboard. | Configurable; firm's decision. |
| Dwell-time and skim signals | Time between reveal and agreement, and whether any evidence was opened, are recorded and reported in aggregate to QA, not shown to the analyst as a score. | Always recorded; reporting subject to the firm's employee-monitoring policy and works-council or legal review (needs professional review). |
| Disagreement prompts | When the analyst disagrees, a short structured form captures why (missing data, wrong reasoning, policy difference, other). | Always. |

**Judgement.** "Assess before reveal" costs analyst time. It should be mandatory in shadow mode and sampled
afterwards; making it universal in live use would erase much of the efficiency benefit and analysts would resent it.

---

## 3. Front-end stack

All bundled libraries must be permissive (shared brief, decision 14). The table records what was checked.

### 3.1 Recommended stack

| Layer | Choice | Version checked | Licence | Notes |
|---|---|---|---|---|
| Language | TypeScript (strict) | - | Apache-2.0 | |
| UI runtime | [React](https://www.npmjs.com/package/react) | 19.3.1 | MIT | |
| Build | [Vite](https://www.npmjs.com/package/vite) | 8.4.1 | MIT | Static bundle served by the API gateway; no Node server in production. |
| Routing | [TanStack Router](https://www.npmjs.com/package/@tanstack/react-router) | 1.171.0 | MIT | Typed search parameters give URL-addressable view state (principle 11). |
| Server state | [TanStack Query](https://www.npmjs.com/package/@tanstack/react-query) | 5.108.6 | MIT | |
| Tables | [TanStack Table](https://www.npmjs.com/package/@tanstack/react-table) + [TanStack Virtual](https://www.npmjs.com/package/@tanstack/react-virtual) | 9.3.1 / 3.14.32 | MIT | Headless; we own the mark-up and therefore the accessibility. |
| Behaviour primitives | [React Aria Components](https://www.npmjs.com/package/react-aria-components) | 1.23.0 | Apache-2.0 | See 3.2. |
| Fallback primitives | [Radix UI](https://www.npmjs.com/package/radix-ui) | 1.8.2 | MIT | |
| Styling | [Tailwind CSS](https://www.npmjs.com/package/tailwindcss) | 4.3.5 | MIT | CSS-variable design tokens. |
| Component distribution | [shadcn](https://www.npmjs.com/package/shadcn) registry model | 4.24.1 | MIT | Components are copied into the repository, not consumed as a black box. |
| Icons | [Lucide](https://www.npmjs.com/package/lucide-react) | 1.88.0 | ISC | Plus a small custom set for entity and indicator types. |
| Link-analysis graph | [Sigma.js](https://www.npmjs.com/package/sigma) + [graphology](https://www.npmjs.com/package/graphology) | 4.0.6 / 0.26.0 | MIT | WebGL; graphology supplies ForceAtlas2, Louvain, shortest path and metrics, all MIT. |
| Charts | [Apache ECharts](https://www.npmjs.com/package/echarts) | 6.1.0 | Apache-2.0 | Sankey, time series, heat map, candlestick, calendar; canvas and SVG renderers; built-in ARIA description and decal patterns. |
| Pivot and large data | [Perspective](https://www.npmjs.com/package/@perspective-dev/client) | 5.11.0 | Apache-2.0 | Now an OpenJS Foundation project under the `@perspective-dev` scope ([OpenJS announcement](https://openjsf.org/blog/perspective-joins-openjs)); the older `@finos/perspective` name stops at 3.8.0. |
| In-browser SQL | [DuckDB-WASM](https://www.npmjs.com/package/@duckdb/duckdb-wasm) | 1.33.x (the `latest` tag is a dev build) | MIT | Pin an exact build and mirror the WASM binaries. |
| Columnar transport | [Apache Arrow JS](https://www.npmjs.com/package/apache-arrow) | 21.2.0 | Apache-2.0 | Arrow IPC from the API to Perspective and DuckDB-WASM. |
| Map | [MapLibre GL JS](https://www.npmjs.com/package/maplibre-gl) + [deck.gl](https://www.npmjs.com/package/deck.gl) | 6.21.0 / 9.4.2 | BSD-3-Clause / MIT | Arc and flow layers from deck.gl. |
| Base map | [PMTiles](https://www.npmjs.com/package/pmtiles) + Protomaps styles | 4.5.0 | BSD-3-Clause | Single-file tile archive; no tile server needed (section 12). |
| Timeline (swim-lane) | [vis-timeline](https://www.npmjs.com/package/vis-timeline) | 8.5.6 | Apache-2.0 OR MIT | Case chronology only; transaction timelines use ECharts. |
| Dockable layout | [Dockview](https://www.npmjs.com/package/dockview) | 8.11.1 | MIT | Tabs, splits, floating groups, pop-out windows, serialisable layouts. |
| Simple splits | [react-resizable-panels](https://www.npmjs.com/package/react-resizable-panels) | 4.27.1 | MIT | For fixed two- or three-pane screens. |
| Command palette | [cmdk](https://www.npmjs.com/package/cmdk) | 1.1.1 | MIT | Last release March 2025; small and stable. Fallback: build on the React Aria combobox. |
| Shortcuts | [tinykeys](https://www.npmjs.com/package/tinykeys) | 4.0.1 | MIT | Chord sequences (`g` then `a`). |
| Evidence board canvas | [React Flow (xyflow)](https://www.npmjs.com/package/@xyflow/react) | 13.0.3 | MIT | Node-and-edge canvas of evidence cards. |
| Notebook editor | [TipTap](https://www.npmjs.com/package/@tiptap/core) core | 3.35.1 | MIT | Open-source core only; no paid "Pro" extensions. |
| Document viewer | [PDF.js](https://www.npmjs.com/package/pdfjs-dist) | 6.5.438 | Apache-2.0 | With our own highlight layer for cited passages. |
| Validation | [Zod](https://www.npmjs.com/package/zod) and [Ajv](https://www.npmjs.com/package/ajv) | 4.6.7 / 8.20.0 | MIT | Ajv validates view specs against the same JSON Schema the server uses. |
| Client state | [Zustand](https://www.npmjs.com/package/zustand) | 5.1.0 | MIT | Section 11. |
| Agent stream types | [@ag-ui/core](https://www.npmjs.com/package/@ag-ui/core) | 1.0.5 | MIT | Event types only; see section 4. |
| i18n | [Lingui](https://www.npmjs.com/package/@lingui/core) | 6.12.0 | MIT | ICU MessageFormat, compile-time extraction. |
| Component workshop | [Storybook](https://www.npmjs.com/package/storybook) | 11.0.2 | MIT | |
| Testing | [Playwright](https://www.npmjs.com/package/@playwright/test), [@axe-core/playwright](https://www.npmjs.com/package/@axe-core/playwright) | 1.65.2 / 4.14.1 | Apache-2.0 / MPL-2.0 | axe is a development dependency only, never shipped. |
| Fonts | Atkinson Hyperlegible Next and Mono; Source Serif 4 | - | SIL OFL 1.1 | Self-hosted (section 5.1). |

### 3.2 Component primitives: React Aria versus Radix versus Base UI

| Option | Version, licence | Strengths | Weaknesses |
|---|---|---|---|
| React Aria Components (Adobe) | 1.23.0, Apache-2.0 | Deepest accessibility engineering of the three: tested with screen readers across platforms, built-in internationalisation (dates, numbers, right-to-left), keyboard drag-and-drop, accessible grid list, table, tree, combobox, date-range and tag-group components that this product needs. | Larger API surface; the default shadcn component set is not built on it, so the starting kit takes more work. |
| Radix UI | 1.8.2, MIT | The base of the standard shadcn kit; huge ecosystem; good dialog, popover and menu primitives. | No table, grid list, tree, date picker or drag-and-drop primitives; those are exactly the hard components for this product. |
| Base UI (MUI and ex-Radix authors) | [`@base-ui/react`](https://www.npmjs.com/package/@base-ui/react) 1.9.0, MIT | Modern API, reached 1.0 during 2026 under the new package name; shadcn can target it. | Youngest; fewer complex data components than React Aria. |

**Recommendation (Judgement).** Use React Aria Components as the behavioural layer because the product's risk
concentrates in complex widgets (virtualised tables, trees, date ranges, keyboard drag-and-drop on the evidence
board), where React Aria is strongest. Keep the shadcn working model: components live in `packages/ui` as source,
styled with Tailwind tokens. Permit Radix for a primitive only when React Aria has no equivalent. Do not mix two
libraries for the same primitive.

### 3.3 Graph library decision

| Library | Version, licence | Renderer | Verdict |
|---|---|---|---|
| Sigma.js + graphology | 4.0.6 / 0.26.0, MIT | WebGL | **Chosen.** Handles tens of thousands of nodes; graphology is a proper graph data structure with algorithms (ForceAtlas2 in a web worker, Louvain communities, shortest paths, centrality), which doubles as the client-side graph model. Note: graphology core last released January 2025; it is stable rather than abandoned, but watch maintenance. |
| Cytoscape.js | [3.35.0](https://www.npmjs.com/package/cytoscape), MIT | Canvas (WebGL mode added in 3.31, still described as preview `[UNVERIFIED]` for current status) | Excellent analysis API and compound nodes (combos). Slower beyond a few thousand elements on canvas. **Use headlessly** for layouts if needed. |
| Cytoscape layout extensions | fcose 2.2.0, cola 2.5.1, dagre 4.1.0, cose-bilkent 4.1.0, klay 3.1.4: all MIT | - | Several are unmaintained (fcose last released January 2023, cola February 2022). **Trap:** `cytoscape-elk` is MIT but depends on [`elkjs`](https://www.npmjs.com/package/elkjs), licensed EPL-2.0 OR GPL-3.0-or-later. EPL-2.0 is weak copyleft; excluded under the permissive-only rule. Use dagre for hierarchical layout. |
| React Flow (xyflow) | 13.0.3, MIT | DOM/SVG | Best for authored diagrams with rich node content. Not suitable for large link analysis. **Chosen for the evidence board.** |
| vis-network | [10.1.5](https://www.npmjs.com/package/vis-network), Apache-2.0 OR MIT | Canvas | Easy, but weaker performance and algorithms. Rejected. |
| AntV G6 | [5.1.1](https://www.npmjs.com/package/@antv/g6), MIT | Canvas/WebGL | Capable, with built-in combos. Documentation and community are primarily Chinese-language; last release May 2026. Reserve option. |
| Reagraph | [4.32.0](https://www.npmjs.com/package/reagraph), Apache-2.0 | WebGL (three.js) | Pleasant React API; smaller community. Rejected for the core, acceptable for prototypes. |
| cosmos.gl | [3.6.1](https://www.npmjs.com/package/@cosmos.gl/graph), MIT | GPU force layout | For 100k+ node overview pictures. **Optional** "network overview" mode in the hunting screen, after v1. |

**Judgement.** One renderer for link analysis keeps interaction consistent. Combos (grouping nodes into a
collapsible container) are not native to Sigma; they are implemented as a graph transformation in graphology
(collapse a community into a meta-node carrying counts and aggregated edges), which is also the correct design for
performance and for the accessible table view.

### 3.4 Charts

| Library | Version, licence | Verdict |
|---|---|---|
| Apache ECharts | 6.1.0, Apache-2.0 | **Chosen.** One library covers Sankey, time series with brush and data zoom, heat map, candlestick and depth charts, calendar and graph. Decal patterns and generated ARIA descriptions support the "never colour alone" rule. |
| Plotly.js | [4.3.1](https://www.npmjs.com/package/plotly.js), MIT | Large bundle; overlapping capability. Rejected. |
| Observable Plot | [0.6.19](https://www.npmjs.com/package/@observablehq/plot), ISC | Elegant for static exploratory plots; limited interaction. Allowed inside notebook cells later. |
| visx | [4.0.0](https://www.npmjs.com/package/@visx/visx), MIT | Low-level; use only for bespoke marks (sparklines in table cells). |
| Vega-Lite | [6.5.0](https://www.npmjs.com/package/vega-lite), BSD-3-Clause | A good declarative grammar and a credible alternative as a view-spec target. Rejected as the primary because Sankey and financial charts are weak and performance on large series is lower. Its grammar informs our spec vocabulary. |
| Highcharts | [13.1.1](https://www.npmjs.com/package/highcharts), commercial | **Licence trap.** Free only for non-commercial use. Excluded. |

### 3.5 Grids and pivot

**Fact.** AG Grid Community is MIT; AG Grid Enterprise is under a commercial licence, per developer, with
watermark and console errors when used without a key. Enterprise-only features include row grouping, aggregation,
pivoting, the server-side row model, master/detail, tool panels and side bar, context menu, range (cell) selection,
enhanced clipboard and Excel export ([AG Grid: Community vs Enterprise](https://www.ag-grid.com/react-data-grid/community-vs-enterprise/)).
The page did not state the position of tree data, set filter or status bar; treat those as Enterprise until checked `[UNVERIFIED]`.

**Judgement.** What investigators ask for (group, pivot, range-select-and-copy) is precisely the paid set. Taking
AG Grid Community therefore buys a large dependency and a constant temptation to add an Enterprise import, which
would break the licence model for every downstream user. Decision:

- **TanStack Table + TanStack Virtual** for every standard table (alert queue, transactions, evidence lists),
  including grouping and aggregation, which TanStack Table provides in the MIT core. Range selection and copy are
  built once in `packages/ui`.
- **Perspective** for pivot tables and for anything above about 100,000 rows. It is a WebAssembly engine with
  streaming Arrow input, pivots, aggregates, filters, computed expressions, and its own virtualised grid and chart
  plug-ins.
- **DuckDB-WASM** for the data explorer's SQL mode and for local joins across result handles, reading Parquet by
  HTTP range request from the platform's own API.
- [Glide Data Grid](https://www.npmjs.com/package/@glideapps/glide-data-grid) (6.0.3, MIT) was considered for
  million-row canvas grids; its last release was February 2024, so it is rejected on maintenance grounds.
- A lint rule and a CI licence check forbid `ag-grid-enterprise`, `highcharts`, `tldraw`, `elkjs` and any `@blocknote/xl-*` package.

### 3.6 Canvas, notebook and document components

| Need | Choice | Rejected and why |
|---|---|---|
| Evidence board | React Flow, MIT. Evidence cards are React components, so citation chips, masking and keyboard behaviour are shared with the rest of the application. | **tldraw 5.x: licence trap.** The npm licence field is "SEE LICENSE IN LICENSE.md"; since SDK 4.0 (September 2025) production use requires a licence key, and the editor stops rendering without one ([tldraw licence key documentation](https://tldraw.dev/sdk-features/license-key), [licence update post](https://tldraw.dev/blog/license-update-for-the-tldraw-sdk)). [Excalidraw](https://www.npmjs.com/package/@excalidraw/excalidraw) (0.18.1, MIT) is permissive but is a free-form sketch tool whose elements are not React components; acceptable as a later "free sketch" layer, not as the board. |
| Notebook and narrative editor | TipTap core, MIT. Custom nodes: citation chip, embedded view spec, token span. | [Lexical](https://www.npmjs.com/package/lexical) (0.54.0, MIT) is a sound alternative, still pre-1.0. [BlockNote](https://www.npmjs.com/package/@blocknote/core) core is MPL-2.0 (usable as a library under the brief), but its [`xl-` packages](https://www.npmjs.com/package/@blocknote/xl-ai) are "GPL-3.0 OR PROPRIETARY": a trap one import away. Rejected to keep the rule simple. |
| PDF and document viewing | PDF.js, Apache-2.0, wrapped in our own viewer with text-layer highlights for cited spans. | `@react-pdf-viewer` has a commercial licence. Excluded. |
| Dockable layout | Dockview, MIT, zero dependencies, actively released. | [FlexLayout](https://www.npmjs.com/package/flexlayout-react) (0.11.2, MIT) is a viable fallback. |

---

## 4. Generative UI: typed view specs

### 4.1 The options

| Approach | What it is | Fit |
|---|---|---|
| [AG-UI](https://docs.ag-ui.com/concepts/events) (`@ag-ui/core` 1.0.5, MIT) | An event protocol between an agent run and a front end. Event families: lifecycle (RunStarted, RunFinished, RunError, StepStarted, StepFinished), text message, tool call, state (StateSnapshot, StateDelta, MessagesSnapshot), activity (ActivitySnapshot, ActivityDelta), reasoning, and Raw/Custom. | **Adopt the event vocabulary** for the stream. It maps well to LangGraph runs, steps, state deltas and interrupts, and saves us inventing one. |
| [CopilotKit](https://www.npmjs.com/package/@copilotkit/react-core) (1.91.0, MIT) | React framework and runtime around AG-UI. | Do not adopt the framework: it centres a copilot chat and brings its own runtime. Borrow ideas. |
| [assistant-ui](https://www.npmjs.com/package/@assistant-ui/react) (0.15.38, MIT) | Headless React chat primitives. | Candidate for the chat pane only; still pre-1.0. Decide in the Phase 0 spike; the chat pane is small enough to own. |
| [Vercel AI SDK](https://www.npmjs.com/package/ai) (7.1.1, Apache-2.0) | TypeScript model and streaming toolkit with UI hooks. | Our orchestration is Python and LangGraph; the SDK's value is mostly on a Node server. Not adopted. |
| A2UI (Google-led; [`@a2ui/react`](https://www.npmjs.com/package/@a2ui/react) 0.17.0, Apache-2.0) | Declarative UI description emitted by agents and rendered from a client catalogue. | Conceptually the same as our view specs but aimed at general widgets (forms, cards). Renderer packages are pre-1.0; specification version status is reported inconsistently in secondary sources `[UNVERIFIED]`. Track; keep our spec envelope convertible. |
| MCP Apps ([`@modelcontextprotocol/ext-apps`](https://www.npmjs.com/package/@modelcontextprotocol/ext-apps) 2.0.4, MIT) and [MCP-UI](https://www.npmjs.com/package/@mcp-ui/client) | An MCP server ships HTML that the host renders in a sandboxed iframe. | **Rejected for this product.** It lets a connector inject interface content, which conflicts with treating all tool output as untrusted and with the PII vault. The MCP bridge strips UI resources. |
| [json-render](https://www.npmjs.com/package/@json-render/core) style (0.23.2, Apache-2.0) | Model outputs JSON constrained to a component catalogue. | Same pattern as ours; pre-1.0. We keep our own thin implementation because the catalogue is domain-specific and safety-critical. |
| Model writes component code or HTML | Open-ended generative UI. | **Rejected.** Unreviewable, an injection path, and not reproducible. |

### 4.2 Recommended design

```mermaid
flowchart LR
  A[Agent node] -->|structured output: view spec with data handles and evidence IDs| V[Server validator]
  V -->|schema valid, handles exist, user may see them| S[SSE stream, AG-UI events]
  V -->|invalid| R[Repair once, else degrade to text + table]
  S --> C[Browser: Ajv validation]
  C --> Reg[Component registry]
  Reg --> W[Workbench pane]
  W -->|fetch rows by handle, authorised and rehydrated| API[UI data API]
```

Rules:

1. **A spec describes a view; it does not carry the data.** It references result handles (`h_…`) and evidence IDs
   (`EV-…`). The browser fetches rows through the UI data API under the user's own authorisation. The model therefore
   cannot fabricate a number in a chart, and the stream can be logged without personal data.
2. **Closed catalogue.** Only spec kinds registered in the component registry render. The catalogue is versioned
   (`specVersion`), and each kind has a JSON Schema published in the repository and used by both server and browser.
3. **Bounded expressiveness.** Encodings refer to fields of the canonical data model. No free-form expressions, no
   URLs, no HTML, no markdown inside spec fields except the designated `caption` (plain text).
4. **Every spec is an artefact.** It is stored in the platform's own store with the run ID, so any past
   recommendation replays with the same views.
5. **Streaming.** A spec is sent as an AG-UI `Custom` event named `view_spec` once complete and validated. Partial
   specs are not rendered; a skeleton placeholder shows from the corresponding step-started event. Narrative text
   streams token by token through text-message events. Human checkpoints (LangGraph interrupts) arrive as a `Custom`
   `interrupt` event and render as a blocking card in the relevant pane.
6. **Graceful degradation.** If a spec fails validation after one repair attempt, the pane shows the underlying
   handle as a plain table with a notice, and the failure is logged as a quality event.
7. **Analyst can always take over.** Every rendered spec has "open in explorer", which loads the same handle into
   the data explorer for manual pivoting.

### 4.3 Spec envelope

```json
{
  "specVersion": "1.0",
  "id": "vs_01JF3M8Q",
  "kind": "timeseries",
  "title": "Daily credits and debits, ACCT_A, 90 days before alert",
  "caption": "Credits rise from day 61; debits follow within 24 hours.",
  "data": { "handle": "h_7c2e", "rowCount": 412, "sampled": false },
  "evidence": ["EV-000231", "EV-000232"],
  "provenance": { "runId": "run_9a1", "node": "flow_analysis", "engine": "duckdb" },
  "a11y": { "summary": "Line chart. Credits average 1.2k per day until day 60, then 9.8k per day." },
  "body": { }
}
```

`a11y.summary` is mandatory and is computed from the data by the deterministic engine where possible, not written
freely by the model.

### 4.4 Catalogue (version 1)

| Kind | Renders as | Key body fields |
|---|---|---|
| `table` | Virtualised table | columns (field, label, format), sort, highlight rules, row evidence mapping |
| `timeseries` | ECharts line/bar with brush | x, y series, group-by, annotations (alert date, account opening), band |
| `sankey` | ECharts Sankey | source field, target field, value, stage depth, minimum-flow threshold |
| `graph` | Sigma view | node handle, edge handle, focus nodes, layout hint, highlight paths, cluster field |
| `map` | MapLibre + deck.gl | location field or country code, arcs (origin, destination, value), jurisdiction risk overlay |
| `comparison` | Side-by-side panel | left and right subject, aligned attribute rows, difference flags |
| `indicator-card` | Indicator result | indicator ID and pack version, status (met, not met, could not evaluate), measured values, threshold, source citation of the indicator |
| `evidence-list` | Grouped evidence | groups (supports, mitigates, context), evidence IDs, one-line relevance |
| `disposition-card` | Recommendation | disposition enum, confidence band, reasons, counter-evidence, gaps, required human checks |
| `distribution` | Histogram or box plot | field, bins, peer-group overlay |
| `chronology` | vis-timeline swim lanes | events handle, lane field |
| `order-ladder` | Order, execution and settlement lifecycle | order handle, event types, price and quantity fields, reference price series |
| `document-excerpt` | PDF or text excerpt with highlight | document evidence ID, page, character span |
| `stat-tiles` | Small figures row | list of label, value handle reference, comparison period |

### 4.5 Examples

Sankey:

```json
{
  "specVersion": "1.0", "id": "vs_01JF3N2A", "kind": "sankey",
  "title": "Flow of funds through ACCT_A, 1 to 14 March",
  "data": { "handle": "h_81aa", "rowCount": 57, "sampled": false },
  "evidence": ["EV-000240"],
  "a11y": { "summary": "Five sources pay ACCT_A 48.2k in total; 94% leaves to two beneficiaries within one day." },
  "body": {
    "source": "counterparty_from", "target": "counterparty_to", "value": "amount_base",
    "stages": ["origin", "subject", "beneficiary"],
    "minFlowShare": 0.01, "valueFormat": "currency"
  }
}
```

Graph:

```json
{
  "specVersion": "1.0", "id": "vs_01JF3N9C", "kind": "graph",
  "title": "Two-hop network of PERSON_001",
  "data": { "nodes": "h_n44", "edges": "h_e44", "nodeCount": 86, "edgeCount": 143, "sampled": false },
  "evidence": ["EV-000251", "EV-000252"],
  "a11y": { "summary": "86 entities. PERSON_001 shares an address with PERSON_007 and a device with ACCT_F." },
  "body": {
    "focus": ["PERSON_001"], "layout": "force",
    "highlightPaths": [ { "nodes": ["PERSON_001", "ADDR_003", "PERSON_007"], "label": "shared address" } ],
    "clusterBy": "community", "edgeWeight": "total_amount_base"
  }
}
```

Disposition card:

```json
{
  "specVersion": "1.0", "id": "vs_01JF3P5D", "kind": "disposition-card",
  "title": "Recommendation for alert ALERT_0193",
  "evidence": ["EV-000231", "EV-000240", "EV-000251", "EV-000263"],
  "body": {
    "disposition": "ESCALATE",
    "confidence": { "band": "moderate", "reasons": ["Source of funds for two credits not available", "KYC record last refreshed 26 months ago"] },
    "supports": [ { "text": "94% of credits left within one day to two new beneficiaries.", "evidence": ["EV-000240"] } ],
    "mitigates": [ { "text": "Declared occupation is consistent with irregular income.", "evidence": ["EV-000263"] } ],
    "gaps": [ { "text": "Adverse-media source unavailable during run.", "kind": "source_unavailable" } ],
    "indicators": [ { "id": "RAPID-MOVEMENT-01", "pack": "core-aml@1.4.0", "status": "met" } ],
    "humanChecks": ["Confirm beneficiaries are not existing known payees in the core banking record."]
  }
}
```

Indicator card:

```json
{
  "specVersion": "1.0", "id": "vs_01JF3Q0E", "kind": "indicator-card",
  "evidence": ["EV-000240"],
  "body": {
    "indicator": { "id": "RAPID-MOVEMENT-01", "pack": "core-aml@1.4.0", "sourceCitation": "indicator pack reference list, item 12" },
    "status": "met",
    "measures": [ { "label": "Share of credits debited within 24h", "value": 0.94, "threshold": 0.8, "format": "percent" } ],
    "window": { "from": "2026-03-01", "to": "2026-03-14" }
  }
}
```

The `table`, `timeseries`, `map`, `comparison` and `evidence-list` kinds follow the same envelope; their schemas
will be authored in `packages/view-specs` during Phase 0.

---

## 5. Visual design direction

**Concept: "the working paper".** Audit and investigation work products are ledgers, annotated statements and
exhibits. The interface borrows that vocabulary: ruled hairlines instead of cards and shadows, tabular figures,
exhibit numbers on evidence, margin notes for annotations, and two "inks" that separate human from machine. It
should feel like a precise instrument, not a consumer chatbot and not a security-operations "war room".

### 5.1 Typography

| Role | Typeface | Why |
|---|---|---|
| Interface and tables | Atkinson Hyperlegible Next (variable, SIL OFL; [Braille Institute](https://www.brailleinstitute.org/freefont/)) | Designed to maximise character distinction (0/O, 1/l/I, 5/S, 8/B). That is a functional requirement when reading account numbers and references, and gives the product a recognisable face. |
| Identifiers, amounts, tokens, code | Atkinson Hyperlegible Mono (SIL OFL) | Tabular alignment; the same disambiguation qualities. |
| Narrative drafts and long reading | Source Serif 4 (SIL OFL; [Adobe Fonts on GitHub](https://github.com/adobe-fonts/source-serif)) | Signals "document for a human reader"; visibly different from interface text. |

Rules: base size 14px in compact density and 15px in comfortable density, never below 12px; line height 1.45 for
prose and 1.25 for tables; amounts right-aligned with tabular figures and a fixed number of decimals per currency;
negative amounts shown with a minus sign and the word or column "debit", not with red alone; all fonts self-hosted
as WOFF2 with Latin, Latin Extended, Greek and Cyrillic subsets `[UNVERIFIED: confirm script coverage of Atkinson
Hyperlegible Next before committing; fall back to Noto Sans for uncovered scripts]`.

### 5.2 Colour system

- **Neutrals carry the interface.** Light theme: warm paper (about `#FAF8F4`) with ink (`#1C1B19`). Dark theme:
  graphite (about `#16181B`) with bone text (`#E8E4DC`). Hairlines at low contrast for structure, with text and
  control boundaries meeting contrast requirements (4.5:1 for text, 3:1 for interface components and graphical objects).
- **One brand accent**, a deep teal, for focus rings, selection and primary actions.
- **Categorical data palette: Okabe-Ito**, the eight-colour set designed for colour-vision deficiency
  ([Okabe and Ito, Color Universal Design](https://jfly.uni-koeln.de/color/)), tuned separately for light and dark
  backgrounds and validated per theme with simulated deuteranopia, protanopia and tritanopia. A maximum of seven
  categories are coloured; the rest fold into "other".
- **Sequential and diverging scales**: single-hue teal ramp for magnitude; blue-to-orange diverging scale for
  deviation from a peer baseline. No red-to-green scale anywhere.
- **Never colour alone** (WCAG 1.4.1): entity types have distinct node shapes and icons; edge types have distinct
  dash patterns; chart series have ECharts decal patterns and direct labels; statuses always have a text label and icon.
- **Severity and disposition are deliberately not traffic lights.** Dispositions are neutral labelled tags with a
  glyph. Colouring "close" green and "escalate" red would nudge analysts and is avoided on purpose.
- Tokens are defined in OKLCH as CSS custom properties; a high-contrast theme and support for the operating system's
  forced-colours mode are part of the definition of done.

### 5.3 Two inks: provenance by appearance

| Ink | Used for | Treatment |
|---|---|---|
| Source ink | Facts retrieved from source systems | Default text colour; an exhibit chip (`EV-…`) is attached. |
| Machine ink | Anything generated by the assistant: summaries, reasoning, recommendations, draft narrative | A left margin rule with a dotted pattern, a small "AI draft" mark at the start of the block, and a slightly tinted background. The pattern, not just the tint, carries the meaning. |
| Human ink | Analyst annotations, notes, overrides, edits to a draft | A solid margin rule in the accent colour with the author's initials and time. |

When an analyst edits machine text in a draft, the edited spans change to human ink, so a reviewer sees at a
glance how much of a narrative was written by a person.

### 5.4 Density, shape and motion

- Two densities: compact (28px rows) and comfortable (36px rows); pointer targets are never smaller than 24 by 24
  CSS pixels (WCAG 2.5.8) through padding and hit-area expansion.
- Square corners (2px radius), 1px rules, no drop shadows except on floating layers.
- Motion is functional only: 120 to 180ms transitions for pane changes, animated layout settling in the graph capped
  at 1.5 seconds, streaming text without typewriter effects. Everything honours `prefers-reduced-motion`; graph
  layouts then compute off-screen and appear in their final position.
- A persistent, quiet status strip at the bottom: environment, data-as-of time, model tier in use (T0, T1 or T2),
  masking state, connector health, and the global "advisory only, read-only" marker.

---

## 6. Information architecture

```mermaid
flowchart TD
  Home[Home: my work] --> Alerts[Alert queue: read-only mirror]
  Home --> Inv[Investigations]
  Home --> Hunt[Hunting]
  Home --> Search[Global search and saved searches]
  Alerts --> Triage[Alert triage workspace]
  Triage --> Explain[Explain this alert]
  Triage --> Rec[Recommendation and feedback]
  Triage --> Inv
  Inv --> WB[Investigation workbench]
  WB --> Graph[Link analysis]
  WB --> Flow[Timeline and flow]
  WB --> Map[Geo map]
  WB --> Explorer[Data explorer and pivot]
  WB --> Orders[Orders, executions, settlements]
  WB --> Entity[Entity profile]
  WB --> Compare[Compare]
  WB --> Board[Evidence board and notebook]
  WB --> Chat[Assistant pane]
  WB --> Narr[Narrative draft and export]
  Hunt --> Packs[Indicator results]
  Hunt --> Inv
  Home --> Gov[Governance dashboards]
  Home --> Admin[Administration]
  Admin --> Conn[Connectors]
  Admin --> Disc[Source discovery: connect, scope, discover, review, activate]
  Admin --> TMK[TM knowledge onboarding: wizard, TM profile review]
  Admin --> Cap[Capability panel]
  WB --> Cap
  Admin --> Mapg[Mappings review]
  Admin --> Ind[Indicator packs]
  Admin --> Models[Model admission]
  Admin --> Pol[Policies]
  Admin --> Audit[Audit viewer]
  Admin --> Kill[Kill switch]
```

Navigation model:

- A narrow left rail with five destinations: Home, Alerts, Investigations, Hunting, Governance. Administration sits
  behind the user menu and is role-gated.
- Objects (alert, investigation, entity) open as routes with stable URLs. Inside an investigation, panes are
  Dockview panels; the layout is saved per user per investigation, with named layout presets ("triage", "network",
  "flows", "write-up").
- The command palette (`Ctrl/Cmd+K`) is the universal entry: jump to an object, run an action, add a pane, ask the assistant.
- Roles see different defaults: level-1 analysts land on the alert queue; investigators on their investigations;
  QA and model-risk staff on governance dashboards; administrators on connector health.

---

## 7. Screens

Wireframes are schematic. `[EV]` marks a citation chip. Machine-ink blocks are marked with `¦` in the margin.

### 7.1 Alert queue (read-only mirror)

Purpose: see alerts that the TM platform has generated and what the assistant has prepared. It mirrors the source;
it does not own status or assignment.

```
+--------------------------------------------------------------------------------------------------+
| Alerts   [Saved view: My team, open v]  [Filter: /]            as of 10:42 from TM platform  (i) |
+----------+---------------------------------------------------------------------------------------+
| FACETS   | Alert      Subject     Scenario           Raised      Source status  Assistant   Conf |
| Scenario | ALERT_0193 PERSON_001 Rapid movement     03-14 09:10 Open (L1)      Ready       Mod  |
|  [x] ... | ALERT_0194 ORG_014    Structuring        03-14 09:22 Open (L1)      Ready       High |
| Segment  | ALERT_0197 PERSON_033 High-risk corridor 03-14 10:02 Open (L1)      Running...  -    |
| Age      | ALERT_0201 ORG_020    Wash-trade pattern 03-14 10:15 Open (L2)      Abstained   -    |
| Assistant| ...                                                                                   |
|  state   +---------------------------------------------------------------------------------------+
| Model    | Preview: ALERT_0194   [Enter: open]  [Space: peek]                                    |
|  tier    | Alert facts from source, 3 lines. Recommendation hidden until opened (policy).        |
+----------+---------------------------------------------------------------------------------------+
| Status: READ-ONLY - statuses shown are those of the TM platform; act there.   T1 model  masked:on|
+--------------------------------------------------------------------------------------------------+
```

- "Source status" is whatever the TM platform or case manager reports, with the sync time. There are no claim,
  assign or close controls. A "open in source system" deep link is offered if the connector declares one.
- The recommendation itself is not shown in the queue by default. Sorting the queue by recommended disposition is a
  policy option that is off by default (**Judgement**: showing "close" in the list invites batch closing).
- "Assistant" column states: not started, running, ready, abstained, failed, withheld (kill switch or policy).
- Faceted filters down the left; saved views; row virtualisation; `j`/`k` to move, `Enter` to open, `Space` to peek.

### 7.2 Alert triage workspace with "explain this alert"

```
+--------------------------------------------------------------------------------------------------+
| ALERT_0193  Rapid movement of funds   Subject: PERSON_001 [masked]      Source: Open (L1) 10:42  |
+------------------------------+------------------------------------+------------------------------+
| 1 ALERT FACTS (source ink)   | 2 EVIDENCE                         | 3 ASSESSMENT                 |
| Scenario: RM-07 v3   [EV-221]| Tabs: Flows | Timeline | Network   | Your provisional view        |
| Trigger: 5 credits, 48.2k,   |       | Records | Documents        | ( ) Escalate                 |
|  94% out < 24h       [EV-240]| +--------------------------------+ | ( ) Recommend close          |
| Window: 01-14 Mar            | |  Sankey: sources > ACCT_A >    | | ( ) Request information      |
| Prior alerts: 2 (closed FP)  | |  beneficiaries                 | | ( ) SAR consideration        |
|                      [EV-229]| +--------------------------------+ | ( ) Not sure yet             |
|------------------------------| Supports suspicion | Mitigates     | Reason: [______________]     |
| EXPLAIN THIS ALERT           | - 94% out in 24h   | - Occupation  | [Reveal assistant view  r]   |
|¦ Why it fired: the scenario  |   [EV-240]         |   consistent  |------------------------------|
|¦ compares credits and debits | - 2 new payees     |   [EV-263]    |¦ (hidden until reveal)       |
|¦ within 24h; threshold 80%,  |   [EV-244]         | - none other  |¦ Confidence: Moderate        |
|¦ observed 94%. [EV-221]      | Not checked: adverse media source  |¦  because ... (2 reasons)    |
|¦ What is unusual vs peers:   |  unavailable (retry)               |¦ Gaps: 1   Human checks: 1   |
|¦ ... [EV-246]                |                                    |¦ Recommendation: ESCALATE    |
+------------------------------+------------------------------------+------------------------------+
| [e] evidence  [g] graph  [t] timeline  [n] note  [c] copy rationale  [.] actions     READ-ONLY   |
+--------------------------------------------------------------------------------------------------+
```

- Column 1 is source facts plus the "explain this alert" panel: which rule or model fired, the threshold and
  observed values, what the scenario is designed to detect, how the subject compares with its peer group, and prior
  alert history. Every sentence carries a chip. If rule logic is not exposed by the TM connector, the panel says so
  rather than guessing.
- Column 2 is evidence, always two-sided, with the "not checked" list.
- Column 3 is assessment. In assess-before-reveal mode the analyst's provisional view comes first; `r` reveals the
  assistant's view. After reveal, the analyst records the outcome in the feedback block (section 7.14).
- "Copy rationale" places a plain-text rationale, with evidence references, on the clipboard for pasting into the
  case manager. The copy is audited; nothing is sent to any system.
- "Promote to investigation" opens the workbench with this alert's evidence pre-loaded.

### 7.3 Investigation workbench (dockable)

```
+--------------------------------------------------------------------------------------------------+
| INV-2026-0042  "PERSON_001 network"  Layout: [Network v]  Evidence: 41   [A ok][B ok][C -][D !2] |
+--------------+--------------------------------------------------+--------------------------------+
| OUTLINE      | [Graph] [Flows] [Explorer] [Map] [Orders]   + pane| [Assistant] [Evidence] [Notes] |
| Subjects     | +----------------------------------------------+ | Q: who else shares ADDR_003?   |
|  PERSON_001  | |                                              | |¦ Two entities share it [EV-251]|
|  ORG_014     | |        (active pane: link analysis)          | |¦ -> view: graph (86 nodes)     |
|  ACCT_A      | |                                              | |¦    [Open in pane] [Pin]       |
| Alerts (2)   | +----------------------------------------------+ |¦ Plan: 1 resolve 2 expand ...  |
| Saved views  | +----------------------+-----------------------+ |¦ Step 2/4 running: traverse    |
| Hypotheses   | | Timeline (linked)    | Selection details     | | [Stop]                         |
|  H1 mule     | |                      | ACCT_F  opened 02-11  | | Ask: [______________________]  |
|  H2 payroll  | +----------------------+-----------------------+ | Suggested: "test H2 payroll"   |
+--------------+--------------------------------------------------+--------------------------------+
| READ-ONLY  data as of 10:42  T1 model  masked:on  connectors 6/7 healthy  run cost: low          |
+--------------------------------------------------------------------------------------------------+
```

- Panes are linked through a shared selection and time window: brushing the timeline filters the graph and map;
  selecting a node filters the explorer. Linking can be switched off per pane.
- The outline holds subjects, linked alerts, saved views and **hypotheses**. Hypotheses are explicit objects with
  supporting and contradicting evidence, which keeps the investigation from becoming a single narrative.
- The assistant pane shows the plan, the running step, tool calls in plain language ("searched transactions for
  ACCT_A, 412 rows"), and view specs as cards that can be opened into a pane or pinned to the evidence board.
  Human checkpoints appear here as blocking cards ("this expansion would retrieve about 40,000 records; narrow or proceed?").
- Pop-out windows support multi-monitor desks; state is synchronised through the same store.
- The four badges at the right of the header are the **connection capability indicator** (section 8.4). In the
  example the case manager is not connected and the TM knowledge source has two limitations.

### 7.4 Entity profile ("360")

```
+--------------------------------------------------------------------------------------------------+
| PERSON_001   Individual   Risk rating (source): High [EV-263]   Resolved from 3 records (i)      |
+---------------------------+----------------------------------------------------------------------+
| IDENTITY (KYC)            | Tabs: Overview | Accounts | Activity | Network | Screening | Alerts   |
| Name: [masked] (reveal)   |       | Documents | Adverse media | History                          |
| DOB: 19XX (generalised)   | Overview:                                                            |
| Nationality: GB           |  Stat tiles: accounts 3 | 90-day turnover 212k | counterparties 41    |
| Occupation: contractor    |  Activity sparkline 24 months, alert markers                         |
| KYC refreshed: 26 months  |  Expected vs observed activity (KYC declared vs actual)   [EV-266]   |
|  ago (stale)      [EV-263]|  Screening: 1 potential PEP match, score 0.71, unresolved [EV-270]   |
| Source records: 3 (view)  |  Entity-resolution confidence and the records merged      [EV-264]   |
+---------------------------+----------------------------------------------------------------------+
```

- The header states how the entity was resolved and from which source records, with a path to see them separately:
  entity resolution is itself evidence and can be wrong.
- "Expected versus observed" compares declared KYC expectations with observed behaviour.
- Screening hits show the match score, the matched fields and the list source; they are never presented as confirmed.
- Stale data is flagged by age relative to policy.

### 7.5 Link-analysis graph

```
+--------------------------------------------------------------------------------------------------+
| Graph  nodes 86 edges 143   Layout [Force v]  Group [Community v]  Edge weight [Amount v]  [List]|
+----+-----------------------------------------------------------------------+---------------------+
| T  |                                                                       | SELECTION           |
| O  |        (o)PERSON_007 ---addr--- [#]ADDR_003 ---addr--- (o)PERSON_001  | ACCT_F              |
| O  |                                                     |                 | Account, opened     |
| L  |                    <>ORG_014 ===pays 31k===> [=]ACCT_A ---> [=]ACCT_F | 02-11      [EV-252] |
| S  |                                                                       | Degree 4            |
|    |   {Community 3: 22 nodes, collapsed}                                  | Expand: [counter-   |
| +  |                                                                       |  parties] [devices] |
| -  |                                                                       |  [addresses] [all]  |
| [] |                                                                       | Paths to: [_____]   |
+----+-----------------------------------------------------------------------+---------------------+
| Time filter: |----[=====03-01 .. 03-14=====]--------|  play >   Legend: (o) person <> org [=] acct|
+--------------------------------------------------------------------------------------------------+
```

| Capability | Behaviour |
|---|---|
| Expand | By relationship type from the selection, with a preview of the count before fetching and a hard cap per expansion (default 200 neighbours, configurable). Large expansions return a summary node ("1,240 counterparties: open as table"). |
| Pivot | Re-centre on any node; switch the relationship lens (payments, shared attributes, corporate ownership and control, order counterparties). |
| Path-finding | Shortest and k-shortest paths between two selections, constrained by relationship type, hop limit and time window; computed server-side for depth, client-side on the loaded graph. Each path becomes an evidence item. |
| Clustering | Louvain communities and connected components; collapse to combos; colour and shape by community with labels. |
| Time filter | Range slider with histogram; play-through animation that respects reduced-motion (steps instead of animation). |
| Combos | Group manually or by attribute (same address, same ultimate owner); collapsed combos show counts and aggregate edges. |
| Layouts | Force (ForceAtlas2 in a worker), hierarchical (ownership trees), radial from focus, circular by community, and manual pinning. Layouts are saved with the view. |
| Styling | Size by degree or value; edge width by amount; shapes by entity type; dashed edges for inferred or resolved links versus solid for transactional ones. |
| Hygiene | Hide leaves, hide low-value edges, merge parallel edges, ghost filtered nodes rather than removing them. |
| Accessible alternative | "List" toggles a synchronised node table, edge table and path list (section 9.3). |
| Provenance | Every node and edge has evidence IDs; an edge with no evidence cannot be drawn. Nodes added by the assistant carry machine ink until the analyst confirms them. |

### 7.6 Transaction timeline and Sankey / flow view

```
+--------------------------------------------------------------------------------------------------+
| Flows  ACCT_A   Window 01-14 Mar   Bucket [day v]   Direction [both v]   Base currency GBP       |
+--------------------------------------------------------------------------------------------------+
|  credits  |        .   .                 ||   ||                                                 |
|  --------- baseline band (peer group) ----------------------------------------------------       |
|  debits   |                               ||   || |                                              |
|            Jan        Feb        Mar  ^alert raised   ^payee added [EV-244]                      |
+-------------------------------------------+------------------------------------------------------+
|  SANKEY                                   |  TRANSACTIONS (linked, 57 rows)                      |
|  ORG_014 ====\                            |  Date   Dir  Counterparty  Amount    Channel  [EV]   |
|  PERSON_019 ==>  ACCT_A  ==> ACCT_F (62%) |  03-02  CR   ORG_014       9,800.00  FPS      EV-240 |
|  3 others ===/           ==> ACCT_K (32%) |  03-02  DR   ACCT_F        9,750.00  FPS      EV-240 |
|                          ==> retained 6%  |  ...                                                 |
+-------------------------------------------+------------------------------------------------------+
```

- The timeline brush drives the Sankey and the table. Annotations mark alert dates, KYC events and analyst notes.
- A peer-group baseline band shows what is normal for the segment; deviations are labelled, not just coloured.
- The Sankey supports multiple stages (origin, intermediaries, beneficiaries), a minimum-flow threshold, and
  "follow the money" stepping forward or backward one hop at a time, with residence time between credit and debit on hover.
- Additional lenses: amount histogram (structuring below thresholds), time-of-day and day-of-week heat map,
  velocity (time between in and out), round-amount share, and counterparty concentration.
- All figures come from DuckDB over the result handle; sampled data is labelled "sample of N" on the chart itself.

### 7.7 Geo map

```
+--------------------------------------------------------------------------------------------------+
| Map  Layer [Flows v]  Overlay [Jurisdiction risk: firm list v]  Aggregate [country v]   [Table]  |
+--------------------------------------------------------------------------------------+-----------+
|                                                                                      | CORRIDORS |
|        GB (o)====================> AE (o)                                            | GB>AE 31k |
|           \\                                                                         |  12 txns  |
|            \\==========> LT (o) ------> TR (o)                                       | GB>LT 14k |
|                                                                                      | LT>TR 13k |
|   [hatched fill = higher-risk jurisdiction per firm list, label shown]               | ...       |
+--------------------------------------------------------------------------------------+-----------+
```

- Layers: money-flow arcs between countries or cities, entity locations (addresses, branches, devices if
  available), and login or card-present locations for fraud cases.
- Jurisdiction-risk overlays come from the **firm's own** lists (FATF lists, sanctions regimes, internal ratings)
  supplied through configuration; the product does not hard-code a risk view. Risk is shown with hatching and labels.
- Precision is governed by data classification: addresses are aggregated to country or region unless the user is
  authorised for precise location; this is enforced by the API, not by map zoom.
- The corridor table on the right is the accessible equivalent and is always available.

### 7.8 Data explorer: pivot, facets, saved searches

```
+--------------------------------------------------------------------------------------------------+
| Explorer  Dataset [transactions (canonical) v]  Mode: (Facets) (Pivot) (SQL)   Rows 412 of 1.2M  |
+--------------+-----------------------------------------------------------------------------------+
| FACETS       | Query: account:ACCT_A AND date:[03-01 TO 03-14]   [Save search] [Add to evidence] |
| Channel      |-----------------------------------------------------------------------------------|
|  FPS    301  | Pivot  rows: counterparty   cols: week   values: sum(amount), count               |
|  SWIFT   12  |               W9        W10       W11      Total                                  |
| Direction    | ORG_014      9,800    21,400        0     31,200                                  |
| Country      | PERSON_019   4,900     4,900    7,200     17,000                                  |
| Amount band  | ...                                                                               |
| Counterparty | [Chart this] [Open as graph] [Compare with...]            sampled: no   limit: 50k|
+--------------+-----------------------------------------------------------------------------------+
```

- Datasets are the canonical entities of the semantic layer, so the same explorer works across connectors.
- Three modes: facets and search (query builder with a typed filter language and autocompletion), pivot
  (Perspective), and SQL (DuckDB-WASM over fetched handles, read-only by construction because it runs in the browser
  on local copies).
- Server-side limits are visible: row caps, sampling notices and the cost of widening a query. Queries to source
  systems always go through the platform's query planner and read-only validators; the explorer cannot send raw
  queries to a source.
- "Add to evidence" snapshots the current result (query, parameters, hash, time) as an evidence item.
- Saved searches are personal or shared within an investigation team; sharing honours need-to-know rules.

### 7.9 Orders, executions and settlements (market-abuse and settlement cases)

```
+--------------------------------------------------------------------------------------------------+
| Orders  Instrument INSTR_22  Account ACCT_T  Day 2026-03-11   [Lifecycle] [Book] [Settlement]    |
+--------------------------------------------------------------------------------------------------+
| price |            x cancel            x cancel                                                  |
|  mid  |~~~~~~~~~~~/\~~~~~~~~~~~~~~~~~~~/\~~~~~~~~~~~~~~~ reference price                         |
|       |   B new ^        B amend ^          S fill v  S fill v                                   |
|       +----09:00--------09:05--------09:10--------09:15--------> time (ms resolution on zoom)    |
+--------------------------------------------------+-----------------------------------------------+
| ORDER LIFECYCLE                                  | INDICATORS (pack market-abuse@0.9)            |
| ORD_881 BUY 50k  new 09:01:02.114                | Order-to-trade ratio 14:1 (peer median 3:1)   |
|   amend 09:03 price +2 | cancel 09:04:59  [EV-301]| Cancel within 5s of opposite fill: 3 [EV-305] |
| ORD_884 SELL 5k new 09:04:58 | fill 09:05:00     | Same beneficial owner both sides: 2  [EV-309] |
+--------------------------------------------------+-----------------------------------------------+
| SETTLEMENT  Trade TRD_412  intended T+1  status FAILED (2 days)  SSI changed 03-10 [EV-320]      |
+--------------------------------------------------------------------------------------------------+
```

- Lifecycle view: each order as a lane with new, amend, cancel, partial fill and fill events against a reference
  price series; zoom to millisecond resolution; opposite-side activity by related accounts overlaid.
- Book view: reconstructed depth around events where the source provides it; otherwise omitted, not approximated.
- Settlement view: trade to instruction to settlement status chain, fails and ageing, changes to standing
  settlement instructions, and third-party payment flags.
- Indicator cards for wash trades, layering and spoofing patterns, marking the close, and cancelled or amended
  order patterns come from the indicator packs and cite their measures.

### 7.10 Side-by-side comparison

```
+--------------------------------------------------------------------------------------------------+
| Compare   [PERSON_001]  vs  [PERSON_007]            Mode: (Attributes) (Activity) (Networks)     |
+----------------------+---------------------------+---------------------------+-------------------+
| Attribute            | PERSON_001                | PERSON_007                | Relation          |
| Address              | ADDR_003          [EV-251]| ADDR_003          [EV-253]| = identical       |
| Device               | DEV_11            [EV-255]| DEV_11            [EV-256]| = identical       |
| Employer             | ORG_014                   | (none recorded)           | ! differs         |
| Account opened       | 2025-11-02                | 2026-02-11                | 101 days apart    |
| Top counterparties   | ORG_014, ACCT_F           | ACCT_F, ACCT_K            | 1 shared          |
+----------------------+---------------------------+---------------------------+-------------------+
```

Compares two or three entities, accounts, alerts, time periods for one subject, or a subject against its peer
group. Activity mode overlays normalised time series; network mode shows shared and exclusive neighbours. The
"relation" column uses symbols and words.

### 7.11 Evidence board and notebook

```
+--------------------------------------------------------------------------------------------------+
| Evidence board  INV-2026-0042      View: (Board) (Notebook) (List)       41 items, 9 on board    |
+--------------------------------------------------------------------------------------------------+
|  +-----------------+        supports         +----------------------+                            |
|  | EV-240 Sankey   |------------------------>| H1: mule account     |<--- contradicts ---+       |
|  | 94% out in 24h  |                         | (hypothesis card)    |                    |       |
|  +-----------------+                         +----------------------+        +-----------+-----+ |
|  +-----------------+   | note (human ink): "ask ops whether payees           | EV-263 KYC      | |
|  | EV-251 graph    |   |  were added via app or branch"  - AB 11:02          | occupation      | |
|  | shared address  |                                                         +-----------------+ |
|  +-----------------+                                                                             |
+--------------------------------------------------------------------------------------------------+
```

- **Board**: a React Flow canvas of evidence cards (live miniature views of their specs), hypothesis cards, notes
  and typed links ("supports", "contradicts", "context"). Keyboard: arrow keys move focus between cards; `m` enters
  move mode with arrow keys; `l` starts a link to the next selected card (WCAG 2.5.7 alternative to dragging).
- **Notebook**: a TipTap document of text blocks, embedded views, and "ask the assistant about this" cells. The
  notebook is the analyst's working record; it is stored in the platform's own store.
- **List**: the evidence ledger for the investigation as a table (ID, type, source, retrieved-at, hash, who added it,
  where it is cited). This is the accessible equivalent of the board.
- **Annotations**: on any view, record or document passage; anchored to the evidence item and, for charts, to a
  data point or range; always human ink; visible to those with access to the investigation.
- Evidence snapshots are immutable. If the source record has changed since capture, the card shows "source changed
  since capture" with a diff on request.

### 7.12 Recommendation panel with evidence chips

```
+------------------------------------------------------------+
| RECOMMENDATION (advisory)                    AI draft  v12 |
|¦ Evidence reviewed: 14 items   Indicators: 3 met, 1 n/a    |
|¦ Supports                         Mitigates                |
|¦ - Rapid pass-through [EV-240]    - Occupation fits [EV-263]|
|¦ - New payees [EV-244]                                     |
|¦ - Shared address with subject of prior SAR consideration  |
|¦   [EV-251][EV-258]                                        |
|¦ Gaps: adverse media unavailable; source of funds unknown  |
|¦ Confidence: MODERATE - would be high if source of funds   |
|¦  for two credits were evidenced                           |
|¦ Suggested disposition: ESCALATE                           |
|¦ Human checks before acting: 1                             |
| [Why? full reasoning trace]  [Challenge this]  [Replay]    |
| Run: model tier T1, prompt pack 3.2, indicator pack 1.4.0  |
+------------------------------------------------------------+
```

- Order is fixed: evidence and gaps first, disposition last.
- "Why?" opens the reasoning and evidence trace: the steps taken, tools called, evidence each step produced and the
  citation-checker result per claim. Claims the checker downgraded are shown struck through with the reason.
- "Challenge this" asks the assistant to argue the opposite disposition from the same evidence (a devil's-advocate
  pass), displayed beside the original.
- "Replay" re-renders the stored run; "re-run" creates a new version and keeps the old one.
- Version, model tier, prompt and indicator-pack versions are always visible for reproducibility.

### 7.13 Narrative draft and export

```
+--------------------------------------------------------------------------------------------------+
| Narrative draft  Template [Internal escalation memo v]   DRAFT - NOT FILED - for human review    |
+----------------------------------------------------+---------------------------------------------+
| (Source Serif, reading width)                      | CHECKS                                      |
|¦ 1. Summary                                        | [ok] every sentence cited (23/23)           |
|¦ Between 1 and 14 March 2026, [PERSON_001]         | [!]  2 sentences edited by human: re-check  |
|¦ received five credits totalling GBP 48,200 [EV-240]| [ok] no customer-contact wording            |
|  and (edited by AB) transferred 94% onward within  | [ok] who/what/when/where/why/how covered    |
|  one day to two beneficiaries added on 2 March.    | [!]  unresolved gap: source of funds        |
|¦ 2. Subjects ...                                   | Names: (tokens) (real - authorised)         |
|¦ 3. Activity ...                                   |---------------------------------------------|
|                                                    | [Copy section] [Copy all] [Export .docx]    |
|                                                    | Each copy/export is logged with content hash|
+----------------------------------------------------+---------------------------------------------+
```

- Templates: internal escalation memo, alert-closure rationale, internal request for information, and
  SAR/STR-consideration narrative support. Templates are configurable; none is addressed to a customer.
- The draft is machine ink until edited; edits become human ink. The checklist is deterministic (citation
  coverage, forbidden-phrase scan for tipping-off risk, completeness against the template).
- Export paths are **clipboard and file only**. Copied text can include or omit evidence references and uses real
  values only if the user is authorised to rehydrate; otherwise tokens remain. Exports carry a "DRAFT - generated
  with AI assistance - verify before use" header that the firm can configure but not remove without a policy change
  recorded in the audit log. There is deliberately no "send to case manager" button.

### 7.14 Feedback capture

```
+------------------------------------------------------------+
| WHAT DID YOU DECIDE? (recorded here only; act in the case  |
| system yourself)                                           |
| Your disposition: [Escalated v]   Same as assistant: yes   |
| Evidence you relied on: [x]EV-240 [x]EV-244 [ ]EV-251 ...  |
| Assistant was: (helpful) (partly) (wrong) (not used)       |
| If different, why: [missing data v] [free text]            |
| Evidence the assistant missed: [add]                       |
| [Save feedback  Ctrl+Enter]                                |
+------------------------------------------------------------+
```

Feedback is written only to the platform's own store. Where the case-manager connector can read final dispositions,
the outcome is reconciled automatically later and the form is pre-filled, so analysts are not asked to enter the
same decision twice. Feedback text is labelled as analyst opinion and is never fed to a model for training without
a separate governance decision.

### 7.15 Hunting and indicator discovery

```
+--------------------------------------------------------------------------------------------------+
| Hunting   Pack [core-aml 1.4.0 v]  Scope [retail, last 90 days v]  Mode: (Run pack) (Explore)    |
+--------------------------------------------------------------------------------------------------+
| Indicator                     Entities flagged  Already alerted by TM  New to TM  Sample quality |
| Rapid pass-through            214               171                    43         reviewed 20    |
| Structuring below threshold    88                80                     8         -              |
| Dormant then active            61                12                    49         reviewed 10    |
+----------------------------------------------------+---------------------------------------------+
| RESULTS: Dormant then active (61)                  | CLUSTER VIEW                                |
| Entity      Measure          Overlap  Open         | 3 clusters share devices/addresses          |
| ACCT_Q      410 days dormant none     [investig.]  | (graph thumbnail)  [open in workbench]      |
+----------------------------------------------------+---------------------------------------------+
| Output is a LEAD LIST for human review. Nothing is created in the TM platform or case manager.   |
+--------------------------------------------------------------------------------------------------+
```

- Runs declarative indicator packs over a scoped population through deterministic engines, compares results with
  what the TM platform already alerted ("new to TM" column supports below-the-line analysis), and clusters leads.
- "Explore" mode lets a senior analyst prototype an indicator with the assistant; the output is a draft indicator
  definition for the pack review process, not a live rule.
- Hunting is restricted to roles with population-level access; the scope selector enforces data-domain permissions.

### 7.16 Administration

| Screen | Content |
|---|---|
| Source discovery | Connect, scope, discover, review, activate. See 7.18 and [self-discovery.md](self-discovery.md). |
| TM knowledge | "Bring your own TM" wizard, TM profile review, capability matrix and gap report. See 7.19 and [tm-knowledge-onboarding.md](tm-knowledge-onboarding.md). |
| Connectors | List with class, version, health, last successful read, declared capabilities (read verbs only), data-classification declaration, egress allow-list, credential reference (name of the secret reference, never a value), contract-test results. No secret entry fields: secrets are configured in the secret manager. |
| Mappings review | Two-column mapper: source schema on the left, canonical model on the right; LLM-proposed mappings appear as suggestions in machine ink with sample values (masked) and a confidence note; a human approves, edits or rejects each; diffs between mapping versions; a test panel showing canonical output for sample records. Approval requires a second person (configurable). |
| Indicator packs | Installed packs and versions; each indicator's plain-language description, definition, source citation, test cases and results; diff between versions; staged activation with sign-off. |
| Model admission | Registered models and tiers; validation-suite results per model (adjudication metrics, citation faithfulness, injection resistance, consistency); status (candidate, admitted, suspended); who approved and when; side-by-side challenger comparison. |
| Policies | Read-only rendering of active policy bundles (who may see which classification, which fields may reach which model tier), version, and a "what-if" tester: pick a user, a field and a model tier, see the decision and the rule that produced it. Policies are changed through version control, not edited in the browser. |
| Audit viewer | Search and filter the tamper-evident log; hash-chain verification status; per-recommendation "audit proof" bundle (inputs, evidence, versions, outputs, human feedback) exportable for model-risk and audit staff. |
| Kill switch | Global and scoped (per graph, per model, per connector, per tenant) switches with reason capture and dual control; current state is shown in every user's status strip; when engaged, recommendation panes show "assistant withheld" and the rest of the workbench (data exploration) remains usable. |

```
+--------------------------------------------------------------------------------------------------+
| Mappings  connector: search-index store "payments-idx"   mapping v7 (draft) vs v6 (active)       |
+---------------------------------------+----------------------------------------+-----------------+
| SOURCE FIELD (sample, masked)         | CANONICAL FIELD                        | STATUS          |
| txn.amt        9800.00                | Transaction.amount                     | approved (v6)   |
| txn.ccy        GBP                    | Transaction.currency                   | approved (v6)   |
|¦ bene.nm       ********               |¦ Counterparty.name  class: PII-direct  |¦ suggested  [a/r]|
|¦ bene.ctry     AE                     |¦ Counterparty.country class: retained  |¦ suggested  [a/r]|
| ch_cd          FPS                    | (unmapped)                             | needs decision  |
+---------------------------------------+----------------------------------------+-----------------+
```

### 7.17 Governance dashboards

Audience: model-risk management, QA, the head of financial crime. Built from the platform's own store with ECharts
and tables; exportable.

- **Performance**: agreement between recommendation and final human disposition by scenario, segment and
  confidence band; precision and recall of "recommend close" against QA-reviewed outcomes; calibration plot per band;
  abstention rate.
- **Human factors**: override rate and reasons; assess-before-reveal divergence (provisional view versus final
  view); share of agreements with no evidence opened; time-to-disposition distributions (shadow versus live).
- **Quality**: citation-checker rejection rate; view-spec validation failures; hallucination findings from QA
  sampling; seeded-alert results.
- **Drift and change**: metrics over time with markers for model, prompt, indicator-pack and mapping changes.
- **Fairness**: outcome rates by permitted grouping variables (geography, customer segment, and others the firm
  decides are lawful to analyse; needs professional review).
- **Operations**: run volume, latency, cost per alert, connector errors, kill-switch events, incidents.

Each tile states its definition and data freshness; each chart has a table view.

### 7.18 Source discovery and self-configuration

Specified, with wireframes, in [self-discovery.md, section 14](self-discovery.md#14-ui). It is an administration
flow of five steps: connect a source using a secret reference, set the scope to be examined, run read-only
discovery, review the proposed mapping field by field, and activate the approved version. Its outputs are a
connector configuration, a mapping draft, a data dictionary, a data-quality report, a coverage report and a
readiness score. The mapping review step reuses the mapper component described in 7.16, including machine ink
for proposed mappings and second-person approval. Activation leads into a first shadow-mode triage so the
administrator can see the effect of the mapping on a real screen.

### 7.19 TM knowledge onboarding ("bring your own TM")

Specified, with wireframes, in
[tm-knowledge-onboarding.md, section 17](tm-knowledge-onboarding.md#17-the-bring-your-own-tm-wizard). A wizard
takes whatever the firm can supply about its TM system (scenario documentation, threshold tables, alert samples,
metadata providers) and extracts a **TM profile**: the scenarios, what each is meant to detect, thresholds, score
meanings and known false-positive patterns, each with its source passage. A reviewer approves, edits or rejects
each profile entry ([section 10](tm-knowledge-onboarding.md#10-review-and-approval)). The same area shows the
capability matrix for the deployment and a gap report listing what further documentation would improve. Profile
entries that are inferred from data and not yet approved are shown in machine ink, and recommendations that
depend on them carry a capped confidence (section 8.4).

---

## 8. Cross-cutting behaviours

### 8.1 Source-citation chips

| Aspect | Behaviour |
|---|---|
| Appearance | Small monospace tag with the evidence ID and a type glyph (record, query result, document, graph path, computation). |
| Hover or focus | Popover: source system, connector, retrieved-at time, query summary, classification, content hash prefix, and a three-line preview. |
| Activate (`Enter` or click) | Opens the evidence drawer at the exact record, row or document passage, highlighted. For computed evidence it shows inputs, the deterministic computation and the result. |
| `Shift+Enter` | Opens the evidence in a new pane beside the current one. |
| Multiple | Adjacent chips collapse to "[3 sources]" with a list on activation. |
| States | Verified by citation checker (plain); weak support (dotted outline with reason); source changed since capture (clock glyph); access restricted for this user (lock glyph, no preview). |
| Missing | A machine sentence with no chip is not rendered in recommendation or narrative contexts; in chat it is rendered with an explicit "uncited" marker and excluded from copy and export. |
| Accessibility | Chips are buttons with an accessible name such as "Evidence 240, query result from payments store, retrieved 10:42". |

### 8.2 Token rehydration and masking display rules

Background: models see surrogate tokens (PERSON_001, ACCT_A). The agent stream that reaches the browser contains
tokens only. Rehydration is performed by the UI data API per user and per investigation.

| Rule | Detail |
|---|---|
| Default | **Masked by default in list and overview contexts** (alert queue, hunting results, dashboards). Inside an investigation or alert to which the user is assigned, direct identifiers are rehydrated for authorised users, because investigators need real names to do the job. The default per role is a policy setting. |
| Display | Rehydrated values render in place; the token remains available on hover and in a "show tokens" toggle so the analyst can relate what they see to what the model saw. |
| Reveal on demand | Where policy requires it (special-category data, restricted lists, users outside the core team), values stay masked until an explicit reveal action with a reason; each reveal is audited. |
| Screen-share mode | `Ctrl/Cmd+Shift+M` re-masks everything instantly; the status strip shows "masked: on". |
| No authorisation | The API does not send the real value at all. Masking is not a CSS effect. |
| Free text | Narrative and document text arrives with token spans; the browser substitutes values only for spans the user may see. |
| Copy and export | Follow the same authorisation; the audit record states whether real values or tokens were copied. |
| Browser storage | Rehydrated values are held in memory only: not in local storage, not in IndexedDB, not in persisted query caches or saved layouts. Saved views store tokens and handles. |
| Screenshots and print | A print style adds the user, time and "confidential" marking; a subtle on-screen user watermark is a policy option. |
| Model view | "What the model saw" inspector on any run shows the exact tokenised and generalised input, for privacy review and debugging. |

### 8.3 Keyboard map

Single-key shortcuts are active only when focus is not in a text field, and can be remapped or disabled (WCAG 2.1.4).

| Keys | Action |
|---|---|
| `Ctrl/Cmd+K` | Command palette (objects, actions, panes, ask assistant) |
| `/` | Focus filter or search in the current pane |
| `?` | Shortcut reference overlay |
| `g` then `a` / `i` / `h` / `d` | Go to alerts / investigations / hunting / governance dashboards |
| `j` / `k`, `Enter`, `Space` | Next / previous row, open, peek |
| `[` / `]` | Previous / next alert in queue order |
| `1` to `9` | Focus pane by number; `Ctrl/Cmd+\` split pane; `Ctrl/Cmd+W` close pane |
| `F6` / `Shift+F6` | Cycle landmarks and panes |
| `e` | Evidence drawer; `Shift+E` add current view to evidence |
| `r` | Reveal assistant view (after provisional assessment) |
| `n` | Add note or annotation at selection |
| `c` | Copy rationale or selection (audited) |
| `.` | Actions menu for the selection |
| `x` | Expand selected node (then a letter for relationship type) |
| `p` | Path-finding from selection |
| `f` | Fit graph or map to selection; `+` / `-` zoom; arrows pan or move between neighbours |
| `t` | Toggle table or list equivalent of the current visual pane |
| `m` (board) | Move mode for the focused card; `l` link mode |
| `Ctrl/Cmd+Enter` | Send to assistant, or save feedback |
| `Esc` | Close overlay, stop a running assistant step (with confirmation) |
| `Ctrl/Cmd+Shift+M` | Mask everything (screen-share mode) |
| `Ctrl/Cmd+Shift+L` | Switch light and dark theme |

The command palette lists every action with its shortcut, so shortcuts are discoverable without the manual.

### 8.4 Connection capability indicator

Every connection is optional, so the workbench has to say what it cannot do with the connections it has. The
capability model, the matrix and the resolver are defined in
[tm-knowledge-onboarding.md, section 16](tm-knowledge-onboarding.md#16-connection-topology-and-the-capability-degradation-model).
This section fixes how the interface shows it.

```
+--------------------------------------------------------------------------------------------------+
| Connections   [A TM alerts: connected] [B Data: connected] [C Cases: absent] [D TM knowledge: 2] |
+--------------------------------------------------------------------------------------------------+
| CAPABILITY PANEL (opened from any badge, or "capabilities" in the palette)                       |
| Capability                      State        Reason                      What would change it    |
| Alert triage with recommendation Limited     Scenario RM-07 meaning      Approve the TM profile  |
|                                              inferred, not approved      entry for RM-07         |
| Prior cases and precedents       Unavailable No case manager connected   Connect a case manager  |
| Scenario replay                  Unavailable Logic for RM-07 not         Supply scenario         |
|                                              documented                  documentation           |
| Entity profile and link analysis Available                                                       |
+--------------------------------------------------------------------------------------------------+
```

| Element | Behaviour |
|---|---|
| Connection strip | Four badges in the workbench and triage headers: TM alerts (A), underlying data (B), case manager (C), TM knowledge (D). Each shows connected, degraded or absent as a word and an icon, plus a count of limitations. A connector that fails during a session changes its badge and marks the affected panes as stale. |
| Capability panel | The deployment's capability matrix with three states (available, limited, unavailable), the reason for each, and what would make it available. It reads the resolver's output and does no inference of its own. |
| Coverage line | Each recommendation carries one line such as "Based on: TM alert, 90 days of transactions, KYC profile. Not checked: prior cases (no case manager connected)." The line appears above the disposition and is included in every copy and export. |
| Capped confidence | Where the resolver caps confidence (for example when scenario meaning is inferred), the confidence band shows "capped" with the rule that capped it. The analyst cannot remove the cap. |
| Disabled controls | A control that needs a missing capability stays visible, is disabled, and states the reason on focus and hover, with a link to the gap in the capability panel. |
| Per-scenario difference | Coverage of the TM profile varies by scenario, so the indicator is computed per alert. The triage header shows the state for the alert on screen, which may differ from the deployment-wide state. |
| Accessibility | Badges are buttons with names such as "Case manager: absent, 3 capabilities unavailable". State changes are announced once in a polite live region. |

---

## 9. Accessibility plan (WCAG 2.2 AA)

### 9.1 Standards position (checked 2026-12-06)

- **WCAG 2.2** is the current W3C Recommendation in the 2.x line and was adopted as ISO/IEC 40500:2025 in October 2025
  (reported by secondary sources; [W3C WCAG 2.2](https://www.w3.org/TR/WCAG22/)). `[UNVERIFIED: ISO adoption date not confirmed against iso.org]`
- **WCAG 3.0** is still a Working Draft ([W3C WCAG 3 introduction](https://www.w3.org/WAI/WCAG3), [March 2026 draft notice](https://www.w3.org/WAI/news/2026-03-03/wcag3));
  W3C states it is not expected to be finalised for some years and will not supersede WCAG 2 for several years after that. Target remains 2.2 AA.
- **EN 301 549**: V4.1.1, aligned to WCAG 2.2 AA, was published by ETSI in 2026 ([ETSI EN 301 549 V4.1.1](https://www.etsi.org/deliver/etsi_en/301500_301599/301549/04.01.01_60/en_301549v040101p.pdf)).
  Secondary sources disagree on whether and when it is cited in the Official Journal, with estimates from late November 2026 to
  January 2027 ([status tracker](https://usableaccess.io/en-301-549-eaa-citation-status.html)). `[UNVERIFIED: check EUR-Lex]`
  Until cited, V3.2.1 (WCAG 2.1 AA) is the legally referenced edition under the Web Accessibility Directive.
- **European Accessibility Act** (Directive (EU) 2019/882) has applied since 28 June 2025. It targets specified
  consumer products and services, including consumer banking services. **Judgement, needs professional review:** an
  internal staff tool is unlikely to be in direct scope, but deploying firms have equality and employment duties
  (for example the UK Equality Act 2010 reasonable-adjustments duty), public-sector buyers will ask for an
  EN 301 549 conformance statement, and banks' procurement commonly requires an accessibility conformance report.
  The project will publish one (VPAT format, EN 301 549 edition) per release.

### 9.2 Commitments by area

| Area | Commitment |
|---|---|
| Keyboard | Full operation without a pointer; visible focus that is never obscured by sticky headers or docked panes (2.4.11); logical focus order across dock panes; no keyboard traps in canvases (`Esc` always leaves). |
| Dragging (2.5.7) | Every drag has a single-pointer and keyboard alternative: pane docking through a "move pane" menu, board card moves through move mode, column reordering through menu, time-range brushing through two date inputs. |
| Target size (2.5.8) | Minimum 24 by 24 CSS pixels including chips and table row actions. |
| Contrast | 4.5:1 text, 3:1 non-text; verified for both themes and the high-contrast theme by automated token tests. |
| Colour independence | Shapes, patterns, labels as in section 5.2. |
| Screen readers | Landmarks per pane with labels; live regions announce agent progress politely ("step 2 of 4 complete, graph view ready") and never stream token-by-token text into a live region; tables use proper grid semantics with virtualisation that preserves row and column counts. |
| Reflow and zoom | Usable at 200% zoom and at 400% for single-pane reading views (narrative, entity profile); the multi-pane workbench collapses to tabs at narrow widths. |
| Motion | `prefers-reduced-motion` honoured; no flashing. |
| Authentication (3.3.8) | Delegated to the firm's identity provider; no cognitive tests in our screens. |
| Consistent help (3.2.6), redundant entry (3.3.7) | Help entry in the same place on every screen; feedback form pre-fills from known data. |
| Timeouts | Session-expiry warning with extension; unsaved notes survive re-authentication (encrypted in memory hand-off, not persisted to disk). |
| Language | Machine-ink text carries the correct `lang` attribute, including quoted source text in other languages. |

### 9.3 Accessible alternatives for visual analysis

A graph or map that only sighted mouse users can interrogate fails investigators and fails 1.1.1. Each visual pane has an equivalent, not a caption.

| Visual | Equivalent |
|---|---|
| Link-analysis graph | Synchronised **node table**, **edge table** and **path list**; a "neighbourhood navigator" (tree-style: focus node, its relationships grouped by type, `Enter` to move focus to a neighbour); a generated structural summary (counts, hubs, communities, highlighted paths) from deterministic metrics; all graph operations (expand, path, cluster, filter) available from the tables and the palette. |
| Map | Corridor table and place list with the same filters; country-level summaries; overlay categories as a column. |
| Sankey and timeline | Flow table by stage with shares; time-bucket table; computed summary in `a11y.summary`; ECharts ARIA description enabled. |
| Evidence board | List view with relations ("EV-240 supports H1"). |
| Order lifecycle | Event table ordered by time with deltas. |

### 9.4 Testing and assurance

- **Automated**: axe checks in Storybook for every component story and in Playwright end-to-end journeys
  (`@axe-core/playwright`); contrast tests on tokens; lint rules for JSX accessibility. Automated tools find only a
  portion of issues, so they are a floor, not the evidence of conformance.
- **Scripted manual**: keyboard-only walkthrough of the ten core journeys each release; screen-reader passes with
  NVDA and JAWS on Windows with Chromium-based browsers (the usual bank desktop) and VoiceOver on macOS; 200% and
  400% zoom; Windows high-contrast mode; speech-input smoke test.
- **External**: independent audit before v1 and yearly; findings tracked publicly.
- **Process**: accessibility acceptance criteria in every UI story; a component cannot enter `packages/ui` without
  a keyboard and screen-reader note in its Storybook documentation.
- **People**: include investigators who use assistive technology in usability testing (section 15).

---

## 10. Performance budgets

Reference client: a typical corporate laptop (4 cores, 16 GB, integrated GPU), Chromium-based browser, often inside
a virtual desktop without GPU acceleration. **Judgement:** virtual desktops are the real constraint; WebGL may fall
back to software rendering, so every WebGL view needs a tested degraded mode.

| Area | Budget | How |
|---|---|---|
| Initial load | Shell interactive in under 2.5s on the corporate network; initial JavaScript under 350 KB gzip; heavy modules (Sigma, ECharts, Perspective, DuckDB-WASM, MapLibre, PDF.js) loaded on first use. | Route and pane-level code splitting; pre-compressed assets; long-lived immutable caching. |
| Interaction | Input response under 100ms; pane switch under 200ms; Interaction to Next Paint under 200ms at the 75th percentile. | Workers for layout, parsing and SQL; React transitions for non-urgent updates. |
| Graph | 10,000 nodes and 30,000 edges at 30 frames per second or better with WebGL; interactive expand under 300ms after data arrival; ForceAtlas2 in a worker with progressive rendering; above 10,000 nodes automatic community collapse; 100,000+ only in the optional overview mode. Degraded mode without GPU: cap at 2,000 visible nodes with a prompt to filter or collapse. | Level-of-detail (labels only for hovered, selected and high-degree nodes), edge culling on zoom, graph transformations in graphology. |
| Tables | 1,000,000 rows scroll at 60 frames per second in Perspective over Arrow; ordinary TanStack tables virtualised to under 60 rendered rows; sort or filter on 1,000,000 rows under 500ms in WebAssembly. | Arrow IPC streaming; never materialise more than a window of rows as JavaScript objects. |
| DuckDB-WASM | Instantiated on demand (multi-megabyte WASM); Parquet read by HTTP range requests; browser memory cap of about 1.5 GB of working data, above which the query is pushed to the server-side DuckDB workspace and only the result returns. | Query router decides client or server by estimated size. |
| Charts | 100,000 points per series with ECharts sampling; larger series pre-aggregated server-side to the pixel width. | Bucketing in DuckDB. |
| Map | 50,000 arcs with deck.gl; aggregate to corridors above that. | Server-side aggregation. |
| Streaming | First agent event visible under 1s after submit; text flushes batched per animation frame; reconnect with last-event ID. | SSE with resumable streams. |
| Memory | Workbench with six panes under 1 GB of browser memory after one hour; pane disposal frees GPU buffers and Arrow tables. | Leak tests in Playwright with heap snapshots. |

Budgets are enforced in CI with bundle-size checks and scripted performance runs against the synthetic dataset.

---

## 11. State management

| State | Owner | Notes |
|---|---|---|
| Server data (alerts, entities, evidence metadata, runs) | TanStack Query | Keys include investigation and policy version; **no persistence to disk**; cache cleared on logout, role change and investigation switch. |
| Large result sets | Handle registry (custom, thin) | Maps `h_…` handles to Arrow tables or remote Parquet; reference-counted by panes; lives outside React state. |
| Agent run stream | Run store (Zustand) fed by an SSE client | Reduces AG-UI events into run state: steps, messages, view specs, interrupts. Supports resume and replay of stored runs through the same reducer, so live and replayed runs render identically. |
| Workbench layout | Dockview model, saved through the API | Serialised with tokens and handles only. |
| Cross-pane selection and time window | Zustand "investigation context" store | Small, synchronous, subscribed with selectors to avoid re-rendering heavy panes. |
| URL state | TanStack Router typed search parameters | Filters, focused object, active saved view. |
| Graph model | graphology instance per graph pane | Imperative; React subscribes to derived summaries only. |
| Forms | React Aria forms with Zod validation | |
| Rehydration map | In-memory store, per investigation | Never serialised; wiped on mask-all, tab hide beyond a policy timeout, and logout. |

Other rules: no optimistic updates are needed against source systems because nothing is written to them; writes to
the platform's own store (notes, feedback, saved views) are optimistic with rollback. Multi-window pop-outs share
state over a `BroadcastChannel` that carries tokens and handles, not rehydrated values. Real-time collaboration
(shared cursors, co-editing) is out of scope for v1; notebooks use save-and-refresh with conflict detection.

---

## 12. Offline and air-gapped constraints

| Constraint | Design response |
|---|---|
| No CDN, no third-party origins | All JavaScript, CSS, WASM, fonts, icons and worker scripts are served from the platform's origin. A strict Content-Security-Policy (`default-src 'self'`; `connect-src 'self'`; no inline script; `worker-src 'self' blob:`; `wasm-unsafe-eval` only as required by DuckDB-WASM and Perspective) both enforces this and blocks data leaving the browser. |
| Fonts | Self-hosted WOFF2; no Google Fonts requests. |
| Map tiles | A PMTiles archive (OpenStreetMap-derived Protomaps base map, [ODbL](https://opendatacommons.org/licenses/odbl/) data licence: attribution required and displayed) shipped as an optional artefact. Default: a low-zoom world extract (countries, cities; small) suited to corridor analysis; firms can add regional high-zoom archives. Glyphs and sprites self-hosted. If no archive is installed, the map falls back to a bundled vector outline of countries (Natural Earth, public domain). |
| WASM binaries | DuckDB-WASM and Perspective binaries vendored and served locally; DuckDB extension auto-loading from the internet disabled and required extensions bundled. |
| No telemetry | No analytics, error reporting or update checks to external services; front-end errors go to the platform's own OpenTelemetry collector endpoint. |
| Dependency mirroring | Lockfile with integrity hashes; the build runs from an offline npm mirror; the licence report and SBOM for the front end are produced at build time. |
| Browser support | Current and previous extended-support releases of Chromium-based browsers and Firefox ESR; no reliance on features behind flags. Safari supported on a best-effort basis. |
| Help and documentation | Bundled with the application; no external links required for operation. |
| Service worker | Not used for data caching (sensitive data must not persist); permitted only to cache static assets if a firm enables it. |

---

## 13. Internationalisation

- All interface strings externalised with Lingui (ICU MessageFormat, plural and gender rules); English (British) is
  the source locale; pseudo-localisation runs in CI to catch truncation and concatenation.
- Numbers, currencies and dates formatted with the browser `Intl` APIs through one formatting module. Investigation
  conventions: currency always shown with ISO 4217 code; dates default to ISO 8601 in tables regardless of locale to
  avoid day/month ambiguity; times show the time zone, with a per-investigation choice of display zone (source local, UTC, analyst local).
- Source data is multilingual: names and narratives appear in original script with optional transliteration
  supplied by deterministic services or the local model tier; bidirectional text is isolated correctly; fonts fall
  back to Noto families for scripts not covered by the primary face.
- Layout uses CSS logical properties so right-to-left locales work; React Aria supplies right-to-left keyboard behaviour.
- Assistant output language follows the user's locale setting, but **draft narratives default to the language
  required by the firm's reporting template**, set by the template, not by the browser.
- Domain terms (disposition names, indicator titles) come from versioned glossaries so that translations are
  reviewed by compliance staff, not improvised.
- Initial release: English only, with the machinery in place. **Judgement:** translate after v1 on demand; do not
  spend early effort on locales nobody has asked for.

---

## 14. Design system, tokens and Storybook

- **Tokens** in three tiers (primitive, semantic, component) authored in the W3C Design Tokens community-group JSON
  format `[UNVERIFIED: current status of the specification]` and compiled to CSS custom properties consumed by
  Tailwind v4's theme. Themes: light, dark, high-contrast; densities: compact, comfortable. Data-visualisation
  tokens (categorical, sequential, diverging, patterns, node shapes) are part of the same source so ECharts, Sigma
  and deck.gl themes are generated, not hand-copied.
- **Packages** in the monorepo: `packages/ui` (primitives and composites), `packages/viz` (chart, graph, map and
  timeline wrappers with their accessibility equivalents), `packages/view-specs` (JSON Schemas, TypeScript types,
  registry and renderers), `packages/tokens`, and `apps/web`.
- **Storybook 11** is the workshop and the living specification: every component with states (loading, empty,
  error, masked, restricted, sampled, stale), both themes and densities, right-to-left, and keyboard notes; every
  view-spec kind has stories driven by fixture specs from the synthetic dataset; interaction tests and axe checks run
  in CI; visual-regression snapshots are taken with Playwright and stored in the repository (no external snapshot service, to stay air-gap friendly).
- **Domain components** that deserve first-class design: citation chip, evidence card, token span, machine-ink
  block, disposition tag, confidence band, indicator card, gap list, source-status badge, "as of" stamp, sampled-data notice.
- **Content design**: a short voice-and-terminology guide (plain, precise, non-accusatory language about subjects;
  "potential", "consistent with", never "is laundering"); error messages state what happened, what was not done and what the analyst can do.
- **Empty and failure states are designed, not defaulted**: connector down, partial results, policy-withheld data,
  kill switch engaged, model unavailable (the workbench still works as a manual tool).

---

## 15. Usability-testing plan

| Phase | Method | Participants | Measures |
|---|---|---|---|
| Phase 0 (discovery) | Contextual interviews and screen-share observation of current triage and investigation work on existing tools; journey maps; task inventory. | 6 to 8 practitioners: level-1 analysts, investigators, QA reviewer, MLRO or deputy, model-risk validator. Recruit through professional networks; synthetic data only. | Top tasks, pain points, current keyboard habits, what "evidence" means in their documentation standards. |
| Phase 0 to MVP | Clickable prototypes of triage workspace, graph and recommendation panel; think-aloud sessions; first-click tests on information architecture. | 5 per round, three rounds. | Task success, time on task, errors, comprehension of machine ink and confidence bands. |
| MVP | Moderated task-based tests on the synthetic scenario set (for example: triage ten alerts, two seeded with misleading assistant output). | 8 to 10, including at least two assistive-technology users. | Detection rate of seeded wrong recommendations (the key automation-bias measure), agreement quality, System Usability Scale, NASA-TLX workload, citation-chip usage rate. |
| Beta (shadow mode at a design partner) | Diary study, in-product instrumentation (to the platform's own store only), fortnightly interviews. | Whole pilot team. | Evidence-opened-before-agreement rate, override reasons, pane usage, shortcut adoption, time to disposition versus baseline, trust calibration survey. |
| v1 and ongoing | Quarterly benchmark on fixed tasks; accessibility audit; comparative test of layout presets. | Rotating panel. | Trend of the same measures; regressions block release. |

Specific experiments worth running early (**Judgement**):

1. Disposition label above versus below the evidence: effect on detection of seeded errors.
2. Confidence as a band with reasons versus a numeric score: effect on over-reliance.
3. Assess-before-reveal on versus off: accuracy gain against time cost, to set the sampling default with data.
4. Masked-by-default versus rehydrated-by-default within an investigation: effect on speed and error.

Ethics and confidentiality: tests use synthetic data only; recordings are stored by the project under consent; no
real customer data and no firm-identifying workflow details are captured in public research notes.

---

## 16. Risks and open questions

| # | Risk or question | Position |
|---|---|---|
| 1 | Automation bias despite the design | Measure it (seeded errors, evidence-opened rate) and treat regression as a release blocker. |
| 2 | WebGL unavailable or slow in virtual desktops | Degraded modes and table equivalents; test on a GPU-less virtual machine in CI. |
| 3 | Combos in Sigma need custom work | Budgeted in MVP; G6 is the reserve option if the spike fails. |
| 4 | graphology and some layout libraries are in low-activity maintenance | Small, stable, MIT; vendoring is feasible. Review at each minor release. |
| 5 | React Aria plus shadcn-style kit is more initial work than stock shadcn on Radix | Accepted for accessibility depth; revisit after the Phase 0 spike builds table, tree and date-range components. |
| 6 | Perspective theming and accessibility may lag the rest of the interface | Wrap it; provide TanStack table view of the same pivot result as the accessible path; engage upstream. |
| 7 | Licence drift (a dependency changes licence, as tldraw did) | Automated licence gate in CI on every dependency update; pinned versions; deny-list. |
| 8 | Scope: nineteen screens is a lot | MVP is alert queue, triage workspace, recommendation and feedback, graph, flows, explorer (facets only), evidence list, narrative draft, audit viewer. Map, orders view, board canvas, hunting and governance dashboards follow in beta. |
| 9 | Should rehydration default to on inside an investigation? | Recommended default: on for assigned users, with screen-share masking. Product-owner decision; firms can tighten by policy. |
| 10 | Should the queue be sortable by recommended disposition? | Recommended default: no. Product-owner decision. |
| 11 | AG-UI and A2UI are moving quickly | We depend only on the event type definitions; our spec envelope is ours. Re-evaluate A2UI at v1. |
| 12 | Employee monitoring implications of dwell-time metrics | Aggregate reporting only by default; deploying firm to take legal advice (needs professional review). |

---

## 17. Sources

Package versions and licences were read from the npm registry on 2026-12-06 (each package name in section 3 links to its registry page).

- AG Grid, Community vs Enterprise: https://www.ag-grid.com/react-data-grid/community-vs-enterprise/
- tldraw licence key requirement: https://tldraw.dev/sdk-features/license-key and https://tldraw.dev/blog/license-update-for-the-tldraw-sdk
- AG-UI events: https://docs.ag-ui.com/concepts/events
- Perspective joins the OpenJS Foundation: https://openjsf.org/blog/perspective-joins-openjs
- WCAG 2.2: https://www.w3.org/TR/WCAG22/ ; WCAG 3 status: https://www.w3.org/WAI/WCAG3 and https://www.w3.org/WAI/news/2026-03-03/wcag3
- ETSI EN 301 549 V4.1.1: https://www.etsi.org/deliver/etsi_en/301500_301599/301549/04.01.01_60/en_301549v040101p.pdf ; citation-status tracker (secondary): https://usableaccess.io/en-301-549-eaa-citation-status.html
- Okabe-Ito Color Universal Design palette: https://jfly.uni-koeln.de/color/
- Atkinson Hyperlegible: https://www.brailleinstitute.org/freefont/ ; Source Serif: https://github.com/adobe-fonts/source-serif
- Open Database Licence (OpenStreetMap-derived tiles): https://opendatacommons.org/licenses/odbl/
- Secondary comparisons of AG-UI, A2UI and MCP Apps (used for orientation only): https://www.d4b.dev/blog/2026-03-20-agentic-ui-comparing-ag-ui-mcp-ui-and-a2a-protocols

Not verified and marked in the text: Cytoscape.js WebGL renderer maturity; A2UI specification version; ISO/IEC 40500:2025
adoption date; Official Journal citation of EN 301 549 V4.1.1; Design Tokens specification status; script coverage of
Atkinson Hyperlegible Next; AG Grid edition of tree data, set filter and status bar.

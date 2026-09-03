# Prompt: Frontend Build (Trace Point)

You are building the frontend for **Trace Point**, an offline AI-powered
criminal network analysis tool for investigators. Read `agent.md` for
project constraints and API contract expectations, `walkthrough.md` for
the build order, and `skills.md` for visual design direction before
writing any code.

Build a Next.js (TypeScript, App Router, Tailwind, shadcn/ui) frontend
with this structure:

1. A top bar with a menu icon, back navigation, the title "Trace Point,"
   and an Admin/User indicator.
2. A left sidebar containing:
   - An "Imported files" list with file type, name, upload time, and a
     processing-status indicator, plus a "+ Add files and docs" upload
     action (drag-and-drop or file picker).
   - An "Ask about dataset" free-text query input below it.
3. A main area containing:
   - A "History" feed of past queries and their result summaries,
     clickable to reopen a result.
   - A "Mapping Analysis (Connections)" panel rendering an interactive
     node/edge graph (use reactflow), where nodes are entities (person,
     phone, vehicle, location, organization — each with a distinct
     shape) and edges are relationships between them. Clicking a node
     selects it.
   - A "Analysis (Detailed)" panel showing detail for whatever is
     currently selected (a graph node or a history entry): written
     analysis text, key stats (connection count, any centrality score
     provided), and source documents.

Follow the dark, restrained visual direction in `skills.md` exactly —
do not default to a light theme, cream/terracotta palette, or generic
rounded-card SaaS look. The graph panel is the one visually bold element
in the interface; everything else should be quiet and information-dense.

Constraints:
- No external network calls of any kind — this app runs fully offline.
- No API keys or auth flows — single local user, optional Admin/User
  role toggle only.
- Talk to the backend only via `process.env.NEXT_PUBLIC_API_URL`
  (default `http://localhost:8000`); if an endpoint isn't defined yet,
  stub it against local fixture data with a clearly marked TODO rather
  than guessing at its shape.
- Every data-driven view needs a real loading state and a real empty
  state — write actual copy for both, not placeholder text.
- Build in the order specified in `walkthrough.md`: shell first, then
  sidebar file list, then ask-bar, then history, then the graph, then
  the detail panel, then live API wiring, then a polish pass.

Work incrementally — after each numbered step in the walkthrough, the
app should run and visibly reflect that step's feature before you move
to the next one.

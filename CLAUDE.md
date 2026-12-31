# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository. `AGENTS.md` carries the same content for other coding agents — keep the two in sync.

## Project Architecture

OntoBench is a web application for viewing, exploring, and querying OWL/RDF ontologies:
- **Frontend**: Vanilla JavaScript/HTML (`index.html`, `main.js`, `js/`) built with Vite. Talks to the backend with plain `fetch` calls (`js/api.js`), using relative URLs.
- **Backend**: Python FastAPI server (`python-backend/server.py`) over rdflib (`python-backend/main.py`). Serves the API and, when `dist/` exists, the built frontend.
- **Deployment**: `Dockerfile` builds the frontend and runs the backend on port 8000 (honours the `PORT` env var, e.g. on Railway).

`src-tauri/` holds the original Tauri desktop shell. It is legacy: the frontend no longer calls any Tauri API, and the shell starts the backend on a random port the frontend never looks for. Don't treat `npm run tauri dev` as the way to run the app.

## Key Development Commands

### Setup
```bash
npm install
python -m venv python-backend/venv
source python-backend/venv/bin/activate        # Windows: python-backend\venv\Scripts\activate  (or .\setup-python.bat)
pip install -r python-backend/requirements.txt
```

### Run (single server)
```bash
npm run build                        # builds the frontend into dist/
python python-backend/server.py      # serves API + dist/ at http://localhost:8000 (optional port arg)
```

### Run (frontend hot reload)
```bash
python python-backend/server.py      # backend on :8000
npm run dev                          # Vite on :1420, proxies API paths to :8000 (see vite.config.js)
```
Any new backend endpoint must also be added to the proxy list in `vite.config.js`, or it will 404 in dev mode.

### Docker
```bash
docker build -t ontobench .
docker run -p 8000:8000 ontobench
```

Run only one backend instance at a time — all state lives in that process (see below).

## CRITICAL ARCHITECTURE RULE - RDF Data Storage

**SINGLE SOURCE OF TRUTH**: All RDF triple data is stored ONLY in `main.current_dataset` global variable in `python-backend/main.py`.

**ZERO EXCEPTIONS**:
- NO triples are ever cached anywhere else in the system
- ALL data access MUST go through `server.py` endpoints that reference `main.current_dataset`
- To check if dataset is loaded, MUST call a function from `main.py` or use existing API endpoints
- NEVER directly access `main.current_dataset` from `server.py` - always call functions from `main.py`

**Data Flow**: Frontend → server.py endpoints → main.py functions → main.current_dataset

This architecture ensures data consistency and single source of truth for all RDF operations.

## Loading and Import Resolution

Three load paths, all ending in `load_imports_recursive()` in `main.py`:
- `/upload_rdf` — single file from the browser, written to a temp file.
- `/upload_directory` — whole folder (the frontend sends only RDF files); entry point is `core/ontology.ttl`, else the single ontology no other file imports (`find_root_ontology_files`); every RDF file is indexed into a URI map (`build_ontology_uri_map`) keyed by `@base`, else the `owl:Ontology` subject. View files (`*.view.ttl`) are kept out of that map and loaded separately, each into its own `urn:ontobench:view:` graph. When a folder is dropped on the page (Chrome and Edge), `js/folder-watch.js` polls it for changed view files; each is sent to `/view_file`, which replaces that graph alone, and the Explorer restyles its nodes in place from `/node_styles`. Both diagrams move their nodes if the layout rules changed.
- `/load_rdf` — given an http(s) URI, delegates to `load_rdf_uri()` (Follow Your Nose).

Resolution order for each `owl:imports`: (0) URI map, (1) file relative to the importing file, (2) FYN over HTTP, (3) URL heuristic relative to where the importer was actually fetched from. Loads add to the existing dataset; `/clear_dataset` resets it. Known gaps are tracked in `wish.md`.

## Planned AI Features

### AI-Assisted Relationship Naming
**Goal**: When users create connections between classes in the ontology editor, AI suggests meaningful relationship names and allows discussion about naming.

**Workflow**:
1. User connects Class A → Class B in editor
2. System calls AI with context: source class, target class, current ontology
3. AI suggests relationship name(s) based on semantic meaning
4. User can accept suggestion or discuss alternatives with AI
5. Final relationship name is applied to the connection

**Implementation notes**:
- Will integrate with existing ontology editing workflow (separate from current AI chat tab)
- Should use same AI infrastructure (providers, context building) but different UI integration point
- AI context should include both classes' definitions, properties, and relationships for informed suggestions

## File Structure
- `index.html`, `main.js` - Frontend entry point and menu/load logic
- `js/` - Frontend modules (API helpers, Cytoscape diagrams, ring layout, tree view, SPARQL, AI chat)
- `public/` - Static assets copied into the build, including `HELP.md` (the in-app user guide)
- `python-backend/server.py` - FastAPI endpoints; `main.py` - RDF loading/query logic; `hierarchy.py`; `ai_*.py` - AI providers/config
- `js/explorer-panel.js` - Explorer details panel: `/resource` for a clicked node, `/property` (`get_property_description` in `main.py`) for a clicked link
- `js/explorer-menu.js` - Pop-up menu on Explorer nodes; `js/explorer.js` fills it from `/link_properties` and expands one property from `/link_values`, using placeholder nodes for several values of a type
- `js/diagram-rules.js` - Layout rules in the Class Diagram: starts from the layout chosen in the toolbar and uses `js/layout-rules.js`. Rules about OWL/RDFS terms are for the Class Diagram, others for the Explorer, unless they have an `ms:view`
- `js/layout-rules.js` - Layout by rules (`ms:layout`), for both diagrams: turns the rules from `/layout_rules` (`get_layout_rules` in `main.py`) into constraints that don't contradict each other, solved with WebCola. Without rules, `js/explorer.js` uses Cytoscape's cose layout. `js/explorer-pins.js` draws the pin icons, and `js/explorer-hide.js` the X that hides a node; `js/glide.js` moves the nodes, and always gets them there
- `ontology/ms.ttl` - Vocabulary for Explorer styles by class (`ms:style`, resolved by `get_node_styles` in `main.py`, drawn by `js/explorer.js`), layout rules (`ms:layout`) and plug-ins (`ms:plugin`)
- `js/plugins.js`, `js/plugins/`, `python-backend/plugins/` - Plug-ins: views for one kind of model, shown as buttons next to the menus when a loaded file asks for them with `ms:plugin` (`/plugins`). Only installed ones can be asked for; both registries are explicit lists. A plug-in's endpoints are served under `/plugins/<id>/`, and it reads triples only through `main.find_triples`
- `python-backend/plugins/stock_story/` - The stock story: `engine.py` (which stocks and events belong to the story) and `draw.py` (SVG) don't use OntoBench and also run from the command line. Keep them deterministic: sort whatever comes from the triple store, never by IRI except as a last resort, and measure text with the built-in widths
- `examples/` - CDMC and FIBO 2025Q4 ontology suites
- `wish.md` - Known gaps not yet fixed
- `dist/` - Built frontend (generated)
- `src-tauri/` - Legacy Tauri desktop shell (unused by the current frontend)

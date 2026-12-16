# OntoBench User Guide

OntoBench loads RDF/OWL ontologies and lets you explore their class hierarchy, imports, and diagrams, run SPARQL queries, and chat with an AI assistant about the loaded data.

Everything starts from the **File** menu.

## Load file...

Uploads a single RDF file. Accepted extensions: `.ttl`, `.rdf`, `.owl`, `.n3`, `.nt`.

Only that one file is sent to OntoBench, so imports can't be resolved against other files on your disk. Any `owl:imports` that point at web (http/https) URIs are still fetched live, the same way **Load from URL...** does it, as long as OntoBench has internet access. Imports that can't be found are listed in the Imports tab with their status.

Use this for a self-contained ontology, or for one whose imports are published on the web.

## Load directory...

Loads a whole folder of RDF files, resolving `owl:imports` between them.

Only the RDF files in the folder are uploaded; everything else (data, scripts, CSVs) is skipped.

**Finding the entry point:** OntoBench needs one file to start from.

- If the folder has a subfolder named exactly **`core`** containing **`ontology.ttl`**, that file is the entry point.
- Otherwise, OntoBench uses the one ontology in the folder that no other file imports, such as a master file that imports everything else. If there are several such ontologies, it lists them and asks you to add a `core/ontology.ttl` (or a master file) that imports the ones you want.

An explicit entry point looks like this:

```
my-upload/
├── core/
│   └── ontology.ttl     <- entry point
├── modules/
│   ├── people.ttl
│   └── locations.ttl
└── vocab/
    └── terms.ttl
```

Once it finds the entry point, OntoBench scans every `.ttl`, `.owl`, `.rdf`, `.n3`, and `.nt` file anywhere in the uploaded folder and builds a map from each file's declared ontology URI (its `owl:Ontology` / `@base` URI) to its file path. When the entry point (or anything it imports) declares `owl:imports <some-uri>`, OntoBench looks up `<some-uri>` in that map and loads the matching file — regardless of what the file is named.

**Why a starting point matters:** RDF has no inherent "main file." A folder of `.ttl` files is just a bag of triples until something designates a starting point. From the entry point, `owl:imports` chains (matched by URI, not filename) pull in the rest of the files in your folder. Files that nothing imports are not loaded.

If OntoBench can't pick an entry point for your folder, either:
- Add `<folder>/core/ontology.ttl` that imports the ontologies you want, or
- Upload just the one file you care about via **Load file...** instead (local cross-file imports won't resolve; web imports still will).

**Known limitations:** files are matched by their `@base` / `owl:Ontology` URI only, not by `owl:versionIRI`. An import that names a versioned IRI misses the local map and falls back to fetching from the web. A file with neither `@base` nor an `owl:Ontology` declaration can't be reached via `owl:imports` at all.

## Load from URL...

Prompts for a URI and fetches an RDF ontology directly from the web, then follows its `owl:imports` recursively ("Follow Your Nose"). Each import URI is requested with RDF content negotiation. If a server answers with HTML instead of RDF, OntoBench tries to find the import relative to the URL the importing file actually came from. This is how a GitHub raw copy like `https://raw.githubusercontent.com/edmcouncil/cdmc/refs/heads/main/ontology/AboutCDMC.ttl` pulls in its sibling files.

Large suites can trigger hundreds of downloads; full FIBO takes several minutes.

## Loading more than one thing

Each load adds to whatever is already loaded; it doesn't replace it. Use **Clear** first if you want a fresh start.

## Clear

Clears the currently loaded dataset and resets the UI (class hierarchy, import hierarchy, diagrams, and query results all empty out). Use this before loading a new, unrelated ontology.

## SKOS Concepts tab

Appears next to **Class Hierarchy** whenever the loaded data contains SKOS concepts, and stays hidden otherwise.

- **What counts as a concept:** anything typed `skos:Concept` or an instance of a subclass of it, plus resources that appear in `skos:broader` / `skos:narrower` links or as members of a concept scheme, even if they aren't typed.
- **Tree structure:** each `skos:ConceptScheme` is a top-level node, holding its top concepts (`skos:hasTopConcept` / `skos:topConceptOf`, or members with no broader concept). Below that, the tree follows `skos:broader` and `skos:narrower`, whichever direction the data uses. Concepts in no scheme are grouped under **[No scheme]**; if the data has no schemes at all, top concepts are the roots.
- **Labels:** the same rules as everywhere else in OntoBench (see **Names** below).
- A concept with several broader concepts appears under each of them. Cycles in broader/narrower links are cut so the tree stays finite. Deprecated concepts (`owl:deprecated true`) are left out.

Select a concept to see its scheme, broader, narrower, and related concepts (click any of them to jump there) and its other annotations. The search box above the tree finds concepts by label or URI.

## Names

Everywhere OntoBench shows a resource (class tree, SKOS tree, instance lists, resource pages, the Explorer, property names), it picks the name the same way:

1. `skos:prefLabel`, if the resource has one;
2. otherwise `rdfs:label`;
3. otherwise the last part of the URI.

When there are several labels, English is preferred, then labels with no language tag, then any other language.

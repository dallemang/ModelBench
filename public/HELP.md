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

**Why a starting point matters:** RDF has no inherent "main file." A folder of `.ttl` files is just a bag of triples until something designates a starting point. From the entry point, `owl:imports` chains (matched by URI, not filename) pull in the rest of the files in your folder. Files that nothing imports are not loaded, except view files (see **Styling the Explorer** below).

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

Select a concept to see its scheme, broader, narrower, and related concepts (click any of them to jump there) and its other annotations. The search box above the tree finds concepts by label or URI. Press Return to go to the first match, here and in the class search.

## Restrictions in Class Diagram

Class Diagram draws OWL restrictions as solid lines, like properties with a domain and range. Dashed lines are subclass links. The label shows the kind of restriction:

| Label | Meaning |
|---|---|
| `∃ issues` | some values from |
| `∀ issues` | all values from |
| `issues [1]` | exactly 1 |
| `issues [0,1]` | at most 1 |
| `issues [2,*]` | at least 2 |

- A tiny **∪**, **∩** or **¬** node is a union, intersection or complement. It points to its parts.
- An empty tiny node is a restriction inside another one. For "issuer is played by some (is a party to some financial instrument)", it stands for the part in parentheses.
- **≡** marks an equivalent class instead of a superclass.
- Each restriction is drawn only on the class that states it, not on subclasses.
- Restrictions on datatypes, `owl:hasValue`, `owl:hasSelf` and lists of individuals (`owl:oneOf`) are not drawn.

The **Restrictions** checkbox shows or hides all of this. To change how it starts, edit `SHOW_RESTRICTIONS_BY_DEFAULT` at the top of `js/cytoscape-renderer.js` and rebuild.

## Expanding links in the Explorer

Double-click a resource to show all its links to other resources, in both directions, and again to collapse them.

To show just one property, two-finger click the resource (right-click with a mouse) and pick from the menu, which lists its properties, outgoing and incoming, and how many resources each links to. A ✓ marks properties that are already shown. **Collapse** removes what you expanded from the resource.

When a property has several values of the same type, a **placeholder** stands for them, such as "Listing (2)". It has the style of that class and looks like a stack. Double-click it to show all its items (100 at a time), or two-finger click it to take out one. Values that are already in the diagram are linked straight away.

To hide a single node, move the pointer over it and click the **×** at its upper right, or choose **Hide** from its menu. Whatever was only expanded from it goes too, and nothing else moves. To bring it back, double-click the resource it was expanded from, or pick the property from that resource's menu.

## Details in the Explorer

Click something in the Explorer, and the panel on the right describes it. The names in the panel link to the Class Hierarchy tab.

- **A resource:** its types and its datatype properties. **Full details** opens its whole page.
- **A link:** the property's QName, its comments and definitions, and its domain and range. Each domain or range says where it comes from:
  - *declared*: stated with `rdfs:domain` or `rdfs:range`, on the property or on a superproperty;
  - *restriction on ...*: implied by an OWL restriction. If issuers issue some security, "issuer" is an implied domain and "security" an implied range;
  - *in the data*: the types of the resources the property actually links, with counts.

Many properties declare neither, so the last two are often all there is.

## Styling the Explorer

The Explorer can draw nodes differently depending on their class. You say how in RDF, with `ms:style` statements on classes:

```turtle
@prefix ms: <https://www.workingontologist.com/ModelBench/> .

fi:FinancialInstrument ms:style [ ms:shape "square" ] .
eq:CommonShare         ms:style [ ms:background-color "#800080" ] .
```

A common share is a financial instrument, so it is drawn as a purple square. Other financial instruments are squares with the default fill.

**Where to put them:** in a file whose name ends in `.view.ttl`, in the same folder as the data. **Load directory...** loads every view file in the folder; nothing needs to import them. The Log tab lists the view files it loaded.

**Changing styles:** in Chrome or Edge, load the folder by dragging it from Finder or File Explorer onto the OntoBench page, and OntoBench keeps watching it. Save a view file, and the Explorer restyles its nodes within a second or two, without moving them. Adding or deleting a view file works too. The right end of the Explorer's toolbar says when the styles were last updated. If a file has a syntax error, the error is shown there and the file's previous styles stay until you fix it. Only view files are watched: after changing the data, use **Clear** and load the folder again. A folder loaded with **Load directory...** is not watched, so do the same there after changing a view file.

**Properties:** `ms:background-color`, `ms:background-image`, `ms:background-opacity`, `ms:border-color`, `ms:border-style`, `ms:border-width`, `ms:color` (the label text), `ms:font-family`, `ms:font-size`, `ms:font-style`, `ms:font-weight`, `ms:opacity` and `ms:shape`. Names and values are the CSS ones, with sizes in pixels. `ms:shape` is not in CSS: it takes `square`, `circle`, or a [Cytoscape.js node shape](https://js.cytoscape.org/#style/node-body) such as `ellipse`, `diamond` or `hexagon`. A value that isn't valid is ignored, with a warning in the browser console, and in the Explorer's toolbar if you were editing a view file.

**Stripes:** `ms:background-image` takes a CSS `repeating-linear-gradient()` with an angle in degrees and every color stop in pixels. This draws diagonal stripes 8 pixels wide:

```turtle
t:ShareExchange ms:style [
    ms:background-image "repeating-linear-gradient(45deg, #5b9bd5 0px 8px, #add8e6 8px 16px)" ] .
```

Several of them separated by commas are drawn on top of each other, the first on top, over `ms:background-color`. With `transparent` or see-through colors such as `rgba(91, 155, 213, 0.5)`, stripes that cross make plaids and diamonds. Other kinds of image and gradient are not supported.

**Inheritance:** a style applies to instances of the class and of its subclasses, and each property is inherited separately.

- A subclass overrides its superclasses.
- If a node gets different values from classes that don't override each other (it has several types, or a class has several parents), the value from the class whose IRI comes first in alphabetical order is used. To choose another, state it on a more specific class.
- Only stated types count; OntoBench does not infer types.
- A style on a class does not change the class's own node. To style the nodes of classes, put a style on `owl:Class`.

If you set a fill but no `ms:color`, the label is black or white, whichever is easier to read.

## Layout rules for the Explorer

View files can also say where the Explorer puts things, with `ms:layout` on a property, a class or a single resource. A file of their own, such as `my-data-layout.view.ttl`, keeps them apart from the styles.

```turtle
rel:issues           ms:layout [ ms:direction "right" ; ms:adjacent true ] .
lst:Listing          ms:layout [ ms:below eq:CommonShare ] .
cae:CorporateAction  ms:layout [ ms:order-by oc:hasEventDateValue ; ms:direction "right" ] .
:QnityStock          ms:layout [ ms:pinned true ] .
```

- **Link direction:** `ms:direction` on a property makes its links point `right`, `left`, `up` or `down`.
- **Beside each other:** `ms:above`, `ms:below`, `ms:left-of` and `ms:right-of` place the instances of a class beside those of another class that they are linked to, or one resource beside another.
- **Directly beside:** add `ms:adjacent true` to either of those to keep the nodes close and level. Several on the same side are lined up along their near edges.
- **Spacing:** add `ms:gap 120` to leave more room (60 if not stated), and to space several on the same side that far apart, centered.
- **Order:** `ms:order-by` puts instances in order of a property's values, going right unless `ms:direction` says otherwise.
- **Row or column:** `ms:align "row"` or `"column"`.
- **Side:** `ms:side "top"`, `"bottom"`, `"left"` or `"right"` puts instances on that side of everything else.
- **Pin:** `ms:pinned true` on a resource keeps it where it is and shows a pin. You can still drag it.

The Explorer follows the rules whenever you add or expand something. In a watched folder it also does so when you save a change to them; changing a style or a pin moves nothing. You can drag nodes, but the next layout applies the rules again. **Redo Layout** in the toolbar applies them at once, for example after dragging or unpinning. The toolbar says how it went.

If rules contradict each other, or would put nodes on top of each other, each is followed as far as the others allow, and the toolbar names the ones that were not fully followed. Give a rule `ms:priority` with a higher number to let it win.

## Layout rules for the Class Diagram

The Class Diagram follows the same kind of rules, in the same view files. There, the nodes are instances of `owl:Class`, so the rules are about the terms of OWL and RDFS:

```turtle
rdfs:subClassOf     ms:layout [ ms:direction "up" ] .
owl:unionOf         ms:layout [ ms:left-of owl:Class ] .
owl:ObjectProperty  ms:layout [ ms:direction "right" ; ms:priority -1 ] .
rel:issues          ms:layout [ ms:direction "right" ; ms:view "class-diagram" ] .
```

- **Subclasses:** the first rule puts subclasses below their superclasses, because the lines run from the subclass up.
- **Unions and intersections:** in rules that place nodes, `owl:unionOf`, `owl:intersectionOf` and `owl:complementOf` stand for the tiny **∪**, **∩** and **¬** nodes. The second rule puts each union left of the classes it is linked to. With `ms:direction`, they stand for the lines to the parts.
- **Properties:** `owl:ObjectProperty` stands for the lines of all object properties, restrictions included.
- **Which diagram:** rules about terms of OWL, RDFS and RDF are for the Class Diagram, and all others are for the Explorer. To use a rule elsewhere, state `ms:view "class-diagram"` or `ms:view "explorer"` (or both). A pin holds in both.

The rules start from the layout chosen in the toolbar. Without any, the diagram stays as that layout made it. **Redo Layout** goes back to it, undoing any dragging, and applies the rules again. A diagram of many hundreds of classes can take several seconds.

## Plug-ins

A plug-in is a view made for one kind of model. The model asks for it by name in a view file, stated on its ontology:

```turtle
<https://massive.com/deansvault/Examples/DowDupont/terms/> ms:plugin "stock-story" .
```

While that file is loaded, a button for the plug-in appears next to the **Help** menu. Other models don't show it. Only plug-ins that come with this OntoBench can be asked for, so loading a file never runs code from it. If one isn't installed, its name is shown there instead.

### Stock story

Shows on one page where a stock came from and what came out of it, for data that uses the Securities Master terms.

- **Start:** type a ticker, part of a company's name, or a CIK. If it has meant several stocks, OntoBench lists them with their dates, and you choose. Add a date to say which one you mean: `DOW 2016-06-01`.
- **Move:** click another stock in the picture to tell the story from there. **Back** returns.
- **How far it goes:** back to every stock that holders gave up or held to get this one, and forward to every stock that its holders could receive. Stocks that came out along the way but aren't part of that line are named above the picture; click one to go there, or check **Side branches** to draw them too.
- **Share counts:** the numbers on the right are what 100 shares of each original stock had become after the last event. If holders were paid cash, a green label gives the amount for each share, and the total is under the share counts.
- **Gaps:** notes under the picture say what the data doesn't, such as a missing ratio or an unstated order of events on one day.

The same data always gives the same picture. It can also be drawn without OntoBench: in `python-backend`, run `python -m plugins.stock_story FOLDER --find DOW`.

## Names

Everywhere OntoBench shows a resource (class tree, SKOS tree, instance lists, resource pages, the Explorer, property names), it picks the name the same way:

1. `skos:prefLabel`, if the resource has one;
2. otherwise `rdfs:label`;
3. otherwise the last part of the URI.

When there are several labels, English is preferred, then labels with no language tag, then any other language.

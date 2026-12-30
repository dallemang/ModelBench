#!/usr/bin/env python3
"""
Hierarchy building module for OntoBench - builds hierarchical tree structures from RDF data
"""

import json
import re

from rdflib import BNode, Literal, URIRef
from rdflib.namespace import RDF, RDFS, OWL, SKOS

# Namespaces whose terms are datatypes, not classes — suppress from hierarchy and graph
_DATATYPE_NAMESPACES = (
    'http://www.w3.org/2001/XMLSchema#',
    'http://www.w3.org/1999/02/22-rdf-syntax-ns#',
    'http://www.w3.org/2000/01/rdf-schema#',
)

def _is_datatype_uri(uri_str):
    return any(uri_str.startswith(ns) for ns in _DATATYPE_NAMESPACES)


def guess_namespace_and_label(uri_str):
    """Extract a namespace URI and a human-readable label from an external class URI.

    Returns (namespace_uri, label) where:
    - namespace_uri is everything up to and including the last '#' or '/'
    - label is a best-guess readable name derived from the namespace path
    """
    # Split into namespace and local part
    if '#' in uri_str:
        ns = uri_str[:uri_str.rfind('#') + 1]
    elif '/' in uri_str:
        ns = uri_str[:uri_str.rfind('/') + 1]
    else:
        return uri_str, uri_str

    # Derive a readable label from the namespace path
    # Strip trailing # or /
    path = ns.rstrip('#/')

    # Take the last meaningful path segment
    if '/' in path:
        segment = path.split('/')[-1]
    else:
        segment = path

    # If the segment is empty or purely numeric or a version-like string, go one level up
    if not segment or segment.replace('.', '').replace('-', '').isdigit():
        parts = path.split('/')
        if len(parts) >= 2:
            segment = parts[-2]

    # Un-camelCase: insert spaces before capitals (e.g., "DatatypeProperty" -> "Datatype Property")
    label = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', segment)
    # Replace hyphens and underscores with spaces
    label = label.replace('-', ' ').replace('_', ' ')
    # Capitalize first letter of each word
    label = label.title()

    return ns, label


def is_deprecated(dataset, resource):
    """Check if a resource is marked as deprecated (owl:deprecated "true")"""
    for graph in dataset.graphs():
        deprecated_values = list(graph.objects(resource, OWL.deprecated))
        for value in deprecated_values:
            if isinstance(value, Literal) and str(value).lower() == "true":
                return True
    return False

# ---------------------------------------------------------------------------
# Print names. Every place that shows a resource's name goes through
# _pick_label, so the rules live in one spot:
#   1. the predicates in LABEL_PREDICATES, in order (first one present wins);
#   2. among several values of that predicate, English, then en-*, then
#      untagged, then any other language (ties broken alphabetically);
#   3. otherwise the local name of the URI.
# ---------------------------------------------------------------------------
LABEL_PREDICATES = (SKOS.prefLabel, RDFS.label)


def _local_name(uri_str):
    if '#' in uri_str:
        return uri_str.split('#')[-1] or uri_str
    if '/' in uri_str:
        return uri_str.rstrip('/').split('/')[-1] or uri_str
    return uri_str


def _lang_rank(literal):
    """Label language preference: en, en-*, untagged, anything else."""
    lang = (literal.language or "").lower()
    if lang == "en":
        return 0
    if lang.startswith("en-"):
        return 1
    if lang == "":
        return 2
    return 3


def _pick_label(objects, resource):
    """objects(resource, predicate) -> iterable of values; see the rules above."""
    for pred in LABEL_PREDICATES:
        candidates = [o for o in objects(resource, pred) if isinstance(o, Literal)]
        if candidates:
            return str(min(candidates, key=lambda lit: (_lang_rank(lit), str(lit))))
    return _local_name(str(resource))


def get_label(graph, resource):
    """Print name for a resource, looking only in one graph."""
    return _pick_label(lambda r, p: graph.objects(r, p), resource)


def get_class_properties(graph, class_uri):
    """Get all properties that have the given class as their domain"""
    from rdflib import URIRef
    properties = []
    
    # Ensure class_uri is a URIRef for RDFLib operations
    if isinstance(class_uri, str):
        class_uri = URIRef(class_uri)
    
    # Find all object properties where this class is the domain
    # (owl:DatatypeProperty is intentionally excluded — datatype ranges
    #  are not meaningful as graph edges between classes)
    for prop in graph.subjects(RDFS.domain, class_uri):
        if (prop, RDF.type, OWL.ObjectProperty) not in graph:
            continue
        prop_info = {
            "uri": str(prop),
            "label": get_label(graph, prop),
            "ranges": []
        }
        
        # Get all ranges for this property, excluding blank nodes
        ranges = list(graph.objects(prop, RDFS.range))
        for range_class in ranges:
            if not isinstance(range_class, BNode):
                prop_info["ranges"].append({
                    "uri": str(range_class),
                    "label": get_label(graph, range_class)
                })
        
        properties.append(prop_info)
    
    return properties


def get_annotations(dataset, resource_uri):
    """Get all annotation properties for a resource from all graphs in the dataset"""
    from rdflib import URIRef, Literal
    import html
    
    annotations = []
    
    # Ensure resource_uri is a URIRef for RDFLib operations
    if isinstance(resource_uri, str):
        resource_uri = URIRef(resource_uri)
    
    # Collect ALL properties from all graphs in the dataset - no filtering
    for s, p, o, _ in dataset.quads((resource_uri, None, None, None)):
        predicate_uri = str(p)
        
        # Only skip the core structural properties that define hierarchy relationships
        if predicate_uri in [str(RDF.type), str(RDFS.subClassOf), str(OWL.imports), str(RDFS.domain), str(RDFS.range)]:
            continue
            
        # Get predicate label - try to find it in the dataset first
        predicate_label = get_label_from_dataset(dataset, p)
        if not predicate_label:
            # Fall back to local name from the predicate URI
            if '#' in predicate_uri:
                predicate_label = predicate_uri.split('#')[-1]
            elif '/' in predicate_uri:
                predicate_label = predicate_uri.split('/')[-1]
            else:
                predicate_label = predicate_uri
        
        # Format the object value
        if isinstance(o, Literal):
            value = str(o)
            # Handle HTML entities like &apos;
            value = html.unescape(value)
            
            # Include datatype if it's not a simple string
            if o.datatype:
                datatype_uri = str(o.datatype)
                if datatype_uri != "http://www.w3.org/2001/XMLSchema#string":
                    # Get short form of datatype
                    if '#' in datatype_uri:
                        datatype = datatype_uri.split('#')[-1]
                    elif '/' in datatype_uri:
                        datatype = datatype_uri.split('/')[-1]  
                    else:
                        datatype = datatype_uri
                    value = f"{value} ({datatype})"
            
            # Include language tag if present
            if o.language:
                value = f"{value} @{o.language}"
                
        elif isinstance(o, BNode):
            continue  # Skip blank nodes for now
        else:
            # It's a URI reference
            value = str(o)
        
        annotations.append({
            "property": predicate_label,
            "property_uri": predicate_uri,
            "value": value,
            "is_uri": not isinstance(o, Literal)
        })
    
    # Sort annotations by property name for consistent display
    annotations.sort(key=lambda x: x["property"].lower())
    
    return annotations


def get_label_from_dataset(dataset, resource):
    """Print name for a resource, looking across every graph in the dataset."""
    return _pick_label(lambda r, p: (o for _, _, o, _ in dataset.quads((r, p, None, None))), resource)


def build_reverse_hierarchy_optimized(dataset, hierarchy, rel):
    """Optimized algorithm for reverse hierarchy (object_on_top=False)
    
    Uses SPARQL-style approach:
    1. Find roots using query equivalent to: SELECT ?root WHERE {?root rel ?something. FILTER NOT EXISTS {?something rel ?root}}
    2. Build tree recursively with visited tracking to avoid redundant work
    
    Args:
        dataset: RDF dataset containing graphs
        hierarchy: Pre-built hierarchy dict with all entities
        rel: Relationship predicate to use for hierarchy
    
    Returns:
        List of root entities with populated children
    """
    import sys
    
    # Step 1: Find root nodes using SPARQL-style logic
    # Root nodes are subjects of rel that are not objects of rel
    subjects_of_rel = set()
    objects_of_rel = set()
    
    for s, _, o, _ in dataset.quads((None, rel, None, None)):
        if not isinstance(s, BNode) and not isinstance(o, BNode):
            subjects_of_rel.add(str(s))
            objects_of_rel.add(str(o))
    
    # Roots are subjects that are not objects
    root_uris = subjects_of_rel - objects_of_rel
    
    # Step 2: Build tree with visited tracking
    visited_nodes = set()
    
    def build_tree_recursive(node_uri):
        """Recursively build tree for a node and its children"""
        if node_uri in visited_nodes:
            return  # Already processed this node
        
        visited_nodes.add(node_uri)
        
        if node_uri not in hierarchy:
            return  # Node not in our hierarchy dict
        
        # Find all children (objects where this node is the subject)
        children = []
        for s, _, o, _ in dataset.quads((None, rel, None, None)):
            if str(s) == node_uri and not isinstance(o, BNode):
                child_uri = str(o)
                if child_uri in hierarchy:
                    children.append(child_uri)
        
        # Add children to hierarchy and recurse
        for child_uri in children:
            if child_uri not in visited_nodes:
                # Add child to parent's children list
                existing_child_uris = {child["uri"] for child in hierarchy[node_uri]["children"]}
                if child_uri not in existing_child_uris:
                    hierarchy[node_uri]["children"].append(hierarchy[child_uri])
                
                # Recursively build tree for child
                build_tree_recursive(child_uri)
    
    # Step 3: Build tree for each root
    for root_uri in root_uris:
        if root_uri in hierarchy:
            build_tree_recursive(root_uri)
    
    # Step 4: Sort children alphabetically for each entity
    def sort_hierarchy(node):
        if node["children"]:
            node["children"].sort(key=lambda x: x["label"].lower())
            for child in node["children"]:
                sort_hierarchy(child)
    
    # Get root entities and sort them
    root_entities = [hierarchy[root_uri] for root_uri in root_uris if root_uri in hierarchy]
    root_entities.sort(key=lambda x: x["label"].lower())
    
    # Sort all children recursively
    for root in root_entities:
        sort_hierarchy(root)
    
    return root_entities


def build_hierarchy(dataset, types, rel, object_on_top=True):
    """Build a hierarchical tree structure from all graphs in dataset
    
    Args:
        dataset: RDF dataset containing graphs
        types: Array of RDF types to collect (e.g., [OWL.Class, RDFS.Class])
        rel: Relationship predicate to use for hierarchy (e.g., RDFS.subClassOf)
        object_on_top: If True, objects of rel are parents (default). If False, subjects are parents.
    """
    import sys
    
    # Collect entities and relationships from all graphs in the dataset
    all_entities = set()
    hierarchy = {}
    
    
    # First pass: collect all entities of specified types from the federated dataset
    for i, entity_type in enumerate(types):
        dataset_entities = {
            s for s, _, _, _ in dataset.quads((None, RDF.type, entity_type, None))
        }

        # Filter out blank nodes, deprecated entities, and built-in datatype URIs
        non_blank_entities = {ent for ent in dataset_entities if not isinstance(ent, BNode)}
        non_blank_entities = {ent for ent in non_blank_entities if not _is_datatype_uri(str(ent))}
        non_deprecated_entities = {ent for ent in non_blank_entities if not is_deprecated(dataset, ent)}
        
        all_entities.update(non_deprecated_entities)
    
    
    
    # Build hierarchy entries for all entities
    print(f"DEBUG: Found {len(all_entities)} total entities (classes) in the dataset", file=sys.stderr)
    
    for i, entity in enumerate(all_entities):
        if i % 50 == 0:  # Progress indicator every 50 entities
            pass
            
        entity_str = str(entity)
        # Find the best label and identify source graph
        label = None
        properties = []
        graph_source = None
        
        for graph in dataset.graphs():
            # Check if this entity is defined in this graph
            entity_defined = False
            for entity_type in types:
                if (entity, RDF.type, entity_type) in graph:
                    entity_defined = True
                    break
            
            if entity_defined:
                if graph_source is None:
                    graph_source = str(graph.identifier)
                if label is None:
                    label = get_label_from_dataset(dataset, entity)
            # Collect properties from all graphs (only for classes)
            if OWL.Class in types or RDFS.Class in types:
                properties.extend(get_class_properties(graph, entity_str))
        
        # Get annotations for this entity
        annotations = get_annotations(dataset, entity)
        
        hierarchy[entity_str] = {
            "uri": entity_str,
            "label": label or entity_str.split('#')[-1].split('/')[-1],
            "children": [],
            "properties": properties,
            "annotations": annotations,
            "graph_source": graph_source or "unknown",
            "is_inferred": False
        }
    
        
    
    
    # Check if we should use optimized algorithm for reverse hierarchy
    if not object_on_top:
            return build_reverse_hierarchy_optimized(dataset, hierarchy, rel)
    
    # Traditional algorithm for object_on_top=True
    # Second pass: collect relationships from the entire dataset
    roots = set(all_entities)  # Start with all entities as potential roots
    
    print(f"DEBUG: Created {len(hierarchy)} hierarchy entries", file=sys.stderr)
    print(f"DEBUG: Starting with {len(roots)} potential root entities", file=sys.stderr)
    
    for i, entity in enumerate(all_entities):
        if i % 50 == 0:  # Progress indicator every 50 entities
            pass
            
        entity_str = str(entity)
        
        # Look for the specified relationship in the entire dataset
        related_entities = [
            o for _, _, o, _ in dataset.quads((entity, rel, None, None))
        ]
        
        if related_entities:
            pass
        
        # Filter out owl:Thing, blank nodes, and built-in datatype URIs
        meaningful_related = [r for r in related_entities
                              if str(r) != str(OWL.Thing)
                              and not isinstance(r, BNode)
                              and not _is_datatype_uri(str(r))]
        
        if meaningful_related:
            # Traditional hierarchy: objects are parents of subjects
            roots.discard(entity)  # Remove from roots if it has parents
            for parent in meaningful_related:
                parent_str = str(parent)
                # Create parent entry if it doesn't exist
                if parent_str not in hierarchy:
                    from rdflib import URIRef
                    # Check if this is an external/inferred class (not in our original entities)
                    is_inferred = str(parent) not in [str(e) for e in all_entities]
                    
                    if is_inferred:
                        # External class - minimal info, use CURIE as label
                        curie_label = parent_str
                        if '#' in parent_str:
                            curie_label = parent_str.split('#')[-1]
                        elif '/' in parent_str:
                            curie_label = parent_str.split('/')[-1]

                        # Use the namespace as graph_source so external classes
                        # group by their origin ontology/vocabulary
                        ext_ns, _ext_label = guess_namespace_and_label(parent_str)

                        hierarchy[parent_str] = {
                            "uri": parent_str,
                            "label": curie_label,
                            "children": [],
                            "properties": [],
                            "annotations": [],
                            "graph_source": ext_ns,
                            "is_inferred": True
                        }
                        
                        # Add external classes to roots since they have no parents in our dataset
                        roots.add(parent)
                        print(f"DEBUG: Added external class as root: {curie_label} ({parent_str})", file=sys.stderr)
                    else:
                        # Internal class that somehow wasn't processed yet
                        annotations = get_annotations(dataset, URIRef(parent_str))
                        hierarchy[parent_str] = {
                            "uri": parent_str,
                            "label": parent_str.split('#')[-1].split('/')[-1],
                            "children": [],
                            "properties": [],
                            "annotations": annotations,
                            "graph_source": "unknown",
                            "is_inferred": False
                        }
                if entity_str in hierarchy:
                    # Avoid duplicates using URI comparison (much faster than object comparison)
                    existing_child_uris = {child["uri"] for child in hierarchy[parent_str]["children"]}
                    if entity_str not in existing_child_uris:
                        hierarchy[parent_str]["children"].append(hierarchy[entity_str])
    
    # Sort children alphabetically for each entity
    def sort_hierarchy(node):
        if node["children"]:
            node["children"].sort(key=lambda x: x["label"].lower())
            for child in node["children"]:
                sort_hierarchy(child)
    
    # Get root entities and sort them
    print(f"DEBUG: After relationship processing, {len(roots)} entities remain as roots", file=sys.stderr)
    
    root_entities = [hierarchy[str(root)] for root in roots if str(root) in hierarchy]
    root_entities.sort(key=lambda x: x["label"].lower())
    
    print(f"DEBUG: Final hierarchy has {len(root_entities)} root entities", file=sys.stderr)
    
    # Sort all children recursively
    for root in root_entities:
        sort_hierarchy(root)
    
    # Count total classes in the final hierarchy for debugging
    def count_total_in_hierarchy(nodes):
        count = 0
        for node in nodes:
            count += 1
            if node["children"]:
                count += count_total_in_hierarchy(node["children"])
        return count
    
    total_in_hierarchy = count_total_in_hierarchy(root_entities)
    print(f"DEBUG: Total classes in final hierarchy: {total_in_hierarchy}", file=sys.stderr)
    
    return root_entities


def count_direct_instances(dataset):
    """{class_uri: number of distinct named resources with rdf:type that class}.

    Direct instances only (no subclass roll-up) and blank nodes are not
    counted, matching the "total" of get_class_instances in main.py.
    """
    from collections import defaultdict
    members = defaultdict(set)
    for s, _, o, _ in dataset.quads((None, RDF.type, None, None)):
        if isinstance(s, URIRef) and isinstance(o, URIRef):
            members[str(o)].add(s)
    return {cls: len(subjects) for cls, subjects in members.items()}


_CARDINALITIES = {
    # predicate: (sets a minimum, sets a maximum)
    OWL.cardinality: (True, True), OWL.qualifiedCardinality: (True, True),
    OWL.minCardinality: (True, False), OWL.minQualifiedCardinality: (True, False),
    OWL.maxCardinality: (False, True), OWL.maxQualifiedCardinality: (False, True),
}

_COMBINATIONS = {OWL.unionOf: "union", OWL.intersectionOf: "intersection", OWL.complementOf: "complement"}


class ClassExpressionReader:
    """Reads anonymous OWL classes from all graphs of a dataset, for the Class Diagram.

    An expression is one of:
      {"type": "class", "uri", "label"}
      {"type": "union" | "intersection" | "complement", "members": [expression, ...]}
      {"type": "restriction", "property", "property_label", "quantifier", "filler": expression}
    where quantifier is "\u2203" (some), "\u2200" (only), or a cardinality: "[1]", "[0,1]", "[2,*]".

    Not covered, because they don't lead to a class: datatype fillers, owl:hasValue,
    owl:hasSelf and owl:oneOf.
    """

    def __init__(self, dataset):
        self.dataset = dataset
        self._labels = {}

    def _objects(self, subject, predicate):
        return {o for _, _, o, _ in self.dataset.quads((subject, predicate, None, None))}

    def _object(self, subject, predicate):
        return next(iter(self._objects(subject, predicate)), None)

    def _label(self, resource):
        if resource not in self._labels:
            self._labels[resource] = get_label_from_dataset(self.dataset, resource)
        return self._labels[resource]

    def _list(self, head):
        items, seen = [], set()
        while head is not None and head != RDF.nil and head not in seen:
            seen.add(head)
            items.append(self._object(head, RDF.first))
            head = self._object(head, RDF.rest)
        return items

    def _named(self, uri):
        if _is_datatype_uri(str(uri)) or (uri, RDF.type, RDFS.Datatype, None) in self.dataset:
            return None
        return {"type": "class", "uri": str(uri), "label": self._label(uri)}

    def _property(self, restriction):
        """(uri, label) of the restricted property; an inverse is marked with \u207b."""
        prop = self._object(restriction, OWL.onProperty)
        if isinstance(prop, BNode):
            inverse = self._object(prop, OWL.inverseOf)
            return (inverse, self._label(inverse) + "\u207b") if isinstance(inverse, URIRef) else (None, None)
        return (prop, self._label(prop)) if prop is not None else (None, None)

    def _restriction(self, node, ancestors):
        prop, label = self._property(node)
        if prop is None:
            return None

        quantifier = filler = None
        for predicate, symbol in ((OWL.someValuesFrom, "\u2203"), (OWL.allValuesFrom, "\u2200")):
            value = self._object(node, predicate)
            if value is not None:
                quantifier, filler = symbol, value
        if quantifier is None:
            for predicate, (is_min, is_max) in _CARDINALITIES.items():
                value = self._object(node, predicate)
                if value is not None:
                    quantifier = (int(value) if is_min else 0, int(value) if is_max else None)
            if self._object(node, OWL.onDataRange) is not None:
                return None
            # A cardinality that names no class applies to the property's whole range
            filler = self._object(node, OWL.onClass) or self._object(prop, RDFS.range)
        if quantifier is None or filler is None:
            return None

        filler = self.read(filler, ancestors)
        if filler is None:
            return None
        filler = _merge_cardinalities([filler])[0]
        return {"type": "restriction", "property": str(prop), "property_label": label,
                "quantifier": quantifier, "filler": filler}

    def read(self, node, ancestors=frozenset()):
        """The expression for a class, or None if it is something the diagram doesn't draw."""
        if isinstance(node, URIRef):
            return self._named(node)
        if not isinstance(node, BNode) or node in ancestors:
            return None
        ancestors = ancestors | {node}

        for predicate, kind in _COMBINATIONS.items():
            value = self._object(node, predicate)
            if value is None:
                continue
            parts = [value] if predicate == OWL.complementOf else self._list(value)
            members = _merge_cardinalities([m for m in (self.read(p, ancestors) for p in parts) if m])
            return {"type": kind, "members": members} if members else None
        return self._restriction(node, ancestors)

    def of_class(self, uri):
        """Anonymous superclasses and equivalent classes of a named class.

        Each is an expression with "relation": "subClassOf" or "equivalentClass".
        """
        result = []
        for relation, predicate in (("subClassOf", RDFS.subClassOf), ("equivalentClass", OWL.equivalentClass)):
            found = [self.read(o) for o in self._objects(URIRef(uri), predicate) if isinstance(o, BNode)]
            result += [{**e, "relation": relation} for e in _merge_cardinalities([e for e in found if e])]
        return result


    def describe(self, node):
        """Like read(), but also names datatypes, and never returns None."""
        if isinstance(node, URIRef):
            return {"type": "class", "uri": str(node), "label": self._label(node)}
        expression = self.read(node)
        return _merge_cardinalities([expression])[0] if expression else {"type": "unnamed"}

    def _stated_on(self, node, seen):
        """Named classes that have an anonymous class as a superclass or equivalent class,
        directly or as part of a union or intersection."""
        if node in seen:
            return set()
        seen.add(node)
        found = set()
        for predicate in (RDFS.subClassOf, OWL.equivalentClass, OWL.unionOf, OWL.intersectionOf,
                          RDF.first, RDF.rest):
            for s, _, _, _ in self.dataset.quads((None, predicate, node, None)):
                if isinstance(s, BNode):
                    found |= self._stated_on(s, seen)
                elif predicate in (RDFS.subClassOf, OWL.equivalentClass):
                    found.add(s)
        return found

    def implied_ends(self, prop):
        """(domain, range) that restrictions on a property imply, as lists of
        {"expression", "quantifier" or None, "on": class or None}.

        A class that restricts the property is an implied domain, and the class the
        restriction names is an implied range. A restriction on the inverse swaps them.
        """
        def restrictions(node):
            return {r for r, _, _, _ in self.dataset.quads((None, OWL.onProperty, node, None))}

        directed = [(r, False) for r in restrictions(prop)]
        for inverse, _, _, _ in self.dataset.quads((None, OWL.inverseOf, prop, None)):
            if isinstance(inverse, BNode):
                directed += [(r, True) for r in restrictions(inverse)]

        fillers = {}  # (class that states it or None, inverse?) -> restrictions
        for restriction, inverse in directed:
            for cls in self._stated_on(restriction, set()) or {None}:
                fillers.setdefault((cls, inverse), []).append(self.read(restriction))

        domain, range_ = [], []
        for (cls, inverse), expressions in sorted(fillers.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
            near, far = (range_, domain) if inverse else (domain, range_)
            if cls is not None:
                near.append({"expression": self.describe(cls), "quantifier": None, "on": None})
            for e in _merge_cardinalities([e for e in expressions if e]):
                far.append({"expression": e["filler"], "quantifier": e["quantifier"],
                            "on": self.describe(cls) if cls is not None else None})
        return domain, range_


def _merge_cardinalities(expressions):
    """Drop repeats, join min and max on the same property and class, and write cardinalities out."""
    result, bounds = [], {}
    for e in expressions:
        if e["type"] == "restriction" and isinstance(e["quantifier"], tuple):
            key = (e["property"], e["property_label"], json.dumps(e["filler"], sort_keys=True))
            low, high = e["quantifier"]
            if key in bounds:
                old_low, old_high = bounds[key]["quantifier"]
                low = max(low, old_low)
                high = min((h for h in (high, old_high) if h is not None), default=None)
                bounds[key]["quantifier"] = (low, high)
                continue
            e = bounds[key] = dict(e)
            result.append(e)
        elif e not in result:
            result.append(e)
    for e in bounds.values():
        low, high = e["quantifier"]
        e["quantifier"] = f"[{low}]" if low == high else f"[{low},{'*' if high is None else high}]"
    # Blank nodes come in no fixed order; sort so the diagram is the same on every load
    return sorted(result, key=lambda e: (e.get("property_label") or e.get("label") or "",
                                         json.dumps(e, sort_keys=True)))


def build_class_hierarchy_from_dataset(dataset):
    """Build a hierarchical tree structure of classes from all graphs in dataset.

    Each node gets "instance_count": its number of direct named instances, and
    "expressions": its anonymous superclasses and equivalent classes, such as
    restrictions (see ClassExpressionReader).
    """
    roots = build_hierarchy(dataset, [OWL.Class, RDFS.Class], RDFS.subClassOf, object_on_top=True)

    counts = count_direct_instances(dataset)
    reader = ClassExpressionReader(dataset)
    seen = set()  # nodes are shared between parents; visit each once

    def annotate(nodes):
        for node in nodes:
            if id(node) in seen:
                continue
            seen.add(id(node))
            node["instance_count"] = counts.get(node["uri"], 0)
            node["expressions"] = reader.of_class(node["uri"])
            annotate(node["children"])

    annotate(roots)
    return roots


def build_import_hierarchy_from_dataset(dataset):
    """Build a hierarchical tree structure of ontology imports from all graphs in dataset"""
    import sys
    result = build_hierarchy(dataset, [OWL.Ontology], OWL.imports, object_on_top=False)
    return result


# ---------------------------------------------------------------------------
# SKOS concept hierarchy
# ---------------------------------------------------------------------------

# SKOS links rendered as in-app navigation in the details panel, so they are
# dropped from the generic annotation list.
_SKOS_NAV_PREDICATES = {
    str(SKOS.broader), str(SKOS.narrower), str(SKOS.related),
    str(SKOS.inScheme), str(SKOS.topConceptOf), str(SKOS.hasTopConcept),
}

SKOS_NO_SCHEME_URI = "urn:ontobench:skos-no-scheme"


def get_skos_label(dataset, resource):
    """Print name for a SKOS resource (same rules as everywhere else)."""
    return get_label_from_dataset(dataset, resource)


def _graph_id(ctx):
    """quads() may yield a Graph or a bare identifier depending on rdflib version."""
    return str(getattr(ctx, "identifier", ctx))


def _skos_concept_classes(dataset):
    """skos:Concept plus every class that is (transitively) rdfs:subClassOf it."""
    classes = {SKOS.Concept}
    frontier = [SKOS.Concept]
    while frontier:
        parent = frontier.pop()
        for sub, _, _, _ in dataset.quads((None, RDFS.subClassOf, parent, None)):
            if isinstance(sub, URIRef) and sub not in classes:
                classes.add(sub)
                frontier.append(sub)
    return classes


def build_skos_hierarchy_from_dataset(dataset):
    """Build a tree of SKOS concepts for display.

    Concepts are resources typed skos:Concept (or a subclass of it), plus
    untyped resources that appear in skos:broader/narrower links or as scheme
    members. Hierarchy comes from skos:broader and skos:narrower, whichever
    direction the source uses. Concept schemes are the top level when present;
    concepts belonging to no scheme go under a "[No scheme]" group. With no
    schemes at all, top-level concepts are the roots.

    A concept with several broader concepts appears under each of them.
    Cycles in broader/narrower are cut so the tree stays finite.

    Returns {"hierarchy": [...root nodes], "concept_count": n, "scheme_count": m}.
    """
    import sys
    from collections import defaultdict

    def quads(s=None, p=None, o=None):
        return dataset.quads((s, p, o, None))

    # --- Collect concepts ---
    concepts = set()
    for cls in _skos_concept_classes(dataset):
        for s, _, _, _ in quads(None, RDF.type, cls):
            if isinstance(s, URIRef):
                concepts.add(s)

    parents = defaultdict(set)  # concept -> broader concepts
    for s, _, o, _ in quads(None, SKOS.broader, None):
        if isinstance(s, URIRef) and isinstance(o, URIRef) and s != o:
            parents[s].add(o)
            concepts.update((s, o))
    for s, _, o, _ in quads(None, SKOS.narrower, None):
        if isinstance(s, URIRef) and isinstance(o, URIRef) and s != o:
            parents[o].add(s)
            concepts.update((s, o))

    # --- Collect schemes and membership ---
    schemes = {s for s, _, _, _ in quads(None, RDF.type, SKOS.ConceptScheme)
               if isinstance(s, URIRef)}
    in_scheme = defaultdict(set)    # concept -> schemes
    scheme_tops = defaultdict(set)  # scheme -> explicitly declared top concepts

    def add_membership(concept, scheme, top=False):
        if isinstance(concept, URIRef) and isinstance(scheme, URIRef):
            concepts.add(concept)
            schemes.add(scheme)
            in_scheme[concept].add(scheme)
            if top:
                scheme_tops[scheme].add(concept)

    for c, _, s, _ in quads(None, SKOS.inScheme, None):
        add_membership(c, s)
    for c, _, s, _ in quads(None, SKOS.topConceptOf, None):
        add_membership(c, s, top=True)
    for s, _, c, _ in quads(None, SKOS.hasTopConcept, None):
        add_membership(c, s, top=True)

    # A resource is either a scheme or a concept in the tree, never both
    concepts -= schemes
    concepts = {c for c in concepts if not is_deprecated(dataset, c)}

    if not concepts:
        return {"hierarchy": [], "concept_count": 0, "scheme_count": len(schemes)}

    # Restrict links to concepts that survived filtering
    for c in list(parents):
        parents[c] &= concepts
    children = defaultdict(set)
    for c in concepts:
        for p in parents[c]:
            children[p].add(c)

    # --- Per-resource display info ---
    labels = {r: get_skos_label(dataset, r) for r in concepts | schemes}

    def sort_key(uri):
        return (labels.get(uri, str(uri)).lower(), str(uri))

    def refs(uris):
        return [{"uri": str(u), "label": labels.get(u, _local_name(str(u)))}
                for u in sorted(uris, key=sort_key)]

    def describe(res, node_type):
        typed = sorted({_graph_id(ctx) for _, _, _, ctx in quads(res, RDF.type, None)})
        described = typed or sorted({_graph_id(ctx) for _, _, _, ctx in quads(res, None, None)})
        if described:
            graph_source, is_inferred = described[0], False
        else:
            # Only ever referenced, never described: group by namespace like external classes
            graph_source, is_inferred = guess_namespace_and_label(str(res))[0], True

        annotations = [a for a in get_annotations(dataset, res)
                       if a["property_uri"] not in _SKOS_NAV_PREDICATES]
        related = set()
        if node_type == "concept":
            related = {o for _, _, o, _ in quads(res, SKOS.related, None)}
            related |= {s for s, _, _, _ in quads(None, SKOS.related, res)}
            related = {r for r in related if r in concepts and r != res}

        return {
            "uri": str(res),
            "label": labels[res],
            "node_type": node_type,
            "children": [],
            "properties": [],
            "annotations": annotations,
            "graph_source": graph_source,
            "is_inferred": is_inferred,
            "broader": refs(parents[res]) if node_type == "concept" else [],
            "related": refs(related),
            "schemes": refs(in_scheme[res] & schemes) if node_type == "concept" else [],
            "types": [{"uri": str(t), "label": get_label_from_dataset(dataset, t)}
                      for t in sorted({o for _, _, o, _ in quads(res, RDF.type, None)
                                       if isinstance(o, URIRef)}, key=str)],
        }

    base = {c: describe(c, "concept") for c in concepts}
    base.update({s: describe(s, "scheme") for s in schemes})

    # --- Assemble the tree ---
    reached = set()

    def subtree(uri, ancestors=frozenset()):
        """Fresh node per placement, so polyhierarchy and cycle cuts stay correct."""
        reached.add(uri)
        node = dict(base[uri])
        path = ancestors | {uri}
        node["children"] = [subtree(child, path)
                            for child in sorted(children[uri], key=sort_key)
                            if child not in path]
        return node

    top_concepts = [c for c in concepts if not parents[c]]

    roots = []
    scheme_nodes = {}
    for s in sorted(schemes, key=sort_key):
        tops = {c for c in scheme_tops[s] if c in concepts}
        tops |= {c for c in top_concepts if s in in_scheme[c]}
        node = dict(base[s])
        node["children"] = [subtree(c, frozenset({s})) for c in sorted(tops, key=sort_key)]
        scheme_nodes[s] = node
        roots.append(node)

    no_scheme = [c for c in top_concepts if not in_scheme[c]]
    orphan_roots = [subtree(c) for c in sorted(no_scheme, key=sort_key)]

    # Concepts caught in a broader/narrower cycle have no parent-free entry
    # point; give each unreached one its own placement.
    while True:
        remaining = concepts - reached
        if not remaining:
            break
        c = min(remaining, key=sort_key)
        print(f"SKOS: {c} is only reachable through a cycle; placing it at top level",
              file=sys.stderr)
        member_of = sorted(in_scheme[c] & schemes, key=sort_key)
        if member_of:
            scheme_nodes[member_of[0]]["children"].append(subtree(c))
        else:
            orphan_roots.append(subtree(c))

    if not schemes:
        roots = orphan_roots
    elif orphan_roots:
        roots.append({
            "uri": SKOS_NO_SCHEME_URI,
            "label": "[No scheme]",
            "node_type": "group",
            "children": orphan_roots,
            "properties": [],
            "annotations": [],
            "graph_source": "synthetic",
            "is_inferred": False,
            "broader": [],
            "related": [],
            "schemes": [],
        })

    print(f"SKOS: {len(concepts)} concepts, {len(schemes)} schemes, {len(roots)} roots",
          file=sys.stderr)
    return {"hierarchy": roots, "concept_count": len(concepts), "scheme_count": len(schemes)}
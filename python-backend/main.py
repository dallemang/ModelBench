#!/usr/bin/env python3
"""
RDF Backend for OntoBench - loads and manages RDF graphs using rdflib
"""

import sys
import json
import os
import re
import uuid
from collections import Counter
from urllib.parse import quote
from rdflib import Graph, Dataset, Namespace, URIRef, Literal, BNode
from rdflib.namespace import RDF, RDFS, OWL, SKOS, XSD
from rdflib.plugins.sparql.algebra import translateQuery, traverse
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue
from rdflib.util import guess_format

# Import hierarchy building functions
from hierarchy import (
    ClassExpressionReader,
    LABEL_PREDICATES,
    build_class_hierarchy_from_dataset,
    build_import_hierarchy_from_dataset,
    build_skos_hierarchy_from_dataset,
    get_label,
    get_label_from_dataset
)

# Explorer style vocabulary, described in ontology/ms.ttl
MS = Namespace("https://www.workingontologist.com/ModelBench/")

RDF_EXTENSIONS = {'.ttl', '.owl', '.rdf', '.n3', '.nt'}

# Global dataset storage
current_dataset = None
current_file_path = None
current_base_uri = None

# Global namespace registry (prefix -> namespace_uri)
global_namespaces = {}
namespace_conflicts = []  # List of conflict messages

def register_namespaces_from_graph(graph, source_description=""):
    """Register namespaces from a graph, detecting conflicts"""
    global global_namespaces, namespace_conflicts
    
    for prefix, namespace in graph.namespaces():
        prefix_str = str(prefix)
        namespace_str = str(namespace)
        
        if prefix_str in global_namespaces:
            if global_namespaces[prefix_str] != namespace_str:
                # Conflict detected!
                conflict_msg = f"Namespace conflict: prefix '{prefix_str}' maps to both '{global_namespaces[prefix_str]}' and '{namespace_str}' {source_description}"
                namespace_conflicts.append(conflict_msg)
                print(f"WARNING: {conflict_msg}", file=sys.stderr)
                # Keep the first definition
            # else: same prefix->namespace mapping, no problem
        else:
            # New prefix, register it
            global_namespaces[prefix_str] = namespace_str

def clear_namespace_registry():
    """Clear the global namespace registry (for new file loads)"""
    global global_namespaces, namespace_conflicts
    global_namespaces = {}
    namespace_conflicts = []

def get_global_namespaces():
    """Get the current global namespace registry"""
    return global_namespaces, namespace_conflicts

def clear_dataset():
    """Clear the current dataset and start fresh"""
    global current_dataset, current_file_path, current_base_uri
    current_dataset = None
    current_file_path = None
    current_base_uri = None
    clear_namespace_registry()
    print("DEBUG: Dataset cleared", file=sys.stderr)

def is_dataset_loaded():
    return current_dataset is not None


def find_triples(pattern):
    """The triples (s, p, o) that match a pattern, in all graphs, each once. None matches anything."""
    if current_dataset is None:
        return
    seen = set()
    for s, p, o, _ in current_dataset.quads((*pattern, None)):
        if (s, p, o) not in seen:
            seen.add((s, p, o))
            yield s, p, o


def get_requested_plugins():
    """The names of the plug-ins that the loaded files ask for with ms:plugin."""
    return sorted({str(name) for _, _, name in find_triples((None, MS.plugin, None))})


def get_skos_hierarchy():
    """SKOS concept hierarchy for the current dataset.

    Returns {"error": ...} when nothing is loaded; otherwise
    {"success": True, "hierarchy": [...], "concept_count": n, "scheme_count": m}.
    """
    if current_dataset is None:
        return {"error": "No dataset currently loaded"}
    return {"success": True, **build_skos_hierarchy_from_dataset(current_dataset)}

def build_ontology_context_for_ai():
    """Build ontology context from the loaded dataset for AI"""
    global current_dataset, current_file_path, current_base_uri, global_namespaces
    
    if current_dataset is None:
        return None
    
    try:
        print("DEBUG: Starting ontology context build in main.py", file=sys.stderr)
        print(f"DEBUG: current_dataset = {current_dataset}", file=sys.stderr)
        # Serialize the entire dataset to TTL format by merging all graphs
        merged_graph = Graph()
        
        print("DEBUG: Merging graphs", file=sys.stderr)
        # Add all triples from all graphs in the dataset to the merged graph
        graph_count = 0
        triple_count = 0
        for graph in current_dataset.graphs():
            graph_count += 1
            for triple in graph:
                triple_count += 1
                merged_graph.add(triple)
                # Add progress logging for large datasets
                if triple_count % 10000 == 0:
                    print(f"DEBUG: Processed {triple_count} triples from {graph_count} graphs", file=sys.stderr)
        
        print(f"DEBUG: Merged {triple_count} triples from {graph_count} graphs", file=sys.stderr)
        
        # Copy namespaces to the merged graph
        if global_namespaces:
            for prefix, namespace in global_namespaces.items():
                merged_graph.bind(prefix, namespace)
        
        # Serialize to TTL format
        print("DEBUG: Serializing to TTL", file=sys.stderr)
        ontology_ttl = merged_graph.serialize(format='turtle')
        
        # Check if the serialized ontology is too large (> 50KB)
        if len(ontology_ttl) > 50000:
            print(f"Warning: Ontology TTL is {len(ontology_ttl)} bytes, falling back to summary", file=sys.stderr)
            # Fall back to summary statistics instead of full TTL
            return build_ontology_summary_for_ai()
        
        print(f"DEBUG: Ontology TTL built, size: {len(ontology_ttl)} bytes", file=sys.stderr)
        return ontology_ttl
        
    except Exception as e:
        print(f"ERROR building AI context: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return None

def build_ontology_summary_for_ai():
    """Build a summary of the ontology for AI when full TTL is too large"""
    global current_dataset, current_file_path, current_base_uri, global_namespaces
    
    if current_dataset is None:
        return None
    
    try:
        # Get basic stats
        main_graph = current_dataset.graph(URIRef(current_base_uri))
        triples_count = len(main_graph)
        
        # Count classes and properties across all graphs
        classes = set()
        object_properties = set()
        datatype_properties = set()
        
        for graph in current_dataset.graphs():
            graph_classes = set(graph.subjects(RDF.type, OWL.Class)) | set(graph.subjects(RDF.type, RDFS.Class))
            classes.update({cls for cls in graph_classes if not isinstance(cls, BNode)})
            
            graph_obj_props = set(graph.subjects(RDF.type, OWL.ObjectProperty))
            object_properties.update({prop for prop in graph_obj_props if not isinstance(prop, BNode)})
            
            graph_data_props = set(graph.subjects(RDF.type, OWL.DatatypeProperty))
            datatype_properties.update({prop for prop in graph_data_props if not isinstance(prop, BNode)})
        
        # Build summary
        summary = f"Ontology Summary:\n"
        summary += f"File: {current_file_path}\n"
        summary += f"Base URI: {current_base_uri}\n"
        summary += f"Classes: {len(classes)}\n"
        summary += f"Object Properties: {len(object_properties)}\n"
        summary += f"Datatype Properties: {len(datatype_properties)}\n"
        summary += f"Total Properties: {len(object_properties) + len(datatype_properties)}\n"
        summary += f"Triples in main graph: {triples_count}\n"
        summary += f"Total graphs in dataset: {len(list(current_dataset.graphs()))}\n"
        
        if global_namespaces:
            summary += f"\nNamespaces:\n"
            for prefix, uri in list(global_namespaces.items())[:10]:  # Limit to first 10
                summary += f"- {prefix}: {uri}\n"
        
        if classes:
            sample_classes = [str(cls) for cls in list(classes)[:10]]
            summary += f"\nSample Classes: {', '.join(sample_classes)}\n"
        
        if object_properties or datatype_properties:
            all_props = list(object_properties) + list(datatype_properties)
            sample_props = [str(prop) for prop in all_props[:10]]
            summary += f"\nSample Properties: {', '.join(sample_props)}\n"
        
        return summary
        
    except Exception as e:
        print(f"ERROR building AI summary: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return None

def scan_for_base_declaration(file_path, max_lines=500):
    """Scan file header for @base or @prefix : declarations"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            for i, line in enumerate(f):
                if i > max_lines:
                    break
                
                line = line.strip()
                
                # Turtle @base declaration
                if line.startswith('@base'):
                    # @base <http://example.org/ontology#> .
                    match = re.search(r'@base\s+<([^>]+)>', line)
                    if match:
                        return match.group(1)
                
                # Turtle default prefix
                if line.startswith('@prefix :'):
                    # @prefix : <http://example.org/ontology#> .
                    match = re.search(r'@prefix\s*:\s*<([^>]+)>', line)
                    if match:
                        return match.group(1)
                        
                # SPARQL-style BASE
                if line.upper().startswith('BASE'):
                    match = re.search(r'BASE\s+<([^>]+)>', line, re.IGNORECASE)
                    if match:
                        return match.group(1)
                        
    except Exception as e:
        print(f"Warning: Could not scan file header: {e}", file=sys.stderr)
    
    return None

def find_base_uri_from_graph(graph):
    """Find base URI from parsed graph (fallback method)"""
    # Look for owl:Ontology (most reliable)
    ontologies = list(graph.subjects(RDF.type, OWL.Ontology))
    if ontologies:
        return str(ontologies[0])
    
    # Look for default namespace in prefixes  
    for prefix, namespace in graph.namespaces():
        if prefix == '' or prefix is None:
            return str(namespace)
    
    return None

def find_base_uri(file_path, graph=None):
    """Find base URI by checking @base first, then owl:Ontology"""
    
    # Step 1: Look for @base in file header (most authoritative)
    base_from_header = scan_for_base_declaration(file_path)
    if base_from_header:
        return base_from_header
    
    # Step 2: If no @base, look in parsed graph for owl:Ontology
    if graph:
        base_from_graph = find_base_uri_from_graph(graph)
        if base_from_graph:
            return base_from_graph
    
    return None

def load_into_dataset_with_base_detection(file_path, target_dataset=None):
    """Load file into dataset with proper base URI detection"""
    
    # 1. First scan header for @base (most authoritative)
    base_uri = scan_for_base_declaration(file_path)
    
    # 2. Use provided dataset or create new one
    if target_dataset is None:
        dataset = Dataset()
    else:
        dataset = target_dataset
    
    if base_uri:
        # We know the base URI, parse directly into correctly named graph
        final_graph = dataset.graph(URIRef(base_uri))
        try:
            # Clear existing graph if it exists (rewrite behavior)
            final_graph.remove((None, None, None))
            final_graph.parse(file_path)
        except Exception as e:
            raise
    else:
        # No @base found, need to parse first to find owl:Ontology
        # Use a temporary approach but minimize memory impact
        temp_name = URIRef(f"temp://{uuid.uuid4()}")
        
        try:
            temp_graph = dataset.graph(temp_name)
            temp_graph.parse(file_path)
            
            # Find base URI from parsed graph
            base_uri = find_base_uri_from_graph(temp_graph)
            
            # If still no base URI, use file-based fallback
            if not base_uri:
                base_uri = f"file://{os.path.abspath(file_path)}"
            
            # Move data to correctly named graph, clearing existing if present
            final_graph = dataset.graph(URIRef(base_uri))
            final_graph.remove((None, None, None))  # Clear existing graph
            for triple in temp_graph:
                final_graph.add(triple)
            
            dataset.remove_graph(temp_name)
            
        except Exception as e:
            raise
    
    return dataset, base_uri




def extract_ontology_uri_from_file(file_path):
    """Extract the URI that identifies this file, for the URI map.

    Priority:
      1. @base declaration (most common in OWL Turtle files, present regardless
         of whether owl:Ontology is declared)
      2. Full-URI owl:Ontology subject in Turtle
      3. rdf:about on owl:Ontology in RDF/XML
    """
    # 1. @base is the authoritative self-identifier for Turtle ontology files
    base = scan_for_base_declaration(file_path)
    if base:
        return base

    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read(50000)
        # 2. Turtle: <URI> a owl:Ontology
        m = re.search(r'<([^>]+)>\s+(?:a\s+owl:Ontology|rdf:type\s+owl:Ontology)', content)
        if m:
            return m.group(1)
        # 3. RDF/XML: <owl:Ontology rdf:about="URI"
        m = re.search(r'<owl:Ontology[^>]*rdf:about=["\']([^"\']+)["\']', content)
        if m:
            return m.group(1)
    except Exception as e:
        print(f"Warning: could not extract ontology URI from {file_path}: {e}", file=sys.stderr)
    return None


def is_view_file(file_name):
    """True for *.view.ttl and the like: RDF about how to show the data, not part of it."""
    stem, ext = os.path.splitext(file_name.lower())
    return ext in RDF_EXTENSIONS and stem.endswith('.view')


def find_view_files(temp_dir):
    """All view files in the directory tree, in path order."""
    return sorted(os.path.join(root, fname)
                  for root, dirs, files in os.walk(temp_dir)
                  for fname in files if is_view_file(fname))


def build_ontology_uri_map(temp_dir):
    """Scan the RDF files in temp_dir, except view files, and return {ontology_uri → file_path}."""
    uri_map = {}
    scanned = 0
    for root, dirs, files in os.walk(temp_dir):
        for fname in files:
            if os.path.splitext(fname)[1].lower() in RDF_EXTENSIONS and not is_view_file(fname):
                fpath = os.path.join(root, fname)
                scanned += 1
                uri = extract_ontology_uri_from_file(fpath)
                if uri:
                    uri_map[uri] = fpath
    print(f"URI map: scanned {scanned} RDF files, built {len(uri_map)} entries", file=sys.stderr)
    for uri, path in list(uri_map.items())[:5]:
        print(f"  URI map sample: {uri} → {os.path.basename(path)}", file=sys.stderr)
    return uri_map


def find_entry_point(temp_dir):
    """Find core/ontology.ttl anywhere in the directory tree."""
    for root, dirs, files in os.walk(temp_dir):
        if os.path.basename(root).lower() == 'core' and 'ontology.ttl' in files:
            candidate = os.path.join(root, 'ontology.ttl')
            print(f"Entry point: {candidate}", file=sys.stderr)
            return candidate
    return None


def find_root_ontology_files(uri_map):
    """Files in the URI map whose ontology no other file in the folder imports.

    These are the candidate entry points when there is no core/ontology.ttl.
    Each file is parsed to read its owl:imports, so this costs one extra parse
    per RDF file.
    """
    def norm(uri):
        return uri.rstrip('/#')

    imported = set()
    for uri, path in uri_map.items():
        try:
            g = Graph()
            g.parse(path)
        except Exception as e:
            print(f"Entry point scan: could not parse {path}: {e}", file=sys.stderr)
            continue
        for imp in g.objects(None, OWL.imports):
            if not isinstance(imp, BNode) and norm(str(imp)) != norm(uri):
                imported.add(norm(str(imp)))

    roots = sorted(path for uri, path in uri_map.items() if norm(uri) not in imported)
    print(f"Entry point scan: {len(roots)} root ontology file(s): "
          f"{[os.path.basename(p) for p in roots]}", file=sys.stderr)
    return roots


def load_rdf_directory(temp_dir):
    """Load an ontology from an uploaded directory tree.

    The entry point is core/ontology.ttl if the folder has one. Otherwise it is
    the single ontology in the folder that no other file imports (for example a
    master file that imports everything else).

    View files (*.view.ttl) are loaded as well, each into its own graph. They
    need no import, and are never the entry point.
    """
    uri_map = build_ontology_uri_map(temp_dir)
    entry_file = find_entry_point(temp_dir)
    if entry_file is None:
        roots = find_root_ontology_files(uri_map)
        if len(roots) == 1:
            entry_file = roots[0]
            print(f"Entry point (only ontology not imported by another file): {entry_file}",
                  file=sys.stderr)
        elif not roots:
            return {"error": "No entry point found: no core/ontology.ttl, and every ontology "
                             "in the folder is imported by another one (or none declares an "
                             "ontology IRI)."}
        else:
            names = ", ".join(os.path.relpath(p, temp_dir) for p in roots)
            return {"error": f"No entry point found: no core/ontology.ttl, and {len(roots)} "
                             f"ontologies are not imported by any other file ({names}). Add a "
                             f"core/ontology.ttl that imports the ones you want, or a master "
                             f"file that imports all of them."}
    result = load_rdf_file(entry_file, uri_map=uri_map)
    if "error" in result:
        return result
    result['view_files'] = [load_view_file(path, temp_dir) for path in find_view_files(temp_dir)]
    result['total_graphs'] = len(list(current_dataset.graphs()))
    result['total_triples'] = sum(len(g) for g in current_dataset.graphs())
    result['uri_map_size'] = len(uri_map)
    result['uri_map_sample'] = list(uri_map.keys())[:10]
    result['entry_file'] = entry_file
    return result


def load_view_file(file_path, temp_dir):
    """Add one view file from an uploaded directory to the current dataset."""
    with open(file_path, 'rb') as f:
        return update_view_file(os.path.relpath(file_path, temp_dir), f.read())


def update_view_file(name, content):
    """Replace a view file's triples in the current dataset, or remove them if content is None.

    A broken file is reported, not fatal, and leaves its earlier triples in place.
    `name` is the file's path from the loaded folder, starting with the folder's name.
    """
    name = name.replace(os.sep, '/')
    # Named after the file, so it can never replace the graph of the data it styles
    graph_uri = URIRef(f"urn:ontobench:view:{quote(name)}")
    if content is None:
        current_dataset.remove_graph(graph_uri)
        return {"file": name, "deleted": True}
    try:
        view = Graph()
        view.parse(data=content, format=guess_format(name) or 'turtle')
    except Exception as e:
        print(f"Could not load view file {name}: {e}", file=sys.stderr)
        # rdflib's Turtle errors also quote the file as raw bytes; keep the line and the reason
        turtle_error = re.match(r'at line (\d+) of <.*?>:\s*Bad syntax \((.*)\) at ', str(e), re.S)
        return {"file": name, "error": "line {}: {}".format(*turtle_error.groups()) if turtle_error else str(e)}
    graph = current_dataset.graph(graph_uri)
    graph.remove((None, None, None))
    for triple in view:
        graph.add(triple)
    register_namespaces_from_graph(view, f"(view file: {name})")
    return {"file": name, "triples_count": len(view)}


def find_owl_imports(graph):
    """Find all owl:imports statements in the graph"""
    imports = []
    for subj, pred, obj in graph.triples((None, OWL.imports, None)):
        if not isinstance(obj, BNode):
            imports.append(str(obj))
    return imports

def resolve_relative_import_path(base_file_path, base_uri, import_uri):
    """Resolve relative import path for same-domain imports"""
    
    # Parse URIs to get components
    from urllib.parse import urlparse
    base_parsed = urlparse(base_uri)
    import_parsed = urlparse(import_uri)
    
    # Check if same domain
    if base_parsed.netloc != import_parsed.netloc or base_parsed.scheme != import_parsed.scheme:
        return None, f"Different domain: {base_parsed.netloc} vs {import_parsed.netloc}"
    
    # Get paths without leading slash
    base_path = base_parsed.path.strip('/')
    import_path = import_parsed.path.strip('/')
    
    # Find common prefix
    base_parts = base_path.split('/')
    import_parts = import_path.split('/')
    
    # Both URIs represent ontologies, so we compare their directory paths
    # Get the directory portion of each URI path (remove the last part which is the ontology name)
    base_dir_parts = base_parts[:-1] if base_parts else []
    import_dir_parts = import_parts[:-1] if import_parts else []
    import_name = import_parts[-1] if import_parts else ''
    
    # Find common prefix length between directories
    common_len = 0
    for i in range(min(len(base_dir_parts), len(import_dir_parts))):
        if base_dir_parts[i] == import_dir_parts[i]:
            common_len += 1
        else:
            break
    
    # Calculate relative path from base directory to import directory
    up_levels = len(base_dir_parts) - common_len
    relative_parts = ['..'] * up_levels
    
    # Go down to import directory, then add the import name
    relative_parts.extend(import_dir_parts[common_len:])
    relative_parts.append(import_name)
    
    relative_path = '/'.join(relative_parts)
    
    # Resolve against base file directory
    base_dir = os.path.dirname(base_file_path)
    resolved_path = os.path.normpath(os.path.join(base_dir, relative_path))
    
    return resolved_path, None

def fetch_rdf_from_uri(uri, timeout=30):
    """Fetch an RDF document from a URI via HTTP, returning (content, content_type, error).

    Tries Turtle first, then RDF/XML as fallback, following redirects.
    Returns (content_bytes, content_type_str, None) on success, or (None, None, error_str) on failure.
    """
    import requests

    accept = "text/turtle, application/rdf+xml;q=0.9, application/n-triples;q=0.8, */*;q=0.5"
    try:
        response = requests.get(uri, headers={"Accept": accept}, timeout=timeout,
                                allow_redirects=True)
        response.raise_for_status()
        content_type = response.headers.get("Content-Type", "").split(";")[0].strip()
        return response.content, content_type, None
    except requests.exceptions.Timeout:
        return None, None, f"Timeout after {timeout}s fetching {uri}"
    except requests.exceptions.ConnectionError as e:
        return None, None, f"Connection error fetching {uri}: {e}"
    except requests.exceptions.HTTPError as e:
        return None, None, f"HTTP {e.response.status_code} fetching {uri}"
    except Exception as e:
        return None, None, f"Error fetching {uri}: {e}"


def resolve_import_url_relative_to_fetch(fetch_url, base_ontology_uri, import_uri):
    """When FYN fails, try to resolve import_uri relative to fetch_url.

    The ontology at fetch_url declared base_ontology_uri as its identity, and
    import_uri is relative to that identity. We compute the path from
    base_ontology_uri's directory to import_uri, then apply it to fetch_url's
    directory. Returns a list of candidate URLs to try (with/without extensions).

    Example:
      fetch_url         = https://raw.github.com/.../ontology/AboutCDMC.ttl
      base_ontology_uri = https://spec.edmcouncil.org/cdmc/ontology/AboutCDMC
      import_uri        = https://spec.edmcouncil.org/cdmc/ontology/Classification/DataClassification
      → tries https://raw.github.com/.../ontology/Classification/DataClassification
               https://raw.github.com/.../ontology/Classification/DataClassification.ttl
               https://raw.github.com/.../ontology/Classification/DataClassification.rdf
    """
    from urllib.parse import urlparse, urljoin

    try:
        base_parsed  = urlparse(base_ontology_uri)
        import_parsed = urlparse(import_uri)

        # Only makes sense when both URIs share the same scheme+host
        if base_parsed.scheme != import_parsed.scheme or base_parsed.netloc != import_parsed.netloc:
            return []

        # Directory of the base ontology URI
        base_dir = base_parsed.path.rstrip('/').rsplit('/', 1)[0] + '/'

        # Path of the import relative to base_dir
        import_path = import_parsed.path
        if not import_path.startswith(base_dir):
            return []
        relative = import_path[len(base_dir):]

        # Apply relative path to fetch_url's directory
        fetch_dir = fetch_url.rstrip('/').rsplit('/', 1)[0] + '/'
        candidate_base = fetch_dir + relative

        return [candidate_base, candidate_base + '.ttl', candidate_base + '.rdf']
    except Exception:
        return []


def content_type_to_rdflib_format(content_type, url=None):
    """Map HTTP Content-Type to rdflib format string.

    Falls back to URL file extension when Content-Type is ambiguous (e.g.
    GitHub raw serving .ttl files as text/plain).
    """
    mapping = {
        "text/turtle": "turtle",
        "application/x-turtle": "turtle",
        "application/rdf+xml": "xml",
        "application/xml": "xml",
        "text/xml": "xml",
        "application/n-triples": "nt",
        "application/ld+json": "json-ld",
    }
    if content_type in mapping:
        return mapping[content_type]

    # Content-Type is ambiguous (text/plain, octet-stream, etc.) — try URL extension
    if url:
        lower = url.split("?")[0].lower()
        if lower.endswith(".ttl"):
            return "turtle"
        if lower.endswith(".rdf") or lower.endswith(".owl"):
            return "xml"
        if lower.endswith(".nt"):
            return "nt"
        if lower.endswith(".jsonld") or lower.endswith(".json"):
            return "json-ld"
        if lower.endswith(".n3"):
            return "n3"

    return "turtle"  # default guess


def load_imports_recursive(dataset, main_source, main_base_uri, loaded_uris=None, fetch_url=None, uri_map=None):
    """Recursively load imports for a dataset.

    main_source: file path (str) if loaded from disk, or None if loaded via HTTP.
    main_base_uri: the ontology URI used as the named graph identifier.
    fetch_url: the actual URL used to fetch main_base_uri (may differ from
               main_base_uri when loaded via a mirror like GitHub raw).
    uri_map: {ontology_uri → local_file_path} built from uploaded directory.

    Resolution order for each owl:imports URI:
      0. URI map lookup — local file whose owl:Ontology IRI matches (directory upload)
      1. Local file relative to main_source (if main_source is a file path)
      2. Follow Your Nose — fetch import_uri directly via HTTP
      3. If FYN fails and fetch_url is set — resolve import relative to fetch_url
         (handles mirrors like GitHub raw where FYN doesn't work)
    """

    if loaded_uris is None:
        loaded_uris = set()

    if main_base_uri in loaded_uris:
        return []

    loaded_uris.add(main_base_uri)

    main_graph = dataset.graph(URIRef(main_base_uri))
    imports = find_owl_imports(main_graph)

    import_results = []

    for import_uri in imports:
        import_info = {
            "import_uri": import_uri,
            "status": "pending",
            "resolution": None,
            "file_path": None,
            "fetch_url": None,
            "base_uri": None,
            "error": None,
            "nested_imports": []
        }

        try:
            if import_uri in loaded_uris:
                import_info["status"] = "already_loaded"
                import_info["base_uri"] = import_uri
                import_results.append(import_info)
                continue

            actual_file_path = None

            # --- Step 0: URI map lookup (directory upload) ---
            if uri_map:
                # Try exact match, then with/without trailing slash
                _hit = (uri_map.get(import_uri)
                        or uri_map.get(import_uri.rstrip('/'))
                        or uri_map.get(import_uri + '/'))
                if _hit:
                    actual_file_path = _hit
                    import_info["resolution"] = "uri_map"
                    print(f"URI map hit: {import_uri} → {os.path.basename(actual_file_path)}", file=sys.stderr)
                else:
                    print(f"URI map miss: {import_uri}", file=sys.stderr)

            # --- Step 1: Local file resolution ---
            if actual_file_path is None and main_source is not None:
                resolved_path, error = resolve_relative_import_path(main_source, main_base_uri, import_uri)
                if not error:
                    if os.path.exists(resolved_path):
                        actual_file_path = resolved_path
                    else:
                        for ext in ['.ttl', '.rdf']:
                            test_path = resolved_path + ext
                            if os.path.exists(test_path):
                                actual_file_path = test_path
                                break

            if actual_file_path is not None:
                # --- Load from local file ---
                if import_info["resolution"] is None:
                    import_info["resolution"] = "local_file"
                import_info["file_path"] = actual_file_path
                import_info["base_uri"] = import_uri

                import_graph = dataset.graph(URIRef(import_uri))
                import_graph.remove((None, None, None))
                import_graph.parse(actual_file_path)
                register_namespaces_from_graph(import_graph, f"(import: {actual_file_path})")

                import_info["status"] = "loaded"
                import_info["triples_count"] = len(import_graph)

                nested_imports = load_imports_recursive(
                    dataset, actual_file_path, import_uri, loaded_uris, uri_map=uri_map)
                import_info["nested_imports"] = nested_imports
                import_results.append(import_info)
                continue

            if not (import_uri.startswith("http://") or import_uri.startswith("https://")):
                import_info["status"] = "file_not_found"
                import_info["error"] = f"Not found locally and not an HTTP URI: {import_uri}"
                import_results.append(import_info)
                continue

            # --- Step 2: Follow Your Nose ---
            print(f"FYN: fetching {import_uri}", file=sys.stderr)
            content, content_type, fetch_error = fetch_rdf_from_uri(import_uri)

            # Treat HTML responses as FYN failure (server ignoring Accept header)
            if not fetch_error and content_type in ('text/html', 'application/xhtml+xml'):
                fetch_error = f"FYN returned HTML (server does not support content negotiation)"

            # --- Step 3: FYN failed — try relative URL from fetch_url ---
            actual_fetch_url = import_uri  # track where we actually got the content
            if fetch_error and fetch_url:
                candidates = resolve_import_url_relative_to_fetch(
                    fetch_url, main_base_uri, import_uri)
                for candidate in candidates:
                    print(f"FYN fallback: trying {candidate}", file=sys.stderr)
                    content, content_type, fetch_error = fetch_rdf_from_uri(candidate)
                    if not fetch_error:
                        actual_fetch_url = candidate
                        break

            if fetch_error:
                import_info["status"] = "fetch_failed"
                import_info["error"] = fetch_error
                import_results.append(import_info)
                continue

            rdf_format = content_type_to_rdflib_format(content_type, actual_fetch_url)
            import_graph = dataset.graph(URIRef(import_uri))
            import_graph.remove((None, None, None))
            import_graph.parse(data=content, format=rdf_format, publicID=import_uri)
            register_namespaces_from_graph(import_graph, f"(fetched: {actual_fetch_url})")

            import_info["status"] = "fetched"
            import_info["resolution"] = "url_heuristic" if actual_fetch_url != import_uri else "fyn"
            import_info["fetch_url"] = actual_fetch_url
            import_info["base_uri"] = import_uri
            import_info["triples_count"] = len(import_graph)

            nested_imports = load_imports_recursive(
                dataset, None, import_uri, loaded_uris, fetch_url=actual_fetch_url, uri_map=uri_map)
            import_info["nested_imports"] = nested_imports
            import_results.append(import_info)

        except Exception as e:
            import_info["status"] = "error"
            import_info["error"] = str(e)
            import_results.append(import_info)

    return import_results

def load_rdf_uri(uri):
    """Load an RDF document from a URI (HTTP/HTTPS) into the dataset, following imports via FYN."""
    global current_dataset, current_file_path, current_base_uri

    print(f"DEBUG: load_rdf_uri called with: {uri}", file=sys.stderr)

    try:
        content, content_type, fetch_error = fetch_rdf_from_uri(uri)
        if fetch_error:
            return {"error": fetch_error}

        if current_dataset is None:
            clear_namespace_registry()
            current_dataset = Dataset()

        rdf_format = content_type_to_rdflib_format(content_type, uri)
        main_graph = current_dataset.graph(URIRef(uri))
        main_graph.remove((None, None, None))
        main_graph.parse(data=content, format=rdf_format, publicID=uri)

        # Detect actual ontology URI from graph (may differ from request URI after redirects)
        ontology_uris = list(main_graph.subjects(RDF.type, OWL.Ontology))
        base_uri = str(ontology_uris[0]) if ontology_uris else uri

        # If the ontology declares a different URI, re-key the graph
        if base_uri != uri:
            target_graph = current_dataset.graph(URIRef(base_uri))
            target_graph.remove((None, None, None))
            for triple in main_graph:
                target_graph.add(triple)
            current_dataset.remove_graph(URIRef(uri))
            main_graph = target_graph

        register_namespaces_from_graph(main_graph, f"(fetched: {uri})")

        current_file_path = None   # no local file
        current_base_uri = base_uri

        print(f"DEBUG: Fetched {len(main_graph)} triples, base_uri={base_uri}", file=sys.stderr)

        # Recursively follow imports via FYN (main_source=None → always HTTP)
        import_results = load_imports_recursive(current_dataset, None, base_uri, fetch_url=uri)

        # Gather stats
        classes, object_properties, datatype_properties = set(), set(), set()
        for graph in current_dataset.graphs():
            classes.update(s for s in graph.subjects(RDF.type, OWL.Class) if not isinstance(s, BNode))
            classes.update(s for s in graph.subjects(RDF.type, RDFS.Class) if not isinstance(s, BNode))
            object_properties.update(s for s in graph.subjects(RDF.type, OWL.ObjectProperty) if not isinstance(s, BNode))
            datatype_properties.update(s for s in graph.subjects(RDF.type, OWL.DatatypeProperty) if not isinstance(s, BNode))

        total_graphs = len(list(current_dataset.graphs()))
        total_triples = sum(len(g) for g in current_dataset.graphs())

        class_hierarchy = build_class_hierarchy_from_dataset(current_dataset)

        return {
            "success": True,
            "file_path": uri,
            "base_uri": base_uri,
            "file_size": len(content),
            "triples_count": len(main_graph),
            "namespaces_count": len(global_namespaces),
            "namespaces": global_namespaces,
            "namespace_conflicts": namespace_conflicts,
            "classes_count": len(classes),
            "properties_count": len(object_properties) + len(datatype_properties),
            "object_properties_count": len(object_properties),
            "datatype_properties_count": len(datatype_properties),
            "classes": [str(c) for c in list(classes)[:10]],
            "properties": [str(p) for p in list(object_properties | datatype_properties)[:10]],
            "class_hierarchy": class_hierarchy,
            "imports": import_results,
            "imports_count": len(import_results),
            "loaded_graphs": [str(g.identifier) for g in current_dataset.graphs()],
            "total_graphs": total_graphs,
            "total_triples": total_triples,
        }

    except Exception as e:
        import traceback
        traceback.print_exc(file=sys.stderr)
        return {"error": f"Failed to load RDF from URI: {str(e)}"}


def load_rdf_file(file_path, uri_map=None):
    """Load an RDF file into a dataset and return statistics"""
    global current_dataset, current_file_path, current_base_uri
    
    print(f"DEBUG: load_rdf_file called with: {file_path}", file=sys.stderr)

    # If given a URL, delegate to URI loader
    if file_path.startswith("http://") or file_path.startswith("https://"):
        return load_rdf_uri(file_path)

    try:
        if not os.path.exists(file_path):
            return {"error": "File does not exist"}
        
        # Initialize dataset if not exists, otherwise add to existing
        if current_dataset is None:
            print("DEBUG: Creating new dataset", file=sys.stderr)
            clear_namespace_registry()
            dataset = Dataset()
            current_dataset = dataset
        else:
            print("DEBUG: Adding to existing dataset", file=sys.stderr)
            dataset = current_dataset
        
        # Load into dataset with base URI detection
        dataset, base_uri = load_into_dataset_with_base_detection(file_path, dataset)
        
        # Update global references
        current_file_path = file_path
        current_base_uri = base_uri
        
        print(f"DEBUG: Dataset loaded successfully. current_dataset = {current_dataset}", file=sys.stderr)
        print(f"DEBUG: current_file_path = {current_file_path}", file=sys.stderr)
        print(f"DEBUG: current_base_uri = {current_base_uri}", file=sys.stderr)
        
        # Get the main graph for analysis (the specific named graph, not the dataset)
        main_graph = dataset.graph(URIRef(base_uri))
        
        # Register namespaces from the main graph
        register_namespaces_from_graph(main_graph, f"(main file: {file_path})")
        
        # For hierarchy building, we want to query the combined dataset
        # but for basic stats, we use the main graph
        
        # Collect basic statistics from the main graph
        triples_count = len(main_graph)
        
        # Count different types of nodes
        subjects = set(main_graph.subjects())
        predicates = set(main_graph.predicates())
        objects = set(main_graph.objects())
        
        # Look for ontology classes and properties in all graphs in the dataset
        classes = set()
        object_properties = set()
        datatype_properties = set()
        
        # Load imports recursively first so we have the full dataset
        print(f"Loading imports for {base_uri}...", file=sys.stderr)
        import_results = load_imports_recursive(dataset, file_path, base_uri, uri_map=uri_map)
        
        # Now count classes and properties from all graphs in the dataset
        for graph in dataset.graphs():
            # Collect classes (owl:Class and rdfs:Class)
            graph_classes = set(graph.subjects(RDF.type, OWL.Class)) | set(graph.subjects(RDF.type, RDFS.Class))
            classes.update({cls for cls in graph_classes if not isinstance(cls, BNode)})
            
            # Collect object properties
            graph_obj_props = set(graph.subjects(RDF.type, OWL.ObjectProperty))
            object_properties.update({prop for prop in graph_obj_props if not isinstance(prop, BNode)})
            
            # Collect datatype properties
            graph_data_props = set(graph.subjects(RDF.type, OWL.DatatypeProperty))
            datatype_properties.update({prop for prop in graph_data_props if not isinstance(prop, BNode)})
        
        # Combine all properties for backward compatibility
        properties = object_properties | datatype_properties
        
        # Count total graphs and triples in dataset
        total_graphs = len(list(dataset.graphs()))
        total_triples = sum(len(g) for g in dataset.graphs())
        print(f"Import loading complete. Dataset now contains {total_graphs} graphs with {total_triples} total triples.", file=sys.stderr)
        
        # After loading imports, build class hierarchy from the entire dataset
        class_hierarchy = build_class_hierarchy_from_dataset(dataset)
        
        # Count subclass relationships for debugging (direct parent-child relationships only)
        subclass_count = 0
        def count_all_relationships(node):
            count = len(node.get("children", []))
            for child in node.get("children", []):
                count += count_all_relationships(child)
            return count
        
        for root in class_hierarchy:
            subclass_count += count_all_relationships(root)
        
        file_stats = os.stat(file_path)
        
        return {
            "success": True,
            "file_path": file_path,
            "base_uri": base_uri,
            "file_size": file_stats.st_size,
            "triples_count": triples_count,
            "subjects_count": len(subjects),
            "predicates_count": len(predicates),
            "objects_count": len(objects),
            "namespaces_count": len(global_namespaces),
            "namespaces": global_namespaces,
            "namespace_conflicts": namespace_conflicts,
            "classes_count": len(classes),
            "properties_count": len(properties),
            "object_properties_count": len(object_properties),
            "datatype_properties_count": len(datatype_properties),
            "classes": [str(cls) for cls in list(classes)[:10]],  # First 10 classes
            "properties": [str(prop) for prop in list(properties)[:10]],  # First 10 properties
            "class_hierarchy": class_hierarchy,
            "subclass_relationships_count": subclass_count,
            "imports": import_results,
            "imports_count": len(import_results),
            "loaded_graphs": [str(g.identifier) for g in dataset.graphs()],
            "total_graphs": total_graphs,
            "total_triples": total_triples
        }
        
    except Exception as e:
        return {"error": f"Failed to load RDF file: {str(e)}"}

def get_class_instances(class_uri, offset=0, limit=25):
    """Return one page of the direct instances (rdf:type) of a class, across all graphs.

    Instances with a skos:notation come first, in notation order (numbers
    compared as numbers); the rest follow in URI order. Blank-node
    instances are counted separately and not listed, since they can't be
    identified or navigated to.
    """
    global current_dataset

    if current_dataset is None:
        return {"error": "No dataset currently loaded"}

    offset = max(0, int(offset))
    limit = max(1, min(int(limit), 500))

    cls = URIRef(class_uri)
    named = set()
    blanks = set()
    for s, _, _, _ in current_dataset.quads((None, RDF.type, cls, None)):
        (blanks if isinstance(s, BNode) else named).add(s)

    def natural(text):
        # "2" before "10": split runs of digits out and compare them as numbers.
        return [(0, int(part), "") if part.isdigit() else (1, 0, part.casefold())
                for part in re.split(r'(\d+)', text) if part]

    def sort_key(s):
        notations = [str(o) for _, _, o, _ in current_dataset.quads((s, SKOS.notation, None, None))]
        if notations:
            return (0, natural(min(notations, key=natural)), str(s))
        return (1, [], str(s))

    ordered = sorted(named, key=sort_key)
    labelled = [(get_label_from_dataset(current_dataset, s), str(s)) for s in ordered]
    page = labelled[offset:offset + limit]

    return {
        "class_uri": class_uri,
        "total": len(labelled),
        "blank_node_count": len(blanks),
        "offset": offset,
        "limit": limit,
        "instances": [{"uri": uri, "label": label} for label, uri in page],
    }

def _describe_term(term):
    """JSON-friendly description of an RDF term (used by get_resource_description)."""
    if isinstance(term, Literal):
        return {
            "kind": "literal",
            "value": str(term),
            "lang": term.language,
            "datatype": str(term.datatype) if term.datatype else None,
        }
    if isinstance(term, BNode):
        return {"kind": "bnode", "value": str(term)}
    return {"kind": "uri", "value": str(term), "label": get_label_from_dataset(current_dataset, term)}

def get_resource_description(resource_uri, value_limit=200, incoming_limit=50):
    """Describe a resource from all graphs: its types, outgoing statements, and incoming links.

    Outgoing values are grouped by predicate and capped at value_limit per predicate.
    Blank-node values are expanded one level so restrictions, addresses and the like
    are readable. Incoming links are capped at incoming_limit (total is reported).
    """
    global current_dataset

    if current_dataset is None:
        return {"error": "No dataset currently loaded"}

    res = URIRef(resource_uri)

    # Outgoing statements, de-duplicated across graphs
    outgoing = {}
    for _, p, o, _ in current_dataset.quads((res, None, None, None)):
        outgoing.setdefault(p, set()).add(o)

    def expand_bnode(bnode):
        props = {}
        for _, p, o, _ in current_dataset.quads((bnode, None, None, None)):
            props.setdefault(p, set()).add(o)
        return [
            {"predicate": str(p), "predicate_label": get_label_from_dataset(current_dataset, p),
             "values": [_describe_term(o) for o in sorted(vals, key=str)]}
            for p, vals in sorted(props.items(), key=lambda kv: str(kv[0]))
        ]

    types = [_describe_term(t) for t in sorted(outgoing.pop(RDF.type, set()), key=str)]

    properties = []
    for p, vals in outgoing.items():
        ordered = sorted(vals, key=lambda v: (not isinstance(v, Literal), str(v)))
        values = []
        for o in ordered[:value_limit]:
            d = _describe_term(o)
            if d["kind"] == "bnode":
                d["properties"] = expand_bnode(o)
            values.append(d)
        properties.append({
            "predicate": str(p),
            "predicate_label": get_label_from_dataset(current_dataset, p),
            "total": len(vals),
            "values": values,
        })
    properties.sort(key=lambda prop: (prop["predicate_label"].casefold(), prop["predicate"]))

    # Incoming links, de-duplicated across graphs
    incoming = set()
    for s, p, _, _ in current_dataset.quads((None, None, res, None)):
        incoming.add((s, p))
    incoming_list = sorted(incoming, key=lambda sp: (isinstance(sp[0], BNode), str(sp[1]), str(sp[0])))

    return {
        "uri": resource_uri,
        "label": get_label_from_dataset(current_dataset, res),
        "types": types,
        "properties": properties,
        "incoming_total": len(incoming_list),
        "incoming": [
            {"subject": _describe_term(s), "predicate": str(p),
             "predicate_label": get_label_from_dataset(current_dataset, p)}
            for s, p in incoming_list[:incoming_limit]
        ],
    }

# Statements looked at to see which types a property is used with
PROPERTY_USAGE_LIMIT = 20000

def get_property_description(property_uri):
    """Describe a property for the Explorer: its comments, domain and range.

    Domain and range each have three parts, because many properties declare neither:
      declared: rdfs:domain / rdfs:range, also of superproperties ("from" says which);
      implied:  what restrictions on the property say (ClassExpressionReader.implied_ends);
      used:     stated types of the resources it links in the data, with counts.
    """
    if current_dataset is None:
        return {"error": "No dataset currently loaded"}

    prop = URIRef(property_uri)
    expressions = ClassExpressionReader(current_dataset)

    comments = {}
    for _, p, o, _ in current_dataset.quads((prop, None, None, None)):
        if isinstance(o, Literal) and p not in LABEL_PREDICATES:
            comments.setdefault(p, set()).add(o)
    # Definitions and comments first, then the rest by name
    first = [SKOS.definition, RDFS.comment]
    ordered = sorted(comments, key=lambda p: (first.index(p) if p in first else len(first),
                                              get_print_name(p).casefold(), str(p)))

    superproperties, queue = [prop], [prop]
    while queue:
        for _, _, parent, _ in current_dataset.quads((queue.pop(0), RDFS.subPropertyOf, None, None)):
            if isinstance(parent, URIRef) and parent not in superproperties:
                superproperties.append(parent)
                queue.append(parent)

    def declared(predicate):
        return [{"expression": expressions.describe(o),
                 "from": None if p == prop else {"uri": str(p), "label": get_print_name(p)}}
                for p in superproperties
                for o in sorted({o for _, _, o, _ in current_dataset.quads((p, predicate, None, None))}, key=str)]

    statements = set()
    for s, _, o, _ in current_dataset.quads((None, prop, None, None)):
        statements.add((s, o))
        if len(statements) == PROPERTY_USAGE_LIMIT:
            break

    types_of = {}
    def types(term):
        if isinstance(term, Literal):
            return {term.datatype or (RDF.langString if term.language else XSD.string)}
        if term not in types_of:
            types_of[term] = {t for _, _, t, _ in current_dataset.quads((term, RDF.type, None, None))
                              if isinstance(t, URIRef) and t != OWL.NamedIndividual} or {None}
        return types_of[term]

    def used(end):
        counts = Counter(t for statement in statements for t in types(statement[end]))
        return [{"uri": str(t) if t else None, "label": get_print_name(t) if t else None, "count": n}
                for t, n in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))]

    implied_domain, implied_range = expressions.implied_ends(prop)
    return {
        "uri": property_uri,
        "label": get_print_name(prop),
        "comments": [{"predicate": str(p), "predicate_label": get_print_name(p),
                      "values": [_describe_term(o) for o in sorted(comments[p], key=str)]} for p in ordered],
        "domain": {"declared": declared(RDFS.domain), "implied": implied_domain, "used": used(0)},
        "range": {"declared": declared(RDFS.range), "implied": implied_range, "used": used(1)},
        "usage": len(statements),
        "usage_capped": len(statements) == PROPERTY_USAGE_LIMIT,
    }

def get_print_name(resource):
    """Human-readable name for a resource (rules in hierarchy._pick_label)."""
    return get_label_from_dataset(current_dataset, resource)

def get_declared_styles():
    """Styles stated on classes with ms:style: {class: {css_name: value}}.

    The CSS name is the local name of the ms: property. If a class states the same
    property twice, the alphabetically first value is used.
    """
    declared = {}
    for cls, _, style, _ in current_dataset.quads((None, MS.style, None, None)):
        for _, p, value, _ in current_dataset.quads((style, None, None, None)):
            if p.startswith(MS) and isinstance(value, Literal):
                name = str(p)[len(MS):]
                values = declared.setdefault(cls, {})
                values[name] = min(values.get(name, str(value)), str(value))
    return declared

def get_superclasses(cls):
    """All named classes above cls through rdfs:subClassOf, across all graphs."""
    found = set()
    queue = [cls]
    while queue:
        for _, _, parent, _ in current_dataset.quads((queue.pop(), RDFS.subClassOf, None, None)):
            if isinstance(parent, URIRef) and parent not in found:
                found.add(parent)
                queue.append(parent)
    return found

def get_node_styles(resources, of_classes=False):
    """Explorer styles for resources, from their types: {uri: {css_name: value}}.
    With of_classes, `resources` are classes, and each gets the style its instances have.

    Each property is resolved separately. It comes from the resource's types or any of
    their superclasses, and a subclass overrides its superclasses. If classes that
    don't override each other disagree, the first class IRI in alphabetical order wins.
    Resources with no style are left out.
    """
    declared = get_declared_styles()
    if not declared:
        return {}

    superclasses = {}
    def above(cls):
        if cls not in superclasses:
            superclasses[cls] = get_superclasses(cls)
        return superclasses[cls]

    def overrides(a, b):
        return b in above(a) and a not in above(b)

    styles = {}
    for resource in resources:
        types = {resource} if of_classes else {
            t for _, _, t, _ in current_dataset.quads((resource, RDF.type, None, None)) if isinstance(t, URIRef)}
        styled = [c for c in types.union(*(above(t) for t in types)) if c in declared]
        style = {}
        for name in {name for c in styled for name in declared[c]}:
            stating = [c for c in styled if name in declared[c]]
            winner = min(c for c in stating if not any(overrides(other, c) for other in stating))
            style[name] = declared[winner][name]
        if style:
            styles[str(resource)] = style
    return styles

LAYOUT_RELATIONS = {"above": "above", "below": "below", "left-of": "left of", "right-of": "right of"}
LAYOUT_VALUES = {
    "direction": ("up", "down", "left", "right"),
    "align": ("row", "column"),
    "side": ("top", "bottom", "left", "right"),
}

# Rules about terms of these vocabularies are for the Class Diagram, all others for the Explorer,
# unless a rule has an ms:view
MODELING_VOCABULARIES = (str(OWL), str(RDFS), str(RDF))
LAYOUT_VIEWS = ("explorer", "class-diagram")

def get_layout_rules(nodes, view="explorer"):
    """The layout rules (ms:layout, see ontology/ms.ttl) as they apply to a diagram's nodes.

    `nodes` is {node id: None if the id is a resource URI, else a class that the node counts as an
    instance of}: the class of a placeholder's items in the Explorer; in the Class Diagram
    owl:unionOf and the like for the tiny nodes. `view` is "explorer" or "class-diagram".
    Each rule has a kind, a text that describes it, and the ids of the nodes it is about.
    `invalid` lists the statements that could not be used.
    """
    superclasses = {}
    types_of = {}
    for node, placeholder_type in nodes.items():
        types = {URIRef(placeholder_type)} if placeholder_type else {
            t for _, _, t, _ in current_dataset.quads((URIRef(node), RDF.type, None, None)) if isinstance(t, URIRef)}
        for t in types - superclasses.keys():
            superclasses[t] = get_superclasses(t)
        types_of[node] = types.union(*(superclasses[t] for t in types))
        if view == "class-diagram" and not placeholder_type:
            types_of[node].add(OWL.Class)  # also one that is only mentioned, or is an rdfs:Class

    def members(term):
        """The nodes a term stands for: the resource itself, or the instances of a class."""
        return sorted(n for n in nodes if n == str(term) or term in types_of[n])

    def in_order(ids, prop):
        """Nodes grouped by their (first) value of a property, in the order of the values."""
        values = {}
        for node in ids:
            found = [o for _, _, o, _ in current_dataset.quads((URIRef(node), prop, None, None)) if isinstance(o, Literal)]
            if found and not nodes[node]:
                values[node] = min(found, key=str)
        try:
            ranked = sorted(values.items(), key=lambda kv: kv[1].toPython())
        except TypeError:  # values of different types
            ranked = sorted(values.items(), key=lambda kv: str(kv[1]))
        groups = []
        for node, value in ranked:
            if not groups or groups[-1][0] != value:
                groups.append((value, []))
            groups[-1][1].append(node)
        return [ids for _, ids in groups]

    rules = []
    invalid = []
    for subject, _, layout, _ in current_dataset.quads((None, MS.layout, None, None)):
        name = get_print_name(subject)
        given = {}
        for _, p, value, _ in current_dataset.quads((layout, None, None, None)):
            if p.startswith(MS):
                given.setdefault(str(p)[len(MS):], []).append(value)

        about_modeling = str(subject).startswith(MODELING_VOCABULARIES)
        views = {str(v) for v in given.get("view", [])}
        invalid += [f'ms:view "{v}" on {name}' for v in views.difference(LAYOUT_VIEWS)]
        in_view = view in views if views else about_modeling == (view == "class-diagram")
        if not in_view and (views or "pinned" not in given):
            continue

        def one(key):
            """The value of a key that takes one of a few words."""
            value = str(min(given[key], key=str))
            if value in LAYOUT_VALUES[key]:
                return value
            invalid.append(f'ms:{key} "{value}" on {name}')

        def true(key):
            return any(str(v) in ("true", "1") for v in given.get(key, []))

        try:
            priority = float(min(given.get("priority", [0]), key=str))
        except ValueError:
            priority = 0
            invalid.append(f'ms:priority on {name}')
        try:
            gap = float(min(given["gap"], key=str)) if "gap" in given else None
            if gap is not None and not 0 <= gap <= 10000:
                raise ValueError
        except ValueError:
            gap = None
            invalid.append(f'ms:gap on {name}')

        def add(kind, text, **rule):
            rules.append({"kind": kind, "text": text, "priority": priority, "gap": gap, **rule})

        if true("pinned"):
            add("pin", f"{name} pinned", nodes=[n for n in nodes if n == str(subject)])
        if not in_view:  # a pin holds in both
            continue
        directly = "directly " if true("adjacent") else ""

        for key, words in LAYOUT_RELATIONS.items():
            for other in given.get(key, []):
                add("relation", f"{name} {directly}{words} {get_print_name(other)}", direction=key.split("-")[0],
                    adjacent=bool(directly), nodes=members(subject), others=members(other),
                    # Two single resources need no link between them
                    linked_only=str(subject) not in nodes or str(other) not in nodes)
        if "order-by" in given:
            direction = one("direction") if "direction" in given else "right"
            for prop in given["order-by"]:
                if direction:
                    add("order", f"{name} by {get_print_name(prop)}, going {direction}", direction=direction,
                        groups=in_order(members(subject), prop))
        elif "direction" in given and one("direction"):
            predicates = {subject}
            if about_modeling:  # such as owl:ObjectProperty, for all properties of that type
                predicates.update(p for p, _, _, _ in current_dataset.quads((None, RDF.type, subject, None))
                                  if isinstance(p, URIRef))
            queue = list(predicates)
            while queue:
                for p, _, _, _ in current_dataset.quads((None, RDFS.subPropertyOf, queue.pop(), None)):
                    if p not in predicates:
                        predicates.add(p)
                        queue.append(p)
            add("link", f"{name} pointing {directly}{one('direction')}", direction=one("direction"),
                adjacent=bool(directly), predicates=sorted(map(str, predicates)))
        if "align" in given and one("align"):
            add("align", f"{name} in a {one('align')}", direction=one("align"), nodes=members(subject))
        if "side" in given and one("side"):
            add("side", f"{name} at the {one('side')}", direction=one("side"), nodes=members(subject))

        known = {*LAYOUT_RELATIONS, *LAYOUT_VALUES, "order-by", "adjacent", "gap", "pinned", "priority", "view"}
        invalid += [f"ms:{key} on {name}" for key in given if key not in known]

    return {"rules": sorted(rules, key=lambda r: (-r["priority"], r["text"])), "invalid": sorted(set(invalid))}

def _links_of(res):
    """The links the Explorer shows for a resource: outbound {(p, target)}, inbound {(source, p)}.

    Leaves out rdf:type (so expanding a class doesn't pull in all its instances), ms:style
    and ms:layout (they are about display, not the data), and literal and blank-node ends.
    """
    left_out = (RDF.type, MS.style, MS.layout)
    outbound = {(p, o) for _, p, o, _ in current_dataset.quads((res, None, None, None))
                if p not in left_out and isinstance(o, URIRef)}
    inbound = {(s, p) for s, p, _, _ in current_dataset.quads((None, None, res, None))
               if p not in left_out and isinstance(s, URIRef)}
    return outbound, inbound

def get_link_properties(resource_uri):
    """The properties that link a resource to others, for the Explorer's menu.

    Each has a direction ("out" or "in") and the number of resources at the far end.
    """
    if current_dataset is None:
        return {"error": "No dataset currently loaded"}
    outbound, inbound = _links_of(URIRef(resource_uri))
    counts = Counter([("out", p) for p, _ in outbound] + [("in", p) for _, p in inbound])
    properties = [{"direction": direction, "predicate": str(p), "predicate_label": get_print_name(p), "count": n}
                  for (direction, p), n in counts.items()]
    return {"properties": sorted(properties, key=lambda x: (x["predicate_label"].casefold(), x["predicate"]))}

def get_link_values(resource_uri, predicate, direction="out"):
    """The resources one property links a resource to (or from, for "in"), grouped by type.

    A resource with several types goes under the most specific; if that leaves more than
    one, under the first class IRI in alphabetical order. The type is None if it has none.
    """
    if current_dataset is None:
        return {"error": "No dataset currently loaded"}
    outbound, inbound = _links_of(URIRef(resource_uri))
    prop = URIRef(predicate)
    values = {s for s, p in inbound if p == prop} if direction == "in" else {o for p, o in outbound if p == prop}

    superclasses = {}
    groups = {}
    for value in values:
        types = {t for _, _, t, _ in current_dataset.quads((value, RDF.type, None, None))
                 if isinstance(t, URIRef) and t not in (OWL.NamedIndividual, OWL.Thing)}
        for t in types - superclasses.keys():
            superclasses[t] = get_superclasses(t)
        specific = [t for t in types
                    if not any(t in superclasses[other] and other not in superclasses[t] for other in types)]
        groups.setdefault(min(specific, default=None), []).append({"uri": str(value), "label": get_print_name(value)})

    result = [{"type": str(t) if t else None, "type_label": get_print_name(t) if t else None,
               "items": sorted(items, key=lambda i: (i["label"].casefold(), i["uri"]))}
              for t, items in groups.items()]
    return {"groups": sorted(result, key=lambda g: (g["type_label"] is None, (g["type_label"] or "").casefold(), g["type"] or ""))}

def get_resource_links(resource_uri, limit=100):
    """Links between a resource and other named resources, in both directions, for the Explorer.

    Outbound links are triples (resource, p, target); inbound links are (source, p, resource).
    _links_of says what is left out. Each direction is capped at `limit`; totals are reported.
    Every link is returned as a full triple (subject/predicate/object) with print names.
    `styles` has the display style of the resource and of every resource it is linked to.
    """
    global current_dataset

    if current_dataset is None:
        return {"error": "No dataset currently loaded"}

    res = URIRef(resource_uri)
    outbound, inbound = _links_of(res)

    names = {}
    def name(term):
        if term not in names:
            names[term] = get_print_name(term)
        return names[term]

    out_sorted = sorted(outbound, key=lambda po: (name(po[0]).casefold(), name(po[1]).casefold(), str(po[1])))
    in_sorted = sorted(inbound, key=lambda sp: (name(sp[1]).casefold(), name(sp[0]).casefold(), str(sp[0])))

    def link(s, p, o, direction):
        return {
            "direction": direction,
            "subject": str(s), "subject_label": name(s),
            "predicate": str(p), "predicate_label": name(p),
            "object": str(o), "object_label": name(o),
        }

    shown = {res} | {o for _, o in out_sorted[:limit]} | {s for s, _ in in_sorted[:limit]}

    return {
        "uri": resource_uri,
        "label": name(res),
        "styles": get_node_styles(shown),
        "outbound_total": len(out_sorted),
        "inbound_total": len(in_sorted),
        "links": [link(res, p, o, "out") for p, o in out_sorted[:limit]]
               + [link(s, p, res, "in") for s, p in in_sorted[:limit]],
    }

def get_graph_info():
    """Get information about the currently loaded dataset"""
    global current_dataset, current_file_path, current_base_uri
    
    if current_dataset is None:
        return {"error": "No dataset currently loaded"}
    
    main_graph = current_dataset.graph(URIRef(current_base_uri))
    
    return {
        "loaded": True,
        "file_path": current_file_path,
        "base_uri": current_base_uri,
        "triples_count": len(main_graph),
        "graphs_count": len(list(current_dataset.graphs()))
    }

def prepare_query(sparql_query, graph):
    """Parse a SPARQL query, in which every prefix of the loaded files can be used undeclared.

    rdflib only knows one prefix for each namespace, but the files can have several, such as cb:
    in one and fibo-be-le-cb: in another. So prefixes are resolved here. PREFIX lines in the query win.
    """
    parsed = parseQuery(sparql_query)
    namespaces = {prefix: str(uri) for prefix, uri in graph.namespaces()}
    namespaces.update(global_namespaces)
    for declaration in parsed[0]:
        if declaration.name == "PrefixDecl":
            namespaces[declaration.prefix or ""] = str(declaration.iri)

    def resolve(part):
        if isinstance(part, CompValue) and part.name == "pname":
            namespace = namespaces.get(part.prefix or "", "")
            if ":" in namespace:  # otherwise relative to a BASE, or unknown: leave it to rdflib
                return URIRef(namespace + (part.localname or ""))

    traverse(parsed[1], visitPost=resolve)
    return translateQuery(parsed)

def query_graph(sparql_query):
    """Execute a SPARQL query on the current dataset (merged graphs)"""
    global current_dataset, current_base_uri
    
    if current_dataset is None:
        return {"error": "No dataset currently loaded"}
    
    try:
        # Create merged graph from all graphs in dataset
        from rdflib import Graph
        merged_graph = Graph()
        
        # Add all triples from all graphs to merged graph
        for graph in current_dataset.graphs():
            for triple in graph:
                merged_graph.add(triple)
        
        # Copy namespaces to merged graph
        if hasattr(current_dataset, 'namespaces'):
            for prefix, namespace in current_dataset.namespaces():
                merged_graph.bind(prefix, namespace)
        
        # Execute query on merged graph
        results = merged_graph.query(prepare_query(sparql_query, merged_graph))
        
        # DESCRIBE or CONSTRUCT — result is a graph of triples
        if hasattr(results, 'type') and results.type in ('DESCRIBE', 'CONSTRUCT'):
            result_graph = Graph()
            for triple in results:
                result_graph.add(triple)
            # Bind all current ontology namespaces for readable Turtle output
            ns_dict, _ = get_global_namespaces()
            for prefix, ns_uri in ns_dict.items():
                result_graph.bind(prefix, ns_uri)
            turtle_str = result_graph.serialize(format='turtle')
            return {
                "success": True,
                "result_type": "graph",
                "turtle": turtle_str,
                "count": len(result_graph)
            }

        # SELECT
        result_list = []
        variables = []

        if hasattr(results, 'vars') and results.vars:
            variables = [str(var) for var in results.vars]
            for row in results:
                row_dict = {}
                for i, var in enumerate(variables):
                    value = row[i] if i < len(row) else None
                    row_dict[var] = str(value) if value is not None else None
                result_list.append(row_dict)
        else:
            # ASK query
            variables = ["answer"]
            result_list = [{"answer": str(row)} for row in results]

        return {
            "success": True,
            "result_type": "table",
            "results": result_list,
            "variables": variables,
            "count": len(result_list)
        }
    except Exception as e:
        # Provide more detailed error reporting for SPARQL syntax errors
        error_msg = str(e)
        
        # Check if it's a SPARQL syntax error and provide more context
        if "ParseException" in error_msg or "syntax error" in error_msg.lower():
            return {"error": f"SPARQL Syntax Error: {error_msg}"}
        elif "rdflib.plugins.sparql" in error_msg:
            return {"error": f"SPARQL Error: {error_msg}"}
        else:
            return {"error": f"Query execution failed: {error_msg}"}

# No command-line interface - this is a library module for server.py

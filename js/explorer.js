/**
 * Explorer tab: an open-ended graph of resources (instances).
 *
 * Resources are added as seeds ("Open in Explorer"). Double-clicking a node expands its
 * links to other resources in both directions (arrows show the real triple direction);
 * double-clicking it again collapses them, removing any nodes that are no longer connected
 * to a seed. After each expansion the whole graph is
 * re-laid out with a force-directed (cose) layout computed off-screen, the clicked node is
 * kept where it was, and the other nodes glide straight to their new positions.
 *
 * Clicking a node or link shows it in the details panel (explorer-panel.js).
 *
 * Nodes can be styled by type: ms:style statements on classes, usually in a *.view.ttl file.
 * The backend works out each node's style (inheritance and overrides); see ontology/ms.ttl.
 */

import { apiGet, apiPost } from './api.js';
import { showResourceSummary, showPropertyDetails, clearExplorerDetails } from './explorer-panel.js';

let cy = null;
const seeds = new Set();     // node ids (URIs) added via openInExplorer
const expanded = new Set();  // node ids whose outbound links are currently shown
let busy = false;            // an expansion/layout is in progress
const ignoredValues = new Set();  // style values left out because they aren't valid

const LINK_LIMIT = 100;      // max links added per expansion, per direction
const NODE_MIN_WIDTH = 70;
const NODE_MAX_WIDTH = 200;
const NODE_FONT_SIZE = 13;

// Style properties a node can take from its classes. The names are CSS names, which
// Cytoscape shares, except `shape`, which is Cytoscape's own.
const STYLE_PROPERTIES = [
  'background-color', 'background-image', 'background-opacity', 'border-color', 'border-style', 'border-width',
  'color', 'font-family', 'font-size', 'font-style', 'font-weight', 'opacity', 'shape'
];

// Node data field for a style property (Cytoscape's data() mapping doesn't allow hyphens)
const styleField = name => 'ms_' + name.replace(/-/g, '_');

// Shapes that Cytoscape draws as another shape with equal sides
const EQUAL_SIDED = { square: 'rectangle', circle: 'ellipse' };

// How much bigger than its text a shape must be for the text to stay inside it.
// Shapes not listed are close enough to a box to need no extra room.
const SHAPE_ROOM = {
  circle: 1.42, ellipse: 1.42, diamond: 2, 'round-diamond': 2, triangle: 2.2, 'round-triangle': 2.2,
  pentagon: 1.5, 'round-pentagon': 1.5, hexagon: 1.35, 'round-hexagon': 1.35, 'concave-hexagon': 1.35,
  heptagon: 1.35, 'round-heptagon': 1.35, octagon: 1.2, 'round-octagon': 1.2,
  rhomboid: 1.6, 'right-rhomboid': 1.6, tag: 1.35, 'round-tag': 1.35, star: 2.8, vee: 2.4
};

function countLines(words, width) {
  let lines = 1;
  let used = 0;
  words.forEach(word => {
    if (used && used + 1 + word > width) {
      lines++;
      used = word;
    } else {
      used += (used ? 1 : 0) + word;
    }
  });
  return lines;
}

function nodeSize(label, style) {
  const fontSize = parseFloat(style['font-size']) || NODE_FONT_SIZE;
  const charWidth = fontSize * 0.55;  // approximate
  const lineHeight = fontSize * 1.25;
  const room = SHAPE_ROOM[style.shape] || 1;

  if (style.shape in EQUAL_SIDED) {
    // Smallest text block at least as wide as it is high that holds every word
    const words = label.split(/\s+/).map(word => word.length);
    let chars = Math.max(...words);
    while (countLines(words, chars) * lineHeight > chars * charWidth) chars++;
    const textWidth = chars * charWidth + 8;
    const side = Math.max(NODE_MIN_WIDTH, textWidth * room + 16);
    return { w: side, h: side, tw: textWidth };
  }

  // Text on as few lines as fit within NODE_MAX_WIDTH
  const textWidth = label.length * charWidth;
  const width = Math.max(NODE_MIN_WIDTH, Math.min(NODE_MAX_WIDTH, textWidth + 24));
  const lines = Math.max(1, Math.ceil(textWidth / (NODE_MAX_WIDTH - 24)));
  return { w: width * room, h: (18 + lines * lineHeight) * room, tw: width - 16 };
}

/**
 * Read a CSS repeating-linear-gradient() whose stops are all in pixels, such as
 * "repeating-linear-gradient(45deg, #5b9bd5 0px 8px, #add8e6 8px 16px)".
 * @returns {{angle: number, stops: {color, at}[]}|null} null if it is anything else
 */
function parseStripes(value) {
  const inner = /^\s*repeating-linear-gradient\((.*)\)\s*$/is.exec(value)?.[1];
  if (!inner) return null;
  const parts = inner.split(/,(?![^(]*\))/).map(part => part.trim());  // not the commas in rgb()
  const angle = /^(-?[\d.]+)deg$/i.exec(parts[0]);
  if (angle) parts.shift();

  const stops = [];
  for (const part of parts) {
    const match = /^(.+?)\s+([\d.]+)(?:px)?(?:\s+([\d.]+)(?:px)?)?$/i.exec(part);
    if (!match || !CSS.supports('color', match[1])) return null;
    [match[2], match[3]].filter(Boolean).forEach(at => stops.push({ color: match[1], at: parseFloat(at) }));
  }
  const inOrder = stops.every((stop, i) => i === 0 || stop.at >= stops[i - 1].at);
  if (stops.length < 2 || !inOrder || stops.at(-1).at === stops[0].at) return null;
  return { angle: angle ? parseFloat(angle[1]) : 180, stops };  // 180deg is the CSS default
}

/**
 * Stripes as an SVG image the size of the node. (Cytoscape has gradients, but not
 * repeating ones.) The stripes keep their width whatever the size of the node.
 */
function stripesImage({ angle, stops }, width, height) {
  // CSS angles are clockwise from "up"; the gradient starts at the corner it points away from
  const radians = angle * Math.PI / 180;
  const [dx, dy] = [Math.sin(radians), -Math.cos(radians)];
  const half = (Math.abs(width * dx) + Math.abs(height * dy)) / 2;
  const [first, last] = [stops[0].at, stops.at(-1).at];
  const point = at => [width / 2 + dx * (at - half), height / 2 + dy * (at - half)];
  const [x1, y1] = point(first);
  const [x2, y2] = point(last);
  const stopTags = stops.map(({ color, at }) =>
    `<stop offset="${(at - first) / (last - first)}" stop-color="${escapeHtml(color).replace(/"/g, '&quot;')}"/>`).join('');
  return 'data:image/svg+xml;utf8,' + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
      <linearGradient id="s" gradientUnits="userSpaceOnUse" spreadMethod="repeat" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}">${stopTags}</linearGradient>
      <rect width="100%" height="100%" fill="url(#s)"/>
    </svg>`);
}

/**
 * Black or white, whichever is easier to read on a CSS color, or on several.
 */
function readableTextColor(...backgrounds) {
  const luminances = backgrounds.map(luminance);
  // Contrast of each with the background it suits least
  const black = (Math.min(...luminances) + 0.05) / 0.05;
  const white = 1.05 / (Math.max(...luminances) + 0.05);
  return black > white ? '#000000' : '#ffffff';
}

/** Relative luminance of a CSS color, from 0 to 1, as WCAG defines it. */
function luminance(color) {
  const ctx = document.createElement('canvas').getContext('2d');
  ctx.fillStyle = '#ffffff';
  ctx.fillStyle = color;  // ignored if it isn't a valid color
  ctx.fillRect(0, 0, 1, 1);
  const [r, g, b] = [...ctx.getImageData(0, 0, 1, 1).data].map(v => {
    const c = v / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/**
 * Node data for a label and the style its classes give it: the size, plus one
 * `ms_` field per style property, which explorerStyle() maps to the display.
 */
function displayData(label, style = {}) {
  // Leave out values Cytoscape can't use, so those properties keep their defaults
  const valid = {};
  const stripes = parseStripes(style['background-image'] || '');
  STYLE_PROPERTIES.filter(name => name in style).forEach(name => {
    const value = name === 'shape' ? EQUAL_SIDED[style.shape] || style.shape : style[name];
    if (name === 'background-image' ? stripes : cy.style().parse(name, value)) valid[name] = value;
    else {
      ignoredValues.add(`ms:${name} "${style[name]}"`);
      console.warn(`Ignored ms:${name} "${style[name]}" on ${label}: not a valid value`);
    }
  });
  if (!valid.color && (stripes || valid['background-color'])) {
    valid.color = readableTextColor(...(stripes ? stripes.stops.map(stop => stop.color) : [valid['background-color']]));
  }

  const data = nodeSize(label, { ...valid, shape: valid.shape && style.shape });
  if (stripes) valid['background-image'] = stripesImage(stripes, data.w, data.h);
  Object.entries(valid).forEach(([name, value]) => { data[styleField(name)] = value; });
  return data;
}

function explorerStyle() {
  return [
    {
      selector: 'node',
      style: {
        'shape': 'round-rectangle',
        'label': 'data(label)',
        'width': 'data(w)',
        'height': 'data(h)',
        'text-wrap': 'wrap',
        'text-max-width': 'data(tw)',
        'text-valign': 'center',
        'text-halign': 'center',
        'font-size': NODE_FONT_SIZE + 'px',
        'color': '#222',
        'background-color': '#eef4fb',
        'background-width': '100%',
        'background-height': '100%',
        'border-width': 1.5,
        'border-color': '#4a7fc1'
      }
    },
    {
      selector: 'node.expanded',
      style: { 'background-color': '#d3e4f7' }
    },
    {
      selector: 'node.seed',
      style: { 'border-width': 3 }
    },
    // Styles from the node's classes override everything above
    ...STYLE_PROPERTIES.map(name => ({
      selector: `node[${styleField(name)}]`,
      style: { [name]: `data(${styleField(name)})` }
    })),
    // Selection is a ring outside the border, so the node's own border still shows
    {
      selector: 'node:selected',
      style: {
        'outline-color': '#e8890c',
        'outline-width': 3,
        'outline-offset': 3
      }
    },
    // The two blank lines under the label push it off the edge, and turn with it at any
    // angle (text-margin-y always moves it up the screen instead). The invisible U+2060
    // keeps them from being trimmed. See github.com/cytoscape/cytoscape.js/issues/2329
    {
      selector: 'edge',
      style: {
        'width': 2,
        'line-color': '#333333',
        'target-arrow-color': '#333333',
        'target-arrow-shape': 'triangle',
        'curve-style': 'bezier',
        'arrow-scale': 1.2,
        'label': ele => ele.data('label') ? `${ele.data('label')}\n\n\u2060` : '',
        'font-size': '13px',
        'text-wrap': 'wrap',
        'text-rotation': 'autorotate',
        'text-events': 'yes',  // clicking the label is clicking the link
        'color': '#333333'
      }
    },
    {
      selector: 'edge:selected',
      style: { 'line-color': '#e8890c', 'target-arrow-color': '#e8890c', 'color': '#a35d00' }
    }
  ];
}

function ensureCy() {
  if (cy) return cy;
  const container = document.getElementById('explorer-container');
  cy = cytoscape({
    container,
    elements: [],
    style: explorerStyle(),
    layout: { name: 'preset' },
    minZoom: 0.1,
    maxZoom: 4,
    boxSelectionEnabled: false
  });

  cy.on('dbltap', 'node', evt => toggleNode(evt.target));
  cy.on('tap', 'node, edge', evt => showSelection(evt.target));
  cy.on('tap', evt => { if (evt.target === cy) showSelection(null); });
  return cy;
}

function setStatus(html) {
  const el = document.getElementById('explorer-status');
  if (el) el.innerHTML = html;
}

function escapeHtml(text) {
  const div = document.createElement('div');
  div.textContent = text;
  return div.innerHTML;
}

/**
 * Show the clicked node or link in the details panel; null empties it.
 */
function showSelection(ele) {
  setStatus('');
  if (!ele) {
    clearExplorerDetails();
  } else if (ele.isNode()) {
    showResourceSummary(ele.id(), ele.data('label'));
  } else {
    showPropertyDetails(ele.data('predicate'), ele.data('label'),
                        ele.source().data('label'), ele.target().data('label'));
  }
}

function addNode(uri, label, style, position, isSeed = false) {
  const node = cy.add({
    group: 'nodes',
    data: { id: uri, label, ...displayData(label, style) },
    position
  });
  if (isSeed) node.addClass('seed');
  return node;
}

/**
 * Get every node's style again and apply it where the node is. No layout runs, and a
 * node that changes size keeps its center.
 * @returns {string[]} the style values that were left out because they aren't valid
 */
export async function refreshExplorerStyles() {
  // Nodes that an expansion is about to add would come with the old styles
  while (busy) await new Promise(resolve => setTimeout(resolve, 100));
  if (!cy || cy.nodes().empty()) return [];

  const { styles } = await apiPost('/node_styles', { uris: cy.nodes().map(n => n.id()) });
  ignoredValues.clear();
  cy.batch(() => cy.nodes().forEach(node => {
    node.removeData(STYLE_PROPERTIES.map(styleField).join(' '));
    node.data(displayData(node.data('label'), styles[node.id()]));
  }));
  return [...ignoredValues];
}

/**
 * Say in the toolbar how the last change to a view file went.
 * @param {{file, error}[]|null} errors - files that could not be used; null clears the message
 * @param {string[]} ignored - style values that aren't valid
 */
export function showStyleStatus(errors, ignored = []) {
  const el = document.getElementById('explorer-style-status');
  if (!el) return;
  const problems = (errors || []).map(e => `${e.file}: ${e.error} (its previous styles are kept)`);
  if (ignored.length) problems.push(`Not a valid value, ignored: ${ignored.join(', ')}`);
  el.classList.toggle('error', problems.length > 0);
  el.textContent = !errors ? ''
    : problems.length ? problems.join('\n')
    : `Styles updated ${new Date().toLocaleTimeString()}`;
}

/**
 * Add a resource to the Explorer and switch to the tab. Called from the resource details view.
 * @param {string} uri - URI of the resource to add
 */
export async function openInExplorer(uri) {
  window.switchTab('explorer');
  ensureCy();
  cy.resize();

  const existing = cy.getElementById(uri);
  if (existing.nonempty()) {
    if (!seeds.has(uri)) {
      seeds.add(uri);
      existing.addClass('seed');
    }
    cy.elements().unselect();
    existing.select();
    showSelection(existing);
    cy.animate({ center: { eles: existing } }, { duration: 300 });
    return;
  }

  let label = uri;
  let style;
  try {
    const data = await apiGet(`/resource_links?uri=${encodeURIComponent(uri)}&limit=1`);
    label = data.label;
    style = data.styles[uri];
  } catch (error) {
    setStatus(`<span style="color:#dc3545;">Could not load ${escapeHtml(uri)}: ${escapeHtml(String(error.message || error))}</span>`);
    return;
  }

  // First resource goes in the middle; later ones to the right of what's already there
  let position = { x: 0, y: 0 };
  if (cy.nodes().nonempty()) {
    const bb = cy.nodes().boundingBox();
    position = { x: bb.x2 + 150, y: (bb.y1 + bb.y2) / 2 };
  }
  const node = addNode(uri, label, style, position, true);
  seeds.add(uri);

  cy.elements().unselect();
  node.select();
  showSelection(node);
  if (cy.nodes().length === 1) {
    cy.zoom(1);
    cy.center(node);
  } else {
    cy.animate({ center: { eles: node } }, { duration: 300 });
  }
}

async function toggleNode(node) {
  if (busy) return;
  if (expanded.has(node.id())) {
    collapseNode(node);
  } else {
    await expandNode(node);
  }
}

async function expandNode(node) {
  busy = true;
  const uri = node.id();
  let data;
  try {
    data = await apiGet(`/resource_links?uri=${encodeURIComponent(uri)}&limit=${LINK_LIMIT}`);
  } catch (error) {
    setStatus(`<span style="color:#dc3545;">Could not expand: ${escapeHtml(String(error.message || error))}</span>`);
    busy = false;
    return;
  }

  expanded.add(uri);
  node.addClass('expanded');

  if (data.links.length === 0) {
    setStatus(`<strong>${escapeHtml(data.label)}</strong> has no links to other resources.`);
    busy = false;
    return;
  }

  // The resource at the far end of each link, with its print name
  const others = data.links.map(l => l.direction === 'out'
    ? { uri: l.object, label: l.object_label }
    : { uri: l.subject, label: l.subject_label });

  // New neighbours start on a circle around the clicked node, so the layout opens outwards from it
  const center = node.position();
  const newUris = [...new Set(others.map(o => o.uri))].filter(u => cy.getElementById(u).empty());
  const radius = 120 + newUris.length * 6;

  cy.batch(() => {
    data.links.forEach((link, idx) => {
      const other = others[idx];
      if (cy.getElementById(other.uri).empty()) {
        const angle = (2 * Math.PI * newUris.indexOf(other.uri)) / newUris.length;
        addNode(other.uri, other.label, data.styles[other.uri], {
          x: center.x + radius * Math.cos(angle),
          y: center.y + radius * Math.sin(angle)
        });
      }
      // One edge per triple, whichever end it was expanded from; remember who added it
      const edgeId = `${link.subject}\u0000${link.predicate}\u0000${link.object}`;
      const edge = cy.getElementById(edgeId);
      if (edge.empty()) {
        cy.add({
          group: 'edges',
          data: { id: edgeId, source: link.subject, target: link.object,
                  label: link.predicate_label, predicate: link.predicate, owners: [uri] }
        });
      } else if (!edge.data('owners').includes(uri)) {
        edge.data('owners', [...edge.data('owners'), uri]);
      }
    });
  });

  const notes = [];
  const shownOut = data.links.filter(l => l.direction === 'out').length;
  const shownIn = data.links.length - shownOut;
  if (data.outbound_total > shownOut) notes.push(`${shownOut} of ${data.outbound_total.toLocaleString()} outbound`);
  if (data.inbound_total > shownIn) notes.push(`${shownIn} of ${data.inbound_total.toLocaleString()} inbound`);
  if (notes.length) {
    setStatus(`Showing ${notes.join(' and ')} links for <strong>${escapeHtml(data.label)}</strong>.`);
  }

  await relayout(node);
  busy = false;
}

function collapseNode(node) {
  const uri = node.id();
  expanded.delete(uri);
  node.removeClass('expanded');
  // Drop this node's claim on the edges it added; remove edges nobody else added
  node.connectedEdges().forEach(edge => {
    const owners = edge.data('owners').filter(o => o !== uri);
    if (owners.length === 0) {
      edge.remove();
    } else {
      edge.data('owners', owners);
    }
  });
  pruneUnreachable();
}

/**
 * Remove nodes that are no longer connected to any seed (edges count in either direction).
 */
function pruneUnreachable() {
  const reachable = new Set();
  const queue = [...seeds].filter(id => cy.getElementById(id).nonempty());
  queue.forEach(id => reachable.add(id));
  while (queue.length) {
    const id = queue.shift();
    cy.getElementById(id).neighborhood('node').forEach(n => {
      if (!reachable.has(n.id())) {
        reachable.add(n.id());
        queue.push(n.id());
      }
    });
  }
  const orphans = cy.nodes().filter(n => !reachable.has(n.id()));
  orphans.forEach(n => expanded.delete(n.id()));
  orphans.remove();
}

/**
 * Re-lay out the whole graph around a fixed anchor node.
 * The force-directed layout runs without animation (no visible springing); then the anchor
 * is restored to its old position and every other node animates directly to its new place.
 */
async function relayout(anchor) {
  const anchorPos = { ...anchor.position() };
  const start = new Map();
  cy.nodes().forEach(n => start.set(n.id(), { ...n.position() }));

  const layout = cy.layout({
    name: 'cose',
    animate: false,
    randomize: false,
    fit: false,
    nodeDimensionsIncludeLabels: true,
    idealEdgeLength: () => 140,
    edgeElasticity: () => 100,
    nodeRepulsion: () => 600000,
    nodeOverlap: 20,
    gravity: 0.2,
    componentSpacing: 120,
    numIter: 1500
  });
  const done = layout.promiseOn('layoutstop');
  layout.run();
  await done;

  // Keep the clicked node exactly where it was by shifting the whole result
  const dx = anchorPos.x - anchor.position().x;
  const dy = anchorPos.y - anchor.position().y;
  const target = new Map();
  cy.nodes().forEach(n => {
    const p = n.position();
    target.set(n.id(), { x: p.x + dx, y: p.y + dy });
  });

  // Jump back to the starting positions, then glide to the new ones
  cy.batch(() => cy.nodes().forEach(n => n.position(start.get(n.id()))));
  const animations = cy.nodes().map(n =>
    n.animation({ position: target.get(n.id()) }, { duration: 350, easing: 'ease-out' }).play().promise()
  );
  await Promise.all(animations);
}

/**
 * Fit the whole Explorer graph on screen.
 */
export function fitExplorer() {
  if (!cy || cy.nodes().empty()) return;
  cy.animate({ fit: { eles: cy.nodes(), padding: 40 } }, { duration: 300 });
}

/**
 * Remove everything from the Explorer.
 */
export function clearExplorer() {
  seeds.clear();
  expanded.clear();
  busy = false;
  if (cy) cy.elements().remove();
  showSelection(null);
}

/**
 * Called when the Explorer tab becomes visible, so Cytoscape picks up the container size.
 */
export function onExplorerShown() {
  if (cy) cy.resize();
}

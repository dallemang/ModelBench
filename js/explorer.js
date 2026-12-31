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
 * Right-clicking a node (a two-finger click on a trackpad) opens a menu of its properties,
 * to expand one at a time. Where a property has several values, they are first shown as a
 * placeholder node per type, such as "Listing (2)": double-clicking it shows them all, and
 * its own menu shows them one by one.
 *
 * A single node can be hidden with the X that appears when the pointer is over it
 * (explorer-hide.js), or from its menu.
 *
 * Clicking a node or link shows it in the details panel (explorer-panel.js).
 *
 * Nodes can be styled by type: ms:style statements on classes, usually in a *.view.ttl file.
 * The backend works out each node's style (inheritance and overrides); see ontology/ms.ttl.
 *
 * View files can also have layout rules (ms:layout), which replace the cose layout
 * (layout-rules.js). They are followed whenever something is added, and when they change.
 */

import { apiGet, apiPost } from './api.js';
import { showResourceSummary, showPropertyDetails, showPlaceholderDetails, clearExplorerDetails } from './explorer-panel.js';
import { openMenu, closeMenu } from './explorer-menu.js';
import { showPins } from './explorer-pins.js';
import { glide, inBatch } from './glide.js';
import { showHideButton } from './explorer-hide.js';
import { positionsByRules } from './layout-rules.js';

let cy = null;
const seeds = new Set();     // node ids (URIs) added via openInExplorer
const expanded = new Set();  // node ids whose outbound links are currently shown
let busy = false;            // an expansion/layout is in progress
let rulesInUse = '';         // the layout rules at the last layout, to notice changes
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
 * Read a list of layers of stripes, the top one first, as in CSS.
 * @returns {Object[]|null} null if any of them is something other than stripes
 */
function parseStripeLayers(value) {
  const layers = value.split(/,(?=\s*repeating-linear-gradient\()/i).map(parseStripes);
  return layers.every(Boolean) ? layers : null;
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
 * Layers of stripes as an SVG image the size of the node. (Cytoscape has gradients, but not
 * repeating ones.) The stripes keep their width whatever the size of the node.
 */
function stripesImage(layers, width, height) {
  return 'data:image/svg+xml;utf8,' + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
      ${layers.map((layer, i) => stripesLayer(layer, `s${i}`, width, height)).reverse().join('')}
    </svg>`);
}

/** One layer of stripes, as SVG elements. */
function stripesLayer({ angle, stops }, id, width, height) {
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
  return `<linearGradient id="${id}" gradientUnits="userSpaceOnUse" spreadMethod="repeat" x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}">${stopTags}</linearGradient>
      <rect width="100%" height="100%" fill="url(#${id})"/>`;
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
  const stripes = parseStripeLayers(style['background-image'] || '');
  STYLE_PROPERTIES.filter(name => name in style).forEach(name => {
    const value = name === 'shape' ? EQUAL_SIDED[style.shape] || style.shape : style[name];
    if (name === 'background-image' ? stripes : cy.style().parse(name, value)) valid[name] = value;
    else {
      ignoredValues.add(`ms:${name} "${style[name]}"`);
      console.warn(`Ignored ms:${name} "${style[name]}" on ${label}: not a valid value`);
    }
  });
  if (!valid.color && (stripes || valid['background-color'])) {
    const colors = (stripes || []).flatMap(layer => layer.stops.map(stop => stop.color)).filter(color => color !== 'transparent');
    // The fill shows through where there are several layers
    if (valid['background-color'] && stripes?.length !== 1) colors.push(valid['background-color']);
    valid.color = readableTextColor(...colors);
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
    // A second outline behind a placeholder makes it look like a stack
    {
      selector: 'node.placeholder',
      style: { 'ghost': 'yes', 'ghost-offset-x': 7, 'ghost-offset-y': 7, 'ghost-opacity': 0.55 }
    },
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

  showPins(cy);
  showHideButton(cy, hideNode);
  cy.on('dbltap', 'node', evt => toggleNode(evt.target));
  cy.on('cxttap', 'node', evt => openNodeMenu(evt.target, evt.renderedPosition));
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
  } else if (ele.hasClass('placeholder')) {
    showPlaceholderDetails(ele.data(), ele.neighborhood('node').data('label'));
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

function restyle(node, style) {
  node.removeData(STYLE_PROPERTIES.map(styleField).join(' '));
  node.data(displayData(node.data('label'), style));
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

  const isPlaceholder = node => node.hasClass('placeholder');
  const { styles, class_styles } = await apiPost('/node_styles', {
    uris: cy.nodes().filter(n => !isPlaceholder(n)).map(n => n.id()),
    classes: cy.nodes('.placeholder').map(n => n.data('type')).filter(Boolean)
  });
  ignoredValues.clear();
  inBatch(cy, () => cy.nodes().forEach(node => {
    const style = isPlaceholder(node) ? class_styles[node.data('type')] : styles[node.id()];
    if (isPlaceholder(node)) node.data('classStyle', style);
    restyle(node, style);
  }));
  return [...ignoredValues];
}

/**
 * Get the layout rules for the nodes in the graph, and mark the pinned nodes.
 */
async function getLayoutRules() {
  const result = await apiPost('/layout_rules', {
    nodes: Object.fromEntries(cy.nodes().map(n => [n.id(), n.data('type') || null]))
  });
  const pinned = new Set(result.rules.filter(rule => rule.kind === 'pin').flatMap(rule => rule.nodes));
  inBatch(cy, () => cy.nodes().forEach(node => { node.toggleClass('pinned', pinned.has(node.id())); }));
  return result;
}

// Pinning or unpinning is not a reason to move anything, so pins are left out
const rulesText = rules => rules.filter(rule => rule.kind !== 'pin').map(rule => `${rule.text} ${rule.priority} ${rule.gap}`).join('\n');

/**
 * Get the layout rules again and, if they changed, move the nodes to follow them.
 * @returns {{moved: boolean, invalid: string[], idle: string[]}} whether the rules changed,
 *   what could not be used, and the rules that are about nothing in the graph
 */
export async function refreshExplorerLayout() {
  while (busy) await new Promise(resolve => setTimeout(resolve, 100));
  if (!cy || cy.nodes().empty()) return { moved: false, invalid: [], idle: [] };

  busy = true;
  try {
    const { rules, invalid } = await getLayoutRules();
    if (rulesText(rules) === rulesInUse) return { moved: false, invalid, idle: [] };
    const idle = await relayout();
    keepInView();
    return { moved: true, invalid, idle };
  } finally {
    busy = false;
  }
}

/**
 * Lay out the graph again as it is, for example after unpinning or dragging nodes.
 */
export async function redoExplorerLayout() {
  if (!cy || cy.nodes().empty()) return;
  if (busy) {
    showLayoutStatus('Still busy with the last change. Try Redo Layout again in a moment.');
    return;
  }
  busy = true;
  try {
    showLayoutStatus('Redoing the layout…');
    await relayout();
    keepInView();
    const status = document.getElementById('explorer-layout-status');
    if (!status.textContent) {
      const text = rulesInUse
        ? `Layout redone ${new Date().toLocaleTimeString()}, following every layout rule.`
        : `Layout redone ${new Date().toLocaleTimeString()}. No layout rules are loaded.`;
      showLayoutStatus(text);
      setTimeout(() => { if (status.textContent === text) showLayoutStatus(''); }, 6000);
    }
  } catch (error) {
    showLayoutStatus(`Could not redo the layout: ${error.message || error}`);
  } finally {
    busy = false;
  }
}

function showLayoutStatus(text) {
  document.getElementById('explorer-layout-status').textContent = text;
}

/** Fit the graph on screen if part of it is outside. */
function keepInView() {
  const box = cy.nodes().boundingBox();
  const view = cy.extent();
  if (box.x1 < view.x1 || box.x2 > view.x2 || box.y1 < view.y1 || box.y2 > view.y2) fitExplorer();
}

/**
 * Say in the toolbar how the last change to a view file went.
 * @param {{file, error}[]|null} errors - files that could not be used; null clears the message
 * @param {string[]} ignored - style values that aren't valid
 * @param {Object} layout - what refreshExplorerLayout() returned
 */
export function showStyleStatus(errors, ignored = [], { moved = false, invalid = [], idle = [] } = {}) {
  const el = document.getElementById('explorer-style-status');
  if (!el) return;
  const problems = (errors || []).map(e => `${e.file}: ${e.error} (its previous styles are kept)`);
  if (ignored.length) problems.push(`Not a valid value, ignored: ${ignored.join(', ')}`);
  if (invalid.length) problems.push(`Not a valid layout rule, ignored: ${invalid.join(', ')}`);
  const updated = `${moved ? 'Layout' : 'Styles'} updated ${new Date().toLocaleTimeString()}`
    + (idle.length ? `\nNothing in the diagram yet for: ${idle.join('; ')}` : '');
  el.classList.toggle('error', problems.length > 0);
  el.textContent = !errors ? ''
    : problems.length ? problems.join('\n')
    : updated;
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
  }
  if (!busy) {
    busy = true;
    try {
      const { rules } = await getLayoutRules();
      if (rulesText(rules)) await relayout();
    } catch (error) {
      console.warn('Could not get the layout rules:', error);
    } finally {
      busy = false;
    }
  }
  if (cy.nodes().length > 1 && node.inside()) cy.animate({ center: { eles: node } }, { duration: 300 });
}

async function toggleNode(node) {
  if (busy) return;
  if (node.hasClass('placeholder')) {
    await showItems(node, node.data('items').slice(0, LINK_LIMIT));
  } else if (expanded.has(node.id())) {
    collapseNode(node);
  } else {
    await expandNode(node);
  }
}

async function expandNode(node) {
  busy = true;
  const uri = node.id();
  try {
    const data = await apiGet(`/resource_links?uri=${encodeURIComponent(uri)}&limit=${LINK_LIMIT}`);
    if (!node.inside()) return;  // cleared meanwhile

    expanded.add(uri);
    node.addClass('expanded');
    if (data.links.length === 0) {
      setStatus(`<strong>${escapeHtml(data.label)}</strong> has no links to other resources.`);
      return;
    }

    addLinks(uri, data.links, data.styles, node.position());

    const notes = [];
    const shownOut = data.links.filter(l => l.direction === 'out').length;
    const shownIn = data.links.length - shownOut;
    if (data.outbound_total > shownOut) notes.push(`${shownOut} of ${data.outbound_total.toLocaleString()} outbound`);
    if (data.inbound_total > shownIn) notes.push(`${shownIn} of ${data.inbound_total.toLocaleString()} inbound`);
    if (notes.length) {
      setStatus(`Showing ${notes.join(' and ')} links for <strong>${escapeHtml(data.label)}</strong>.`);
    }

    await relayout(node);
  } catch (error) {
    setStatus(`<span style="color:#dc3545;">Could not expand: ${escapeHtml(String(error.message || error))}</span>`);
  } finally {
    busy = false;
  }
}

/**
 * Add links to the graph, with the resources at their far ends.
 * @param {string} uri - the resource being expanded; collapsing it removes the links again
 * @param {Object[]} links - as /resource_links returns them
 * @param {Object} styles - style by resource URI
 * @param {{x, y}} center - new nodes start on a circle around this point, so the layout opens outwards from it
 */
function addLinks(uri, links, styles, center) {
  // The resource at the far end of each link, with its print name
  const others = links.map(l => l.direction === 'out'
    ? { uri: l.object, label: l.object_label }
    : { uri: l.subject, label: l.subject_label });
  center = { ...center };
  const newUris = [...new Set(others.map(o => o.uri))].filter(u => cy.getElementById(u).empty());
  const radius = 120 + newUris.length * 6;

  inBatch(cy, () => {
    links.forEach((link, idx) => {
      const other = others[idx];
      if (cy.getElementById(other.uri).empty()) {
        const angle = (2 * Math.PI * newUris.indexOf(other.uri)) / newUris.length;
        addNode(other.uri, other.label, styles[other.uri], {
          x: center.x + radius * Math.cos(angle),
          y: center.y + radius * Math.sin(angle)
        });
      }
      // One edge per triple, whichever end it was expanded from; remember who added it
      const edgeId = linkId(link);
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
    updatePlaceholders();
  });
}

const linkId = link => `${link.subject}\u0000${link.predicate}\u0000${link.object}`;

/** The link between a resource and one value of a property, in the form /resource_links has. */
function linkTo(uri, { direction, predicate, predicate_label }, item) {
  const [subject, object] = direction === 'out' ? [{ uri }, item] : [item, { uri }];
  return {
    direction, predicate, predicate_label,
    subject: subject.uri, subject_label: subject.label, object: object.uri, object_label: object.label
  };
}

/**
 * Take the items whose links are now in the graph out of the placeholders, and put back those
 * whose links are gone. The links in the graph then belong to the placeholder's resource too,
 * as if they had been opened from it.
 */
function updatePlaceholders() {
  cy.nodes('.placeholder').forEach(placeholder => {
    const { owner, items, allItems, typeLabel, classStyle } = placeholder.data();
    const left = allItems.filter(item => {
      const edge = cy.getElementById(linkId(linkTo(owner, placeholder.data(), item)));
      if (edge.nonempty() && !edge.data('owners').includes(owner)) {
        edge.data('owners', [...edge.data('owners'), owner]);
      }
      return edge.empty();
    });
    if (left.length === 0) {
      placeholder.remove();
    } else if (left.length !== items.length) {
      placeholder.data({ items: left, label: placeholderLabel(typeLabel, left) });
      restyle(placeholder, classStyle);
    }
  });
}

const placeholderLabel = (typeLabel, items) => `${typeLabel} (${items.length.toLocaleString()})`;

/**
 * The menu of a node: a resource's properties, or a placeholder's items.
 */
async function openNodeMenu(node, renderedPosition) {
  if (busy) return;
  const box = cy.container().getBoundingClientRect();
  const at = { x: box.left + renderedPosition.x, y: box.top + renderedPosition.y };
  cy.elements().unselect();
  node.select();
  showSelection(node);

  if (node.hasClass('placeholder')) {
    openMenu(at, node.data('label'), [
      ...node.data('items').map(item => ({ label: item.label, detail: item.uri, action: () => showItems(node, [item]) })),
      { label: 'Hide', section: '', action: () => hideNode(node) }
    ]);
    return;
  }

  const uri = node.id();
  let properties;
  try {
    ({ properties } = await apiGet(`/link_properties?uri=${encodeURIComponent(uri)}`));
  } catch (error) {
    setStatus(`<span style="color:#dc3545;">Could not list the properties: ${escapeHtml(String(error.message || error))}</span>`);
    return;
  }
  if (busy || !node.inside() || !node.selected()) return;  // something else was done meanwhile

  const entries = ['out', 'in'].flatMap(direction => properties
    .filter(property => property.direction === direction)
    .map((property, i) => {
      const onScreen = node.connectedEdges().filter(edge => edge.data('predicate') === property.predicate
        && edge.data(direction === 'out' ? 'source' : 'target') === uri);
      // A placeholder stands for all of its items
      const shown = onScreen.reduce((sum, edge) => sum + (edge.connectedNodes('.placeholder').data('items')?.length || 1), 0);
      const all = shown >= property.count;
      return {
        label: `${all ? '✓ ' : ''}${property.predicate_label} (${property.count.toLocaleString()})`,
        detail: all ? 'Already shown' : property.predicate,
        disabled: all,
        ...(i === 0 && { section: direction === 'out' ? 'Outgoing' : 'Incoming' }),
        action: () => expandProperty(node, property)
      };
    }));
  const canCollapse = node.connectedEdges().some(edge => edge.data('owners').includes(uri));
  if (canCollapse) {
    entries.push({ label: 'Collapse', section: '', action: () => { if (!busy) collapseNode(node); } });
  }
  entries.push({ label: 'Hide', ...(!canCollapse && { section: '' }), action: () => hideNode(node) });
  openMenu(at, node.data('label'), entries);
}

/**
 * Show the values of one property of a node. Values already in the graph are just linked.
 * For the rest, a type with one value gets that value; a type with more gets a placeholder.
 */
async function expandProperty(node, property) {
  if (busy) return;
  busy = true;
  const uri = node.id();
  const { predicate, predicate_label, direction } = property;
  try {
    const { groups } = await apiGet(`/link_values?uri=${encodeURIComponent(uri)}`
      + `&predicate=${encodeURIComponent(predicate)}&direction=${direction}`);
    const direct = [];
    const placeholders = [];
    groups.forEach(({ type, type_label, items }) => {
      const rest = items.filter(item => cy.getElementById(item.uri).empty());
      direct.push(...items.filter(item => !rest.includes(item)));
      if (rest.length === 1) direct.push(rest[0]);
      else if (rest.length > 1) placeholders.push({ type, typeLabel: type_label || 'no type', items: rest });
    });
    const { styles, class_styles } = await apiPost('/node_styles', {
      uris: direct.map(item => item.uri), classes: placeholders.map(p => p.type).filter(Boolean)
    });
    if (!node.inside()) return;  // cleared meanwhile

    const { x, y } = node.position();
    inBatch(cy, () => {
      placeholders.forEach(({ type, typeLabel, items }, i) => {
        const id = ['placeholder', uri, direction, predicate, type].join('\u0000');
        if (cy.getElementById(id).nonempty()) return;
        const angle = Math.PI / 2 + (2 * Math.PI * i) / placeholders.length;
        const classStyle = class_styles[type];
        addNode(id, placeholderLabel(typeLabel, items), classStyle, { x: x + 120 * Math.cos(angle), y: y + 120 * Math.sin(angle) })
          .addClass('placeholder')
          .data({ owner: uri, direction, predicate, predicate_label, type, typeLabel, items, allItems: items, classStyle });
        const [source, target] = direction === 'out' ? [uri, id] : [id, uri];
        cy.add({
          group: 'edges',
          data: { id: linkId({ subject: source, predicate, object: target }), source, target,
                  label: predicate_label, predicate, owners: [uri] }
        });
      });
    });
    addLinks(uri, direct.map(item => linkTo(uri, property, item)), styles, node.position());
    await relayout(node);
  } catch (error) {
    setStatus(`<span style="color:#dc3545;">Could not expand: ${escapeHtml(String(error.message || error))}</span>`);
  } finally {
    busy = false;
  }
}

/**
 * Take items out of a placeholder and show them as nodes of their own.
 */
async function showItems(placeholder, items) {
  if (busy) return;
  busy = true;
  try {
    const { styles } = await apiPost('/node_styles', { uris: items.map(item => item.uri) });
    if (!placeholder.inside()) return;  // cleared meanwhile

    const owner = cy.getElementById(placeholder.data('owner'));
    addLinks(owner.id(), items.map(item => linkTo(owner.id(), placeholder.data(), item)), styles, placeholder.position());

    const selected = placeholder.inside() ? placeholder : owner;
    cy.elements().unselect();
    selected.select();
    showSelection(selected);
    if (placeholder.inside() && items.length > 1) {
      setStatus(`Added ${items.length} items. Double-click <strong>${escapeHtml(placeholder.data('label'))}</strong> again for more.`);
    }
    await relayout(owner);
  } catch (error) {
    setStatus(`<span style="color:#dc3545;">Could not expand: ${escapeHtml(String(error.message || error))}</span>`);
  } finally {
    busy = false;
  }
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
 * Take one node out of the graph, with whatever was only there because of it. Nothing else
 * moves. Double-clicking a node it was expanded from brings it back.
 */
function hideNode(node) {
  if (busy || !node.inside()) return;
  const uri = node.id();
  // The nodes it was expanded from no longer show all their links, so they can be expanded again
  node.connectedEdges().forEach(edge => edge.data('owners').filter(owner => owner !== uri).forEach(owner => {
    expanded.delete(owner);
    cy.getElementById(owner).removeClass('expanded');
  }));
  expanded.delete(uri);
  inBatch(cy, () => {
    node.remove();
    if (seeds.delete(uri)) {
      // What is still linked to something else stays, although the resource it all started from is gone
      cy.elements().components().forEach(part => {
        if (part.edges().nonempty() && !part.nodes().some(n => seeds.has(n.id()))) {
          seeds.add(part.nodes().max(n => n.degree()).ele.id());
        }
      });
    }
    pruneUnreachable();
    updatePlaceholders();
  });
  if (cy.$(':selected').empty()) showSelection(null);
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
 * Re-lay out the whole graph, by the layout rules if there are any. Every node animates
 * directly to its new place, except the pinned nodes, which stay where they are.
 * @param {Object} [anchor] - a node to keep where it is, if nothing is pinned
 * @returns {string[]} the layout rules that are about nothing in the graph
 */
async function relayout(anchor) {
  let rules = [];
  let problem = '';
  try {
    ({ rules } = await getLayoutRules().catch(getLayoutRules));  // once more if it fails
  } catch (error) {
    console.warn('Could not get the layout rules:', error);
    problem = `Could not get the layout rules (${error.message || error}), so this layout is without them. Try Redo Layout.`;
  }
  if (cy.nodes().empty()) return [];  // cleared meanwhile

  const { positions, unmet, idle } = rules.length
    ? positionsByRules(cy, rules)
    : { positions: await cosePositions(), unmet: [], idle: [] };
  rulesInUse = rulesText(rules);
  showLayoutStatus(problem || (unmet.length ? `Layout rules not fully followed: ${unmet.join('; ')}` : ''));

  // Shift the whole result to keep the anchor, or else the middle of the graph, in place
  const shift = { x: 0, y: 0 };
  if (cy.nodes('.pinned').empty()) {
    const still = anchor?.inside() ? anchor : cy.nodes();
    still.forEach(n => {
      shift.x += (n.position().x - positions.get(n.id()).x) / still.length;
      shift.y += (n.position().y - positions.get(n.id()).y) / still.length;
    });
  }
  positions.forEach(place => {
    place.x += shift.x;
    place.y += shift.y;
  });
  await glide(cy, positions);
  return idle;
}

/**
 * Positions from Cytoscape's force-directed layout, which runs without being seen.
 */
async function cosePositions() {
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

  const positions = new Map(cy.nodes().map(n => [n.id(), { ...n.position() }]));
  inBatch(cy, () => cy.nodes().forEach(n => n.position(start.get(n.id()))));
  return positions;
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
  closeMenu();
  rulesInUse = '';
  showLayoutStatus('');
  if (cy) cy.elements().remove();
  showSelection(null);
}

/**
 * Called when the Explorer tab becomes visible, so Cytoscape picks up the container size.
 */
export function onExplorerShown() {
  if (cy) cy.resize();
}

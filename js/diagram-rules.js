/**
 * Layout rules (ms:layout, see ontology/ms.ttl) in the Class Diagram. They are the Explorer's
 * rules, about terms such as rdfs:subClassOf and owl:unionOf; layout-rules.js follows them.
 *
 * The diagram is first placed by the layout chosen in the toolbar. The rules, if there are any,
 * then start from there.
 */

import { apiPost } from './api.js';
import { showPins } from './explorer-pins.js';
import { glide, inBatch, shiftToKeep } from './glide.js';
import { positionsByRules, rulesText } from './layout-rules.js';

const SUBCLASS_OF = 'http://www.w3.org/2000/01/rdf-schema#subClassOf';

let diagram = null;             // { cy, start: Map of the chosen layout's positions, rulesInUse }
let working = Promise.resolve();  // layouts run one after the other

const classNodes = cy => cy.nodes('[type="class"], [type="expression"]');
const predicateOf = edge => edge.data('predicate') || edge.data('propertyUri')
  || (edge.data('type') === 'subclass' ? SUBCLASS_OF : undefined);
const labelOf = edge => edge.data('type') === 'property' ? edge.data('label') : '';  // only these are drawn

function showStatus(text) {
  document.getElementById('diagram-layout-status').textContent = text;
}

async function getRules(cy) {
  const request = () => apiPost('/layout_rules', {
    view: 'class-diagram',
    nodes: Object.fromEntries(classNodes(cy).map(node => [node.id(), node.data('term') || null]))
  });
  const result = await request().catch(request);  // once more if it fails
  if (cy.destroyed()) return result;
  const pinned = new Set(result.rules.filter(rule => rule.kind === 'pin').flatMap(rule => rule.nodes));
  inBatch(cy, () => classNodes(cy).forEach(node => { node.toggleClass('pinned', pinned.has(node.id())); }));
  return result;
}

/**
 * Where the nodes go: by the rules, or else where the chosen layout put them.
 * @param {boolean} afresh - start from the chosen layout, not from where the nodes are now
 */
function placesFor({ cy, start }, rules, afresh) {
  const nodes = classNodes(cy);
  if (!rulesText(rules)) {
    return {
      positions: new Map(nodes.map(node => [node.id(),
        { ...(!node.hasClass('pinned') && start.get(node.id()) || node.position()) }])),
      unmet: [], idle: []
    };
  }
  const edges = cy.edges('[type="subclass"], [type="property"]');
  inBatch(cy, () => {
    nodes.forEach(node => { node.data({ w: node.width(), h: node.height() }); });
    edges.forEach(edge => { edge.data('predicate', predicateOf(edge)); });
  });
  return positionsByRules({ nodes: () => nodes, edges: () => edges }, rules, { labelOf, start: afresh ? start : undefined });
}

/** Run a layout after any that is still going on. Problems are shown in the toolbar. */
function next(layout) {
  const current = diagram;
  working = working.then(async () => {
    if (!current || current.cy.destroyed()) return undefined;
    try {
      return await layout(current);
    } catch (error) {
      console.warn('Could not lay out the Class Diagram:', error);
      showStatus(`Could not follow the layout rules: ${error.message || error}. Try Redo Layout.`);
      return undefined;
    }
  });
  return working;
}

async function arrange(current, rules, afresh, fit) {
  const { cy } = current;
  showStatus('Laying out…');
  await new Promise(resolve => setTimeout(resolve, 30));  // so that this shows first
  const { positions, unmet, idle } = placesFor(current, rules, afresh);
  current.rulesInUse = rulesText(rules);
  if (!afresh && cy.nodes('.pinned').empty()) shiftToKeep(positions, classNodes(cy));
  await glide(cy, positions);
  showStatus(unmet.length ? `Layout rules not fully followed: ${unmet.join('; ')}` : '');
  if (!cy.destroyed() && cy.width()) fit();  // no width in a hidden tab, which fits when shown
  return idle;
}

/**
 * Follow the rules in a new diagram, once its own layout is done.
 * @param {Object} cy - the diagram
 * @param {function} fit - fits the diagram on screen
 */
export function followRulesIn(cy, fit) {
  diagram = {
    cy, fit, rulesInUse: '',
    start: new Map(classNodes(cy).map(node => [node.id(), { ...node.position() }]))
  };
  showPins(cy);
  showStatus('');
  next(async current => {
    const { rules } = await getRules(cy);
    if (rulesText(rules) && !cy.destroyed()) await arrange(current, rules, true, fit);
  });
}

/**
 * Get the rules again and, if they changed, move the nodes to follow them.
 * @returns {{moved: boolean, invalid: string[], idle: string[]}|undefined} as for the Explorer
 */
export function refreshDiagramLayout() {
  return next(async current => {
    const { rules, invalid } = await getRules(current.cy);
    if (current.cy.destroyed()) return undefined;
    if (rulesText(rules) === current.rulesInUse) return { moved: false, invalid, idle: [] };
    return { moved: true, invalid, idle: await arrange(current, rules, !rulesText(rules), current.fit) };
  });
}

/** Lay the diagram out again from the chosen layout, for example after dragging nodes. */
export function redoDiagramLayout() {
  return next(async current => {
    const { rules } = await getRules(current.cy);
    if (!current.cy.destroyed()) await arrange(current, rules, true, current.fit);
  });
}

/**
 * Draws anonymous OWL classes (restrictions, unions, intersections, complements) in the
 * Class Diagram. The backend describes them; see ClassExpressionReader in hierarchy.py.
 *
 * A restriction is a line to the class it is about, labelled with a quantifier or a
 * cardinality. Unions, intersections and complements are tiny nodes that point to their parts.
 */

const SYMBOLS = { union: '\u222a', intersection: '\u2229', complement: '\u00ac', restriction: '' };
const EQUIVALENT = '\u2261';
const OWL = 'http://www.w3.org/2002/07/owl#';
// What layout rules know the tiny nodes and the lines to their parts by
const TERMS = {
  union: OWL + 'unionOf', intersection: OWL + 'intersectionOf', complement: OWL + 'complementOf', restriction: OWL + 'Restriction'
};
const UNKNOWN_COLORS = { root: '#6C757D', descendant: '#6C757D', orphaned: '#6C757D' };

const isCardinality = quantifier => quantifier.startsWith('[');

function restrictionLabel({ quantifier, property_label }) {
  return isCardinality(quantifier) ? `${property_label} ${quantifier}` : `${quantifier} ${property_label}`;
}

function eachClass(hierarchy, visit) {
  const seen = new Set();
  const walk = node => {
    if (seen.has(node.uri)) return;
    seen.add(node.uri);
    visit(node);
    (node.children || []).forEach(walk);
  };
  hierarchy.forEach(walk);
}

/**
 * Pick a free spot for a new node: as near as possible to where it is wanted.
 */
function createPlacer(nodes) {
  const taken = nodes.map(n => n.position);
  const isFree = p => !taken.some(t => Math.abs(t.x - p.x) < 85 && Math.abs(t.y - p.y) < 45);
  return wanted => {
    let spot = wanted;
    for (let i = 1; !isFree(spot) && i < 200; i++) {
      const angle = i * 2.4;  // golden angle: an even spiral outwards
      const radius = 22 * Math.sqrt(i);
      spot = { x: wanted.x + radius * Math.cos(angle), y: wanted.y + radius * Math.sin(angle) };
    }
    taken.push(spot);
    return spot;
  };
}

/**
 * Add the nodes and edges for every class's anonymous superclasses and equivalent classes.
 * Everything added carries `expression: true`, so the diagram can hide it. Existing nodes
 * keep their positions, so hiding and showing never moves anything.
 * @param {Array} hierarchy - Class hierarchy from the backend
 * @param {Array} nodes - Cytoscape nodes, already placed; added to
 * @param {Array} edges - Cytoscape edges; added to
 */
export function addClassExpressions(hierarchy, nodes, edges) {
  const positions = new Map(nodes.map(n => [n.data.id, n.position]));
  const place = createPlacer(nodes);
  const drawnFrom = new Map();  // node id -> how many anonymous classes it points to
  let count = 0;

  function addNode(data, wanted) {
    const position = place(wanted);
    nodes.push({ data: { ...data, expression: true }, position });
    positions.set(data.id, position);
    return data.id;
  }

  function addEdge(source, target, label, type = 'property', extra = {}) {
    edges.push({ data: { id: `expression_${count++}`, source, target, label, type, expression: true, ...extra } });
  }

  function namedClasses(expression) {
    if (expression.type === 'class') return [expression.uri];
    return (expression.members || [expression.filler]).flatMap(namedClasses);
  }

  // Id of the node for an expression, adding the node if needed. `from` is the node that will point to it.
  function nodeFor(expression, from) {
    const start = positions.get(from);
    if (expression.type === 'class') {
      if (positions.has(expression.uri)) return expression.uri;
      return addNode({
        id: expression.uri, label: expression.label, type: 'class', category: 'orphaned',
        graph_source: 'property_range', color_scheme: UNKNOWN_COLORS
      }, { x: start.x, y: start.y + 130 });
    }

    // Halfway to the parts that are already in the diagram, and off to one side so its
    // lines don't cover a direct line between the same classes. Sides alternate.
    const parts = namedClasses(expression).map(uri => positions.get(uri)).filter(Boolean);
    const middle = axis => parts.reduce((sum, p) => sum + p[axis], 0) / parts.length;
    let wanted = { x: start.x, y: start.y + 70 };
    if (parts.length) {
      const dx = middle('x') - start.x;
      const dy = middle('y') - start.y;
      const length = Math.hypot(dx, dy) || 1;
      const turn = drawnFrom.get(from) || 0;
      drawnFrom.set(from, turn + 1);
      const side = (turn % 2 ? -1 : 1) * (60 + 40 * Math.floor(turn / 2));
      wanted = { x: start.x + dx / 2 - side * dy / length, y: start.y + dy / 2 + side * dx / length };
    }
    const id = addNode({ id: `expression_node_${count++}`, label: SYMBOLS[expression.type], type: 'expression', term: TERMS[expression.type] }, wanted);
    if (expression.type === 'restriction') {
      addRestriction(id, expression);
    } else {
      expression.members.forEach(member => {
        if (member.type === 'restriction') addRestriction(id, member);
        else addEdge(id, nodeFor(member, id), '', 'property', { predicate: TERMS[expression.type] });
      });
    }
    return id;
  }

  function addRestriction(source, restriction, prefix = '') {
    addEdge(source, nodeFor(restriction.filler, source), prefix + restrictionLabel(restriction),
      'property', { propertyUri: restriction.property });
  }

  eachClass(hierarchy, node => {
    if (!positions.has(node.uri)) return;
    (node.expressions || []).forEach(expression => {
      const equivalent = expression.relation === 'equivalentClass';
      if (expression.type === 'restriction') {
        addRestriction(node.uri, expression, equivalent ? `${EQUIVALENT} ` : '');
      } else if (equivalent) {
        addEdge(node.uri, nodeFor(expression, node.uri), EQUIVALENT, 'property', { predicate: OWL + 'equivalentClass' });
      } else {
        addEdge(node.uri, nodeFor(expression, node.uri), 'subClassOf', 'subclass');
      }
    });
  });
}

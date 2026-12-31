/**
 * Layout rules for the Explorer and the Class Diagram (ms:layout, see ontology/ms.ttl).
 *
 * The rules become constraints on the x and y of pairs of nodes. They are taken in order of
 * priority, and a constraint that contradicts the ones before it, or would put one node on top
 * of another, is left out, so a rule is followed as far as the others allow. WebCola then finds
 * positions that keep linked nodes together and nodes from overlapping, within those constraints.
 */

import cola from 'webcola/dist/src/layout.js';

const GAP = 60;        // room between nodes that a rule places beside each other, unless it has an ms:gap
const MARGIN = 30;     // room between any two nodes
const CHAR_WIDTH = 7;  // of a link's label, approximately

// Rules of equal priority, most specific first
const KINDS = ['relation', 'link', 'order', 'align', 'side'];

// The axis each direction is on, and whether it goes the way the axis does (y goes down)
const DIRECTIONS = {
  right: ['x', true], left: ['x', false], down: ['y', true], up: ['y', false],
  below: ['y', true], above: ['y', false], bottom: ['y', true], top: ['y', false]
};

/**
 * A set of constraints that can all hold at once: for each axis, "b is at least `gap` after a".
 * It keeps an example position for every node, which shows that they can.
 */
class Constraints {
  constructor(width, height) {
    const count = width.length;
    this.size = { x: width, y: height };
    this.list = [];
    // The extra node is the origin, which pinned nodes are measured from
    this.origin = count;
    this.position = { x: new Array(count + 1).fill(0), y: new Array(count + 1).fill(0) };
    this.after = { x: [], y: [] };
    for (let i = 0; i <= count; i++) {
      this.after.x.push([]);
      this.after.y.push([]);
    }
  }

  /**
   * Add constraints together. If they contradict the ones already there, or make nodes
   * overlap, add none of them.
   */
  add(constraints) {
    const saved = { x: [...this.position.x], y: [...this.position.y] };
    const added = [];
    const fits = constraints.every(({ axis, a, b, gap, exact }) => [
      [a, b, gap],
      ...(exact ? [[b, a, -gap]] : [])
    ].every(([from, to, distance]) => {
      this.after[axis][from].push([to, distance]);
      added.push(this.after[axis][from]);
      return this.push(axis, from, to, distance);
    })) && !(constraints.some(c => c.exact) && this.overlaps([...this.list, ...constraints]));
    if (fits) {
      this.list.push(...constraints);
    } else {
      added.reverse().forEach(edges => edges.pop());
      this.position = saved;
    }
    return fits;
  }

  /** Whether exact constraints on both axes put any two nodes on top of each other. */
  overlaps(constraints) {
    const x = this.offsets('x', constraints);
    const y = this.offsets('y', constraints);
    const fixedTogether = new Map();  // nodes whose places relative to each other are settled
    this.size.x.forEach((_, node) => {
      const key = `${x[node].block},${y[node].block}`;
      fixedTogether.set(key, [...(fixedTogether.get(key) || []), node]);
    });
    const apart = (offsets, size, a, b) =>
      Math.abs(offsets[a].offset - offsets[b].offset) >= (size[a] + size[b]) / 2;
    return [...fixedTogether.values()].some(nodes => nodes.some((a, i) => nodes.slice(i + 1).some(b =>
      !apart(x, this.size.x, a, b) && !apart(y, this.size.y, a, b))));
  }

  /** For each node, the block of nodes it is tied to by exact constraints, and its place in it. */
  offsets(axis, constraints) {
    const ties = this.position[axis].map(() => []);
    constraints.filter(c => c.axis === axis && c.exact).forEach(({ a, b, gap }) => {
      ties[a].push([b, gap]);
      ties[b].push([a, -gap]);
    });
    const found = [];
    ties.forEach((_, block) => {
      if (found[block]) return;
      found[block] = { block, offset: 0 };
      const queue = [block];
      while (queue.length) {
        const node = queue.pop();
        ties[node].filter(([next]) => !found[next]).forEach(([next, gap]) => {
          found[next] = { block, offset: found[node].offset + gap };
          queue.push(next);
        });
      }
    });
    return found;
  }

  /** Move nodes along until the new constraint holds. If that moves its own start, it can't. */
  push(axis, from, to, distance) {
    const position = this.position[axis];
    if (from === to) return distance <= 0;
    const queue = [[to, position[from] + distance]];
    while (queue.length) {
      const [node, least] = queue.shift();
      if (position[node] >= least - 1e-6) continue;
      if (node === from) return false;
      position[node] = least;
      this.after[axis][node].forEach(([next, gap]) => queue.push([next, least + gap]));
    }
    return true;
  }
}

/**
 * The rules as text, to notice when they change. Pinning or unpinning is not a reason to move
 * anything, so pins are left out.
 */
export const rulesText = rules => rules.filter(rule => rule.kind !== 'pin')
  .map(rule => `${rule.text} ${rule.priority} ${rule.gap}`).join('\n');

/**
 * Positions for all nodes that follow the rules.
 * @param {{nodes: function, edges: function}} graph - a Cytoscape graph, or part of one. Its nodes
 *   have their size as data (w and h), and its edges their predicate
 * @param {Object[]} rules - from /layout_rules
 * @param {Object} [options]
 * @param {function} [options.labelOf] - the label that an edge shows
 * @param {Map} [options.start] - positions to start from, by node id, instead of the current ones
 * @returns {{positions: Map, unmet: string[], idle: string[]}} the position of each node id, the
 *   rules that could not be followed everywhere, and the rules that are about nothing in the graph
 */
export function positionsByRules(graph, rules, { labelOf = edge => edge.data('label'), start = new Map() } = {}) {
  const elements = graph.nodes().toArray();
  const index = new Map(elements.map((node, i) => [node.id(), i]));
  const width = elements.map(node => node.data('w'));
  const height = elements.map(node => node.data('h'));
  const pinned = new Set(rules.filter(rule => rule.kind === 'pin').flatMap(rule => rule.nodes));
  const links = graph.edges().filter(edge => edge.source().id() !== edge.target().id()).map(edge => ({
    source: index.get(edge.source().id()), target: index.get(edge.target().id()),
    predicate: edge.data('predicate'), labelWidth: (labelOf(edge) || '').length * CHAR_WIDTH + 40
  }));
  const labelBetween = new Map();
  links.forEach(({ source, target, labelWidth }) => [[source, target], [target, source]].forEach(pair => {
    labelBetween.set(pair.join(), Math.max(labelWidth, labelBetween.get(pair.join()) || 0));
  }));

  // Distance between the centers of two nodes that are side by side on an axis
  const distance = (axis, a, b, gap) => axis === 'x'
    ? (width[a] + width[b]) / 2 + Math.max(gap ?? GAP, labelBetween.get(`${a},${b}`) || 0)
    : (height[a] + height[b]) / 2 + (gap ?? GAP);
  // b goes in the given direction from a
  const beside = (direction, a, b, { exact = false, gap } = {}) => {
    const [axis, forwards] = DIRECTIONS[direction];
    const [first, second] = forwards ? [a, b] : [b, a];
    return { axis, a: first, b: second, gap: distance(axis, first, second, gap), exact };
  };
  const inLine = (axis, a, b) => ({ axis, a, b, gap: 0, exact: true });

  const constraints = new Constraints(width, height);
  pinned.forEach(id => {
    const { x, y } = elements[index.get(id)].position();
    constraints.add([
      { axis: 'x', a: constraints.origin, b: index.get(id), gap: x, exact: true },
      { axis: 'y', a: constraints.origin, b: index.get(id), gap: y, exact: true }
    ]);
  });

  const unmet = [];
  const idle = [];
  const shared = [];  // nodes directly beside several others: [axis, node, the others]
  const rows = [];    // those of them whose rule has a gap: [axis, node, the others, gap]

  // Pairs of nodes, the second in some direction from the first
  function placePairs({ direction, adjacent, gap }, pairs) {
    const [axis] = DIRECTIONS[direction];
    const across = axis === 'x' ? 'y' : 'x';
    const partners = new Map();
    pairs.flat().forEach(node => partners.set(node, (partners.get(node) || 0) + 1));
    if (adjacent) {
      partners.forEach((count, node) => {
        if (count === 1) return;
        const others = pairs.filter(pair => pair.includes(node)).map(([a, b]) => a === node ? b : a);
        shared.push([axis, node, others]);
        if (gap !== null) rows.push([across, node, others, gap]);
      });
    }
    const failed = pairs.filter(([a, b]) => {
      if (!adjacent) return !constraints.add([beside(direction, a, b, { gap })]);
      // Directly beside: close by, and level too if neither has another partner to share with
      const single = partners.get(a) === 1 && partners.get(b) === 1;
      const level = inLine(across, a, b);
      if (constraints.add([beside(direction, a, b, { exact: true, gap }), ...(single ? [level] : [])])) return false;
      // Otherwise as much of that as possible, and the rule counts as not followed
      constraints.add([beside(direction, a, b, { exact: true, gap })])
        || constraints.add([beside(direction, a, b, { gap }), ...(single ? [level] : [])])
        || constraints.add([beside(direction, a, b, { gap })]);
      return true;
    });
    return [failed.length, pairs.length];
  }

  const follow = {
    relation(rule) {
      const others = new Set(rule.others.map(id => index.get(id)));
      const pairs = rule.nodes.map(id => index.get(id)).flatMap(node => [...others]
        .filter(other => other !== node && (!rule.linked_only || labelBetween.has(`${node},${other}`)))
        .map(other => [other, node]));
      return placePairs(rule, pairs);
    },
    link(rule) {
      const pairs = links.filter(link => rule.predicates.includes(link.predicate)).map(link => [link.source, link.target]);
      return placePairs(rule, [...new Map(pairs.map(pair => [pair.join(), pair])).values()]);
    },
    order({ direction, groups, gap }) {
      const steps = groups.slice(1).flatMap((group, i) => groups[i].flatMap(before =>
        group.map(after => [index.get(before), index.get(after)])));
      return [steps.filter(([a, b]) => !constraints.add([beside(direction, a, b, { gap })])).length, steps.length];
    },
    align({ direction, nodes }) {
      const [first, ...rest] = nodes.map(id => index.get(id));
      const axis = direction === 'row' ? 'y' : 'x';
      return [rest.filter(node => !constraints.add([inLine(axis, first, node)])).length, rest.length];
    },
    side({ direction, nodes, gap }) {
      const members = new Set(nodes.map(id => index.get(id)));
      const others = elements.map((_, i) => i).filter(i => !members.has(i));
      const pairs = [...members].flatMap(member => others.map(other => [other, member]));
      return [pairs.filter(([a, b]) => !constraints.add([beside(direction, a, b, { gap })])).length, pairs.length];
    }
  };
  rules.filter(rule => rule.kind !== 'pin')
    .sort((a, b) => b.priority - a.priority || KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind))
    .forEach(rule => {
      const [failed, total] = follow[rule.kind](rule);
      if (total === 0) idle.push(rule.text);
      else if (failed) unmet.push(`${rule.text} (${failed} of ${total})`);
    });

  const nodes = elements.map((node, i) => ({
    ...(!pinned.has(node.id()) && start.get(node.id()) || node.position()), width: width[i] + MARGIN, height: height[i] + MARGIN,
    ...(pinned.has(node.id()) && { fixed: 1, fixedWeight: 1e6 })
  }));
  // Fewer steps in a big diagram, where each takes longer
  const steps = count => Math.max(5, Math.round(count * Math.min(1, 150 / nodes.length)));
  const solve = (free = 20, ruled = 30, apart = 100) => new cola.Layout()
    .nodes(nodes)
    .links(links.map(({ source, target, labelWidth }) => ({
      source, target,
      length: Math.max(GAP, labelWidth) + (Math.min(width[source], height[source]) + Math.min(width[target], height[target])) / 2
    })))
    .linkDistance(link => link.length)
    .constraints(constraints.list
      .filter(({ a }) => a !== constraints.origin)
      .map(({ axis, a, b, gap, exact }) => ({ axis, left: a, right: b, gap, equality: exact })))
    .avoidOverlaps(true)
    .handleDisconnected(false)
    .start(free && steps(free), ruled && steps(ruled), steps(apart), 0, false, false);
  solve();

  // Space out the nodes that share a side, in the order they are in now, centered on the one they
  // are beside where that is possible
  rows.forEach(([axis, node, others, gap]) => {
    const size = axis === 'x' ? width : height;
    const order = [...others].sort((a, b) => nodes[a][axis] - nodes[b][axis]);
    let end = -(order.reduce((sum, i) => sum + size[i], 0) + gap * (order.length - 1)) / 2;
    const centered = order.map(i => {
      const offset = end + size[i] / 2;
      end += size[i] + gap;
      return { axis, a: node, b: i, gap: offset, exact: true };
    });
    if (!constraints.add(centered)) {
      order.slice(1).forEach((b, i) => constraints.add([{ axis, a: order[i], b, gap: (size[order[i]] + size[b]) / 2 + gap }]));
    }
  });
  if (rows.length) solve();

  // Center a node on the ones it is beside, if no rule or other node is in the way
  shared.forEach(([axis, node, others]) => {
    const across = axis === 'x' ? 'y' : 'x';
    if (pinned.has(elements[node].id())
      || constraints.list.some(c => c.axis === across && (c.a === node || c.b === node))) return;
    const middle = {
      ...nodes[node], [across]: (Math.min(...others.map(i => nodes[i][across])) + Math.max(...others.map(i => nodes[i][across]))) / 2
    };
    if (clearPlace(nodes, node, middle, width, height)) nodes[node][across] = middle[across];
  });

  // Nodes that rules hold in place can still be on top of each other. Keep them apart by rules too,
  // on the axis where they overlap least, or else the other.
  for (let round = 0; round < 5; round++) {
    const separated = overlappingPairs(nodes, width, height).filter(([a, b]) => ['x', 'y']
      .map(axis => {
        const size = axis === 'x' ? width : height;
        const [first, second] = nodes[a][axis] <= nodes[b][axis] ? [a, b] : [b, a];
        const gap = (size[a] + size[b]) / 2 + MARGIN / 2;
        return { axis, a: first, b: second, gap, move: gap - (nodes[second][axis] - nodes[first][axis]) };
      })
      .sort((one, other) => one.move - other.move)
      .some(({ move, ...apart }) => constraints.add([apart])));
    if (!separated.length) break;
    if (nodes.length <= 150) solve();
    else solve(0, 0);
  }

  moveApart(nodes, elements.map((node, i) => pinned.has(node.id()) ? []
    : ['x', 'y'].filter(axis => !constraints.list.some(c => c.axis === axis && (c.a === i || c.b === i)))), width, height);

  const positions = new Map(elements.map((node, i) =>
    [node.id(), pinned.has(node.id()) ? { ...node.position() } : { x: nodes[i].x, y: nodes[i].y }]));
  return { positions, unmet, idle };
}

/** Every two nodes that are on top of each other. */
function overlappingPairs(nodes, width, height) {
  return nodes.flatMap((node, i) => nodes.slice(i + 1)
    .map((_, k) => i + 1 + k)
    .filter(j => Math.abs(nodes[j].x - node.x) < (width[i] + width[j]) / 2 - 1
      && Math.abs(nodes[j].y - node.y) < (height[i] + height[j]) / 2 - 1)
    .map(j => [i, j]));
}

/** Whether node i would be clear of all the others at the given place. */
function clearPlace(nodes, i, { x, y }, width, height) {
  return nodes.every((other, j) => j === i
    || Math.abs(other.x - x) >= (width[j] + width[i]) / 2
    || Math.abs(other.y - y) >= (height[j] + height[i]) / 2);
}

/**
 * WebCola can leave a node on top of another. Move it to the nearest clear place, along the axes
 * on which no rule holds it.
 * @param {Object[]} nodes - with x and y
 * @param {string[][]} free - the axes each node can be moved along
 * @param {number[]} width - of each node
 * @param {number[]} height - of each node
 */
function moveApart(nodes, free, width, height) {
  const clear = (i, place) => clearPlace(nodes, i, place, width, height);
  nodes.map((_, i) => i).sort((a, b) => free[b].length - free[a].length).forEach(i => {
    const { x, y } = nodes[i];
    if (!free[i].length || clear(i, nodes[i])) return;
    for (let distance = 10; distance <= 2000; distance += 10) {
      const place = Array.from({ length: 16 }, (_, k) => k * Math.PI / 8)
        .map(angle => ({
          x: free[i].includes('x') ? x + distance * Math.cos(angle) : x,
          y: free[i].includes('y') ? y + distance * Math.sin(angle) : y
        }))
        .find(candidate => clear(i, candidate));
      if (place) {
        Object.assign(nodes[i], place);
        return;
      }
    }
  });
}

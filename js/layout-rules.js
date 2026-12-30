/**
 * Layout rules for the Explorer (ms:layout, see ontology/ms.ttl).
 *
 * The rules become constraints on the x and y of pairs of nodes. They are taken in order of
 * priority, and a constraint that contradicts the ones before it, or would put one node on top
 * of another, is left out, so a rule is followed as far as the others allow. WebCola then finds positions that keep linked nodes
 * together and nodes from overlapping, within those constraints.
 */

import cola from 'webcola/dist/src/layout.js';

const GAP = 60;        // room between nodes that a rule places beside each other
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
 * Positions for all nodes that follow the rules.
 * @param {Object} cy - the graph
 * @param {Object[]} rules - from /layout_rules
 * @returns {{positions: Map, unmet: string[], idle: string[]}} the position of each node id, the
 *   rules that could not be followed everywhere, and the rules that are about nothing in the graph
 */
export function positionsByRules(cy, rules) {
  const elements = cy.nodes().toArray();
  const index = new Map(elements.map((node, i) => [node.id(), i]));
  const width = elements.map(node => node.data('w'));
  const height = elements.map(node => node.data('h'));
  const pinned = new Set(rules.filter(rule => rule.kind === 'pin').flatMap(rule => rule.nodes));
  const links = cy.edges().filter(edge => edge.source().id() !== edge.target().id()).map(edge => ({
    source: index.get(edge.source().id()), target: index.get(edge.target().id()),
    predicate: edge.data('predicate'), labelWidth: (edge.data('label') || '').length * CHAR_WIDTH + 40
  }));
  const labelBetween = new Map();
  links.forEach(({ source, target, labelWidth }) => [[source, target], [target, source]].forEach(pair => {
    labelBetween.set(pair.join(), Math.max(labelWidth, labelBetween.get(pair.join()) || 0));
  }));

  // Distance between the centers of two nodes that are side by side on an axis
  const distance = (axis, a, b) => axis === 'x'
    ? (width[a] + width[b]) / 2 + Math.max(GAP, labelBetween.get(`${a},${b}`) || 0)
    : (height[a] + height[b]) / 2 + GAP;
  // b goes in the given direction from a
  const beside = (direction, a, b, exact = false) => {
    const [axis, forwards] = DIRECTIONS[direction];
    const [first, second] = forwards ? [a, b] : [b, a];
    return { axis, a: first, b: second, gap: distance(axis, first, second), exact };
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

  // Pairs of nodes, the second in some direction from the first
  function placePairs({ direction, adjacent }, pairs) {
    const [axis] = DIRECTIONS[direction];
    const partners = new Map();
    pairs.flat().forEach(node => partners.set(node, (partners.get(node) || 0) + 1));
    if (adjacent) {
      partners.forEach((count, node) => {
        if (count > 1) shared.push([axis, node, pairs.filter(pair => pair.includes(node)).map(([a, b]) => a === node ? b : a)]);
      });
    }
    const failed = pairs.filter(([a, b]) => {
      if (!adjacent) return !constraints.add([beside(direction, a, b)]);
      // Directly beside: close by, and level too if neither has another partner to share with
      const single = partners.get(a) === 1 && partners.get(b) === 1;
      const level = inLine(axis === 'x' ? 'y' : 'x', a, b);
      if (constraints.add([beside(direction, a, b, true), ...(single ? [level] : [])])) return false;
      // Otherwise as much of that as possible, and the rule counts as not followed
      constraints.add([beside(direction, a, b, true)])
        || constraints.add([beside(direction, a, b), ...(single ? [level] : [])])
        || constraints.add([beside(direction, a, b)]);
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
    order({ direction, groups }) {
      const steps = groups.slice(1).flatMap((group, i) => groups[i].flatMap(before =>
        group.map(after => [index.get(before), index.get(after)])));
      return [steps.filter(([a, b]) => !constraints.add([beside(direction, a, b)])).length, steps.length];
    },
    align({ direction, nodes }) {
      const [first, ...rest] = nodes.map(id => index.get(id));
      const axis = direction === 'row' ? 'y' : 'x';
      return [rest.filter(node => !constraints.add([inLine(axis, first, node)])).length, rest.length];
    },
    side({ direction, nodes }) {
      const members = new Set(nodes.map(id => index.get(id)));
      const others = elements.map((_, i) => i).filter(i => !members.has(i));
      const pairs = [...members].flatMap(member => others.map(other => [other, member]));
      return [pairs.filter(([a, b]) => !constraints.add([beside(direction, a, b)])).length, pairs.length];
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
    ...node.position(), width: width[i] + MARGIN, height: height[i] + MARGIN,
    ...(pinned.has(node.id()) && { fixed: 1, fixedWeight: 1e6 })
  }));
  new cola.Layout()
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
    .start(20, 30, 100, 0, false, false);

  // Center a node on the ones it is beside, if no rule or other node is in the way
  shared.forEach(([axis, node, others]) => {
    const across = axis === 'x' ? 'y' : 'x';
    if (pinned.has(elements[node].id())
      || constraints.list.some(c => c.axis === across && (c.a === node || c.b === node))) return;
    const middle = {
      ...nodes[node], [across]: (Math.min(...others.map(i => nodes[i][across])) + Math.max(...others.map(i => nodes[i][across]))) / 2
    };
    const overlaps = nodes.some((other, i) => i !== node
      && Math.abs(other.x - middle.x) < (other.width + middle.width) / 2 - MARGIN
      && Math.abs(other.y - middle.y) < (other.height + middle.height) / 2 - MARGIN);
    if (!overlaps) nodes[node][across] = middle[across];
  });

  const positions = new Map(elements.map((node, i) =>
    [node.id(), pinned.has(node.id()) ? { ...node.position() } : { x: nodes[i].x, y: nodes[i].y }]));
  return { positions, unmet, idle };
}

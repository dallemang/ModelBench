/**
 * Moves nodes smoothly to new places, for the Explorer and the Class Diagram.
 *
 * Cytoscape has animations of its own, but they only finish while it is drawing. Here the nodes
 * always arrive, also in a hidden tab or when drawing fails.
 */

const DURATION = 350;  // ms

/**
 * Change several elements before Cytoscape draws again. Unlike cy.batch(), this doesn't leave
 * the graph frozen if the change fails halfway.
 */
export function inBatch(cy, change) {
  cy.startBatch();
  try {
    change();
  } finally {
    cy.endBatch();
  }
}

/**
 * Shift new positions as a whole, so that some nodes stay where they are, on average.
 * @param {Map} positions - by node id; changed in place
 * @param {Object} nodes - the ones to keep in place
 */
export function shiftToKeep(positions, nodes) {
  const shift = { x: 0, y: 0 };
  nodes.forEach(node => ['x', 'y'].forEach(axis => {
    shift[axis] += (node.position()[axis] - positions.get(node.id())[axis]) / nodes.length;
  }));
  positions.forEach(place => {
    place.x += shift.x;
    place.y += shift.y;
  });
}

/**
 * @param {Object} cy - the graph
 * @param {Map} positions - where each node goes, by id
 * @returns {Promise} settled when the nodes have arrived
 */
export function glide(cy, positions) {
  const moves = cy.nodes().filter(node => positions.has(node.id())).toArray()
    .map(node => ({ node, from: { ...node.position() }, to: positions.get(node.id()) }));
  const move = progress => inBatch(cy, () => moves.forEach(({ node, from, to }) => {
    // A node may have been removed, or be under the pointer, meanwhile
    if (!node.inside() || node.grabbed()) return;
    node.position({ x: from.x + (to.x - from.x) * progress, y: from.y + (to.y - from.y) * progress });
  }));
  return new Promise((resolve, reject) => {
    const start = performance.now();
    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      if (cy.destroyed()) return resolve();
      try {
        move(1);
        resolve();
      } catch (error) {
        reject(error);
      }
    };
    const timer = setTimeout(finish, DURATION + 250);  // no frames are drawn in a hidden tab
    const step = () => {
      const time = (performance.now() - start) / DURATION;
      if (done || time >= 1 || cy.destroyed()) return finish();
      try {
        move(1 - (1 - time) ** 3);
      } catch {
        return finish();
      }
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  });
}

/**
 * Do something each time the graph is drawn. An error there would stop Cytoscape from ever
 * drawing again, so it is only logged.
 */
export function onRender(cy, draw) {
  cy.on('render', () => {
    try {
      draw();
    } catch (error) {
      console.error('Could not draw over the graph:', error);
    }
  });
}

/**
 * The X that hides a node of the Explorer. It appears at the node's upper right while the
 * pointer is over the node, and stays a moment longer so that it can be reached.
 */

import { onRender } from './glide.js';

const SIZE = 18;     // as in index.html
const LINGER = 400;  // ms

// Where the outline of a shape turns at the upper right, as fractions of half its width and
// height. Shapes not listed fill the corner of their box.
const CORNERS = {
  ellipse: [0.71, 0.71], diamond: [0.5, 0.5], 'round-diamond': [0.5, 0.5], tag: [0.25, 1], 'round-tag': [0.25, 1],
  rhomboid: [0.33, 1], hexagon: [0.5, 1], 'round-hexagon': [0.5, 1], 'concave-hexagon': [0.9, 0.95],
  octagon: [0.41, 1], 'round-octagon': [0.41, 1], heptagon: [0.6, 0.7], 'round-heptagon': [0.6, 0.7],
  pentagon: [0.5, 0.6], 'round-pentagon': [0.5, 0.6], triangle: [0.5, 0], 'round-triangle': [0.5, 0],
  star: [0.25, 0.3], vee: [0.5, 0]
};

/**
 * @param {Object} cy - the graph
 * @param {function} hide - called with the node whose X is clicked
 */
export function showHideButton(cy, hide) {
  const button = document.createElement('button');
  button.id = 'explorer-hide';
  button.title = 'Hide';
  button.setAttribute('aria-label', 'Hide');
  button.textContent = '×';
  button.hidden = true;
  cy.container().append(button);

  let node = null;
  let timer = null;

  const place = () => {
    if (node && !node.inside()) node = null;
    button.hidden = !node;
    if (!node) return;
    const [across, up] = CORNERS[node.style('shape')] || [1, 1];
    const zoom = cy.zoom();
    const { x, y } = node.renderedPosition();
    // A pin stands on the corner of the box, so stay under it there
    const down = node.hasClass('pinned') && across === 1 && up === 1 ? SIZE * 0.7 : 0;
    const left = x + zoom * across * node.data('w') / 2;
    const top = y - zoom * up * node.data('h') / 2 + down;
    button.style.transform = `translate(${left - SIZE / 2}px, ${top - SIZE / 2}px)`;
  };
  const show = next => {
    clearTimeout(timer);
    node = next;
    place();
  };
  const leave = () => {
    clearTimeout(timer);
    timer = setTimeout(() => show(null), LINGER);
  };

  cy.on('mouseover', 'node', event => { if (!button.matches(':hover')) show(event.target); });
  cy.on('mouseout', 'node', leave);
  cy.on('grab', 'node', () => show(null));
  cy.on('free', 'node', event => show(event.target));
  onRender(cy, place);
  button.addEventListener('mouseenter', () => clearTimeout(timer));
  button.addEventListener('mouseleave', leave);
  // Cytoscape would take these for clicks on the graph
  ['mousedown', 'touchstart', 'dblclick'].forEach(type => button.addEventListener(type, event => event.stopPropagation()));
  button.addEventListener('click', () => {
    const hidden = node;
    show(null);
    if (hidden) hide(hidden);
  });
}

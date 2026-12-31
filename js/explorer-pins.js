/**
 * Pin icons on the pinned nodes (class "pinned") of the Explorer or the Class Diagram, drawn
 * over the graph.
 */

import { onRender } from './glide.js';

const PIN = `<svg viewBox="0 0 24 24" aria-hidden="true">
  <path d="M12 13v9" stroke="#444" stroke-width="2" stroke-linecap="round"/>
  <path d="M8 2h8v2l-1.5 1v4.5l3 2.5v2h-11v-2l3-2.5V5L8 4z" fill="#d6303a" stroke="#7d1118" stroke-width="1"/>
</svg>`;

export function showPins(cy) {
  const layer = document.createElement('div');
  layer.className = 'pin-layer';
  cy.container().append(layer);
  cy.on('destroy', () => layer.remove());

  onRender(cy, () => {
    const pinned = cy.nodes('.pinned');
    while (layer.children.length > pinned.length) layer.lastElementChild.remove();
    while (layer.children.length < pinned.length) layer.insertAdjacentHTML('beforeend', PIN);
    const zoom = cy.zoom();
    pinned.forEach((node, i) => {
      // The needle's point is on the node's top right corner
      const { x, y } = node.renderedPosition();
      const left = x + zoom * (node.data('w') / 2 - 11);
      const top = y - zoom * (node.data('h') / 2 + 14);
      layer.children[i].style.transform = `translate(${left}px, ${top}px) scale(${zoom})`;
    });
  });
}

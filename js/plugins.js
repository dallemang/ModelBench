/**
 * Plug-ins: views made for one kind of model. The loaded files ask for them by name with
 * ms:plugin, and each one asked for gets a button next to the menus. The code is always part of
 * OntoBench; a loaded file can only name it.
 *
 * To install a plug-in, add its module here and its backend in python-backend/plugins/.
 * A module exports
 *   mount(pane)     - build the page in an empty element, once
 *   show()          - called each time the page is opened
 *   dataChanged()   - the loaded data changed, so anything shown may be out of date
 */

import { apiGet } from './api.js';
import { switchTab } from './ui-controls.js';
import * as stockStory from './plugins/stock-story.js';

const MODULES = { 'stock-story': stockStory };

const mounted = new Set();

const paneOf = id => document.getElementById(`tab-plugin-${id}`);

function openPlugin(id) {
  if (!mounted.has(id)) {
    MODULES[id].mount(paneOf(id));
    mounted.add(id);
  }
  switchTab(`plugin-${id}`);
  MODULES[id].show();
}

function addPlugin({ id, name, description }) {
  const pane = document.createElement('div');
  pane.id = `tab-plugin-${id}`;
  pane.className = 'tab-pane plugin-pane';
  document.querySelector('.tab-content').append(pane);

  const button = document.createElement('button');
  button.className = 'plugin-button';
  button.dataset.tab = `plugin-${id}`;
  button.textContent = name;
  button.title = description;
  button.addEventListener('click', () => openPlugin(id));
  document.getElementById('plugin-ribbon').append(button);
}

function removePlugin(button) {
  const id = button.dataset.tab.replace('plugin-', '');
  if (button.classList.contains('active')) switchTab('hierarchy');
  button.remove();
  paneOf(id).remove();
  mounted.delete(id);
}

/**
 * Show buttons for the plug-ins that the loaded files ask for, and no others.
 * @param {boolean} dataChanged - false if only view files changed
 */
export async function refreshPlugins(dataChanged = true) {
  const { plugins, missing } = await apiGet('/plugins');
  const wanted = plugins.filter(plugin => MODULES[plugin.id]);
  const unknown = [...missing, ...plugins.filter(plugin => !MODULES[plugin.id]).map(plugin => plugin.id)];

  const ribbon = document.getElementById('plugin-ribbon');
  for (const button of ribbon.querySelectorAll('.plugin-button')) {
    if (!wanted.some(({ id }) => button.dataset.tab === `plugin-${id}`)) removePlugin(button);
  }
  for (const plugin of wanted) {
    if (!paneOf(plugin.id)) addPlugin(plugin);
    else if (dataChanged && mounted.has(plugin.id)) MODULES[plugin.id].dataChanged();
  }
  const note = document.getElementById('plugin-missing');
  note.textContent = unknown.length ? `Not installed: ${unknown.join(', ')}` : '';
  note.title = 'The loaded files ask for a plug-in that this OntoBench does not have';
}

/** Remove every plug-in, when the data is cleared. */
export function clearPlugins() {
  document.querySelectorAll('#plugin-ribbon .plugin-button').forEach(removePlugin);
  document.getElementById('plugin-missing').textContent = '';
}

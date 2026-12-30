/**
 * Details panel on the right of the Explorer: what the clicked link's property means, or
 * the clicked resource's types and datatype properties. Always there, so that selecting
 * something never changes the size of the graph area.
 */

import { apiGet } from './api.js';
import { uriToQname, copyButton, escapeHtml, jsArg } from './tree-builder.js';

const HINT = 'Click a resource to see its types and values, or a link to see what its property means.';

let request = 0;  // the latest thing shown, so a slow answer can't replace a newer one

function render(html) {
  document.getElementById('explorer-details').innerHTML = html;
}

export function clearExplorerDetails() {
  request++;
  render(`<p class="explorer-details-empty">${HINT}</p>`);
}

// A link to a class or resource page in the Class Hierarchy tab
function termLink(uri, label) {
  return `<a href="#" onclick="showExplorerNodeDetails(${jsArg(uri)}); return false;"
    title="${escapeHtml(uriToQname(uri))}">${escapeHtml(label)}</a>`;
}

function heading(uri, label, kind) {
  const qname = uriToQname(uri);
  return `
    <div class="explorer-details-kind">${kind}</div>
    <h3 title="${escapeHtml(uri)}">${escapeHtml(label)}</h3>
    <div class="explorer-details-qname">${escapeHtml(qname)}${copyButton(qname)}</div>`;
}

const section = (title, rows) => `<h4>${title}</h4>${rows.map(row => `<div class="explorer-details-row">${row}</div>`).join('')}`;
const note = text => ` <span class="explorer-details-note">${text}</span>`;

function literalHtml(term) {
  const tag = term.lang ? '@' + term.lang
    : term.datatype && !term.datatype.endsWith('#string') ? uriToQname(term.datatype) : '';
  return `<span class="explorer-details-value">${escapeHtml(term.value)}</span>${tag ? note(escapeHtml(tag)) : ''}`;
}

/** A class expression from the backend (see ClassExpressionReader in hierarchy.py). */
function expressionHtml(expression, nested = false) {
  switch (expression.type) {
    case 'class':
      return termLink(expression.uri, expression.label);
    case 'complement':
      return '¬ ' + expressionHtml(expression.members[0], true);
    case 'union':
    case 'intersection': {
      const html = expression.members.map(m => expressionHtml(m, true)).join(expression.type === 'union' ? ' ∪ ' : ' ∩ ');
      return nested && expression.members.length > 1 ? `(${html})` : html;
    }
    case 'restriction': {
      const html = `${escapeHtml(expression.quantifier)} ${termLink(expression.property, expression.property_label)} ${expressionHtml(expression.filler, true)}`;
      return nested ? `(${html})` : html;
    }
    default:
      return '<em>unnamed class</em>';
  }
}

/** Domain or range: what is declared, what restrictions imply, and what the data uses. */
function sideHtml(title, side, usage) {
  const rows = [
    ...side.declared.map(d => expressionHtml(d.expression)
      + note(d.from ? `declared on ${termLink(d.from.uri, d.from.label)}` : 'declared')),
    ...side.implied.map(i => (i.quantifier ? escapeHtml(i.quantifier) + ' ' : '') + expressionHtml(i.expression)
      + note(i.on ? `restriction on ${termLink(i.on.uri, i.on.label)}` : 'from a restriction')),
    ...side.used.map(u => (u.uri ? termLink(u.uri, u.label) : '<em>no type</em>')
      + note(`in the data, ${u.count.toLocaleString()} of ${usage.toLocaleString()}`))
  ];
  return section(title, rows.length ? rows : ['<em>nothing declared, implied or used</em>']);
}

async function show(uri, endpoint, loading, toHtml) {
  const current = ++request;
  render(loading + '<p class="explorer-details-empty">Loading...</p>');
  let html;
  try {
    html = toHtml(await apiGet(`${endpoint}?uri=${encodeURIComponent(uri)}`));
  } catch (error) {
    html = `${loading}<p class="explorer-details-error">Could not load the details: ${escapeHtml(String(error.message || error))}</p>`;
  }
  if (current === request) {
    render(html);
    document.getElementById('explorer-details').scrollTop = 0;
  }
}

/** Show the property of a link, given the link's data in the graph and its two end labels. */
export function showPropertyDetails(uri, label, subjectLabel, objectLabel) {
  const top = heading(uri, label, 'Property');
  return show(uri, '/property', top, data => `
    ${top}
    <div class="explorer-details-row explorer-details-statement">${escapeHtml(subjectLabel)} <strong>${escapeHtml(label)}</strong> ${escapeHtml(objectLabel)}</div>
    ${data.comments.map(c => section(escapeHtml(c.predicate_label), c.values.map(literalHtml))).join('')}
    ${sideHtml('Domain', data.domain, data.usage)}
    ${sideHtml('Range', data.range, data.usage)}
    ${data.usage_capped ? `<p class="explorer-details-note">Counts cover the first ${data.usage.toLocaleString()} uses.</p>` : ''}`);
}

/** Show what a placeholder node stands for, given its data in the graph and its resource's label. */
export function showPlaceholderDetails({ label, direction, predicate, predicate_label, type, typeLabel, items }, ownerLabel) {
  request++;
  const property = `<strong>${termLink(predicate, predicate_label)}</strong>`;
  const LIMIT = 100;
  render(`
    <div class="explorer-details-kind">Placeholder</div>
    <h3>${escapeHtml(label)}</h3>
    <div class="explorer-details-row explorer-details-statement">${direction === 'out'
      ? `${escapeHtml(ownerLabel)} ${property} these`
      : `These ${property} ${escapeHtml(ownerLabel)}`}</div>
    <p class="explorer-details-note">Double-click it to show them all, or two-finger click (right-click) it to pick one.</p>
    ${section('Type', [type ? termLink(type, typeLabel) : '<em>no type in the loaded data</em>'])}
    ${section('Items', items.slice(0, LIMIT).map(item => termLink(item.uri, item.label)))}
    ${items.length > LIMIT ? `<p class="explorer-details-note">and ${(items.length - LIMIT).toLocaleString()} more</p>` : ''}`);
  document.getElementById('explorer-details').scrollTop = 0;
}

/** Show a resource's types and datatype properties. */
export function showResourceSummary(uri, label) {
  const top = heading(uri, label, 'Resource');
  return show(uri, '/resource', top, data => {
    const values = data.properties
      .map(prop => ({ ...prop, literals: prop.values.filter(v => v.kind === 'literal') }))
      // The heading already shows the label
      .filter(prop => prop.literals.some(v => !(v.value === label && /#(label|prefLabel)$/.test(prop.predicate))));
    return `
      ${top}
      <button onclick="showExplorerNodeDetails(${jsArg(uri)})">Full details</button>
      ${section('Type', data.types.length
        ? data.types.map(t => t.kind === 'uri' ? termLink(t.value, t.label) : '<em>unnamed class</em>')
        : ['<em>no type in the loaded data</em>'])}
      ${values.map(prop => section(escapeHtml(prop.predicate_label), prop.literals.map(literalHtml))).join('')
        || '<p class="explorer-details-empty">No datatype properties.</p>'}`;
  });
}

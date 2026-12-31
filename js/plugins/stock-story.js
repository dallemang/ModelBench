/**
 * The stock story: type a ticker or a company, choose which stock is meant if there are several,
 * and see on one page where it came from and what came out of it. Clicking another stock in the
 * picture tells the story from there. The backend draws the picture
 * (python-backend/plugins/stock_story).
 */

import { apiGet } from '../api.js';

const API = '/plugins/stock-story';

const STYLE = `
.story-toolbar, .story-left-out, .story-choices { font-family: Helvetica, Arial, sans-serif; }
.story-toolbar { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; padding: 10px; background: #f8f9fa; border-bottom: 1px solid #ddd; }
.story-toolbar form { display: flex; gap: 6px; }
.story-toolbar input[type=text] { width: 300px; padding: 7px 10px; border: 1px solid #ccc; border-radius: 4px; font-size: 14px; }
.story-toolbar button { padding: 6px 12px; background: #007bff; color: #fff; border: 0; border-radius: 4px; cursor: pointer; font-size: 14px; }
.story-toolbar button:hover:enabled { background: #0056b3; }
.story-toolbar button:disabled { background: #c3c8cd; cursor: default; }
.story-toolbar label { font-size: 13px; color: #444; }
.story-left-out { padding: 8px 12px; border-bottom: 1px solid #eee; font-size: 13px; color: #555; }
.story-left-out button { padding: 0; border: 0; background: none; color: #007bff; font: inherit; cursor: pointer; }
.story-left-out button:hover { text-decoration: underline; }
.story-body { flex: 1; min-height: 0; overflow: auto; }
.story-body svg { display: block; }
.story-body.fit svg { width: 100%; height: auto; }
.story-body g.stock { cursor: pointer; outline: none; }
.story-body g.stock:hover > :is(path, rect), .story-body g.stock:focus-visible > :is(path, rect) { filter: brightness(0.95); }
.story-choices { max-width: 760px; padding: 20px 24px; }
.story-choices p { margin: 0 0 12px; }
.story-choice { display: block; width: 100%; margin: 0 0 8px; padding: 12px 16px; border: 1px solid #ccc; border-radius: 6px; background: #fff; text-align: left; font: inherit; cursor: pointer; }
.story-choice:hover, .story-choice:focus { border-color: #007bff; background: #f0f7ff; outline: none; }
.story-choice strong { font-size: 16px; }
.story-choice span { display: block; margin-top: 4px; color: #555; font-size: 14px; }
.story-chip { display: inline !important; padding: 1px 6px; border-radius: 3px; background: #191919; color: #fff !important; font-weight: 700; font-size: 12px !important; }
.story-error { color: #c62828; }
`;

let ui = {};
let current = null;   // the IRI of the stock whose story is shown
let earlier = [];     // the stocks shown before it, for Back
let request = 0;      // only the latest request may change the page

function element(tag, properties = {}, ...children) {
  const node = Object.assign(document.createElement(tag), properties);
  node.append(...children);
  return node;
}

export function mount(pane) {
  current = null;
  earlier = [];
  ui = {
    input: element('input', { type: 'text', placeholder: 'Ticker or company name, with an optional date', ariaLabel: 'Ticker or company name' }),
    back: element('button', { type: 'button', textContent: 'Back', disabled: true, onclick: goBack }),
    family: element('input', { type: 'checkbox', onchange: () => current && tell(current) }),
    fit: element('input', { type: 'checkbox', checked: true, onchange: () => ui.body.classList.toggle('fit', ui.fit.checked) }),
    save: element('button', { type: 'button', textContent: 'Save picture', disabled: true, onclick: save }),
    leftOut: element('div', { className: 'story-left-out', hidden: true }),
    body: element('div', { className: 'story-body fit' }),
  };
  ui.input.title = 'For example a ticker, a ticker and a date (2016-06-01), part of a company\'s name, or its CIK';
  const form = element('form', { onsubmit: event => { event.preventDefault(); search(ui.input.value); } },
    ui.input, element('button', { type: 'submit', textContent: 'Tell the story' }));
  pane.append(element('style', { textContent: STYLE }),
    element('div', { className: 'story-toolbar' }, form, ui.back,
      element('label', { title: 'Also draw the stocks that came out of the same origins, but aren\'t part of this one\'s story' }, ui.family, ' Side branches'),
      element('label', {}, ui.fit, ' Fit to width'), ui.save),
    ui.leftOut, ui.body);

  ui.body.addEventListener('click', event => followStock(event.target));
  ui.body.addEventListener('keydown', event => {
    if (event.key === 'Enter' || event.key === ' ') followStock(event.target, event);
  });
  search('');
}

export function show() {
  ui.input.focus();
}

export function dataChanged() {
  earlier = [];
  if (current) tell(current, () => search(''));
  else search(ui.input.value);
}

function followStock(target, event) {
  const stock = target.closest?.('g.stock')?.dataset.stock;
  if (!stock) return;
  event?.preventDefault();
  if (stock !== current) jumpTo(stock);
}

/** Look for what the user typed: one match is drawn, several are offered. */
async function search(text) {
  const mine = ++request;
  try {
    const { matches, message } = await apiGet(`${API}/find?q=${encodeURIComponent(text)}`);
    if (mine !== request) return;
    if (text.trim() && matches.length === 1 && !message) goTo(matches[0].stock);
    else offer(matches, message || (matches.length ? 'Type a ticker or a company name, or choose a stock:' : 'There are no listed stocks in this data.'));
  } catch (error) {
    if (mine === request) fail(error);
  }
}

function offer(matches, message) {
  if (current) earlier.push(current);
  current = null;
  const choices = matches.map(({ stock, name, former_names, tickers, story }) => {
    const choice = element('button', { type: 'button', className: 'story-choice', onclick: () => goTo(stock) }, element('strong', { textContent: name }));
    if (former_names.length) choice.append(` (formerly ${former_names.join(', ')})`);
    if (tickers.length) {
      choice.append(element('span', {}, ...tickers.flatMap(({ symbol, period }, i) =>
        [i ? ', ' : '', element('span', { className: 'story-chip', textContent: symbol }), ` ${period}`])));
    }
    if (story) choice.append(element('span', { textContent: story }));
    return choice;
  });
  display(element('div', { className: 'story-choices' }, element('p', { textContent: message }), ...choices));
}

function goTo(stock) {
  if (current) earlier.push(current);
  tell(stock);
}

/** Go to a stock that was clicked, so what was typed no longer says which one is shown. */
function jumpTo(stock) {
  ui.input.value = '';
  goTo(stock);
}

function goBack() {
  ui.input.value = '';
  tell(earlier.pop());
}

/** Draw the story of a stock. */
async function tell(stock, onError = fail) {
  const mine = ++request;
  try {
    const story = await apiGet(`${API}/story?stock=${encodeURIComponent(stock)}&family=${ui.family.checked}`);
    if (mine !== request) return;
    current = stock;
    // The backend escapes every text that comes from the data
    const picture = new DOMParser().parseFromString(story.svg, 'image/svg+xml').documentElement;
    picture.querySelectorAll('g.stock').forEach(g => {
      g.setAttribute('tabindex', '0');
      g.setAttribute('role', 'button');
    });
    display(picture);
    ui.save.dataset.name = story.name;
    showLeftOut(story.left_out);
  } catch (error) {
    if (mine === request) onError(error);
  }
}

function showLeftOut(stocks) {
  ui.leftOut.hidden = !stocks.length;
  ui.leftOut.replaceChildren('Not in this story: ', ...stocks.flatMap(({ stock, name }, i) =>
    [i ? ', ' : '', element('button', { type: 'button', textContent: name, title: `Tell the story of ${name}`, onclick: () => jumpTo(stock) })]));
}

function display(content) {
  ui.leftOut.hidden = true;
  ui.back.disabled = !earlier.length;
  ui.save.disabled = !current;
  ui.body.replaceChildren(content);
  ui.body.scrollTo(0, 0);
}

function fail(error) {
  if (current) earlier.push(current);
  current = null;
  display(element('div', { className: 'story-choices story-error', textContent: error.message }));
}

function save() {
  const text = new XMLSerializer().serializeToString(ui.body.querySelector('svg'));
  const link = element('a', { href: URL.createObjectURL(new Blob([text], { type: 'image/svg+xml' })), download: `${ui.save.dataset.name} story.svg` });
  link.click();
  URL.revokeObjectURL(link.href);
}

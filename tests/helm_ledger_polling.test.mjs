import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import test from 'node:test';

const html = await readFile(new URL('../tools/helm.html', import.meta.url), 'utf8');
const scriptStart = html.indexOf('<script>');
const scriptEnd = html.indexOf('</script>', scriptStart);
assert.notEqual(scriptStart, -1);
assert.notEqual(scriptEnd, -1);
const script = html.slice(scriptStart + 8, scriptEnd);
const start = script.indexOf('  const cycleCloseDrafts = new Map();');
const end = script.indexOf('\n  function renderAccounts(accounts)', start);
assert.notEqual(start, -1, 'ledger draft state must exist');
assert.notEqual(end, -1, 'renderCycles must be present');
const source = script.slice(start, end);

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.listeners = new Map();
    this.className = '';
    this.style = {};
    this.value = '';
    this.textContent = '';
    this.disabled = false;
  }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  addEventListener(type, callback) { this.listeners.set(type, callback); }
  dispatchEvent(type) { return this.listeners.get(type)?.({ target: this }); }
}
const root = new Element('div');
const document = { createElement: tag => new Element(tag) };
const cycle = {
  cycle_id: 'active-cycle-42',
  status: 'ACTIVE',
  item_name: 'Test item',
  account_id: 'main',
  quantity: 2,
  started_at: '2026-11-21T10:00:00Z',
  predicted_cost_gp: '1234',
  predicted_profit_gp: '200',
};
const requests = [];
let loadCalls = 0;
let shouldFailClose = false;
const context = {
  document,
  $: selector => selector === '#cycleList' ? root : null,
  add: (parent, tag, cls, value) => {
    const element = new Element(tag);
    element.className = cls || '';
    if (value !== undefined) element.textContent = value;
    parent.append(element);
    return element;
  },
  kv: () => {},
  fmt2: value => String(value),
  fmt: value => String(value),
  api: async (path, options) => {
    requests.push({ path, options });
    if (shouldFailClose) throw new Error('simulated close failure');
    return {};
  },
  load: async () => { loadCalls += 1; },
  alert: () => {},
  encodeURIComponent,
  Date,
};
const run = vm.createContext(context);
vm.runInContext(source, run, { filename: 'tools/helm.html' });
const render = vm.runInContext('renderCycles', run);
const find = (node, tag) => {
  if (node.tagName === tag) return node;
  for (const child of node.children) {
    const found = find(child, tag);
    if (found) return found;
  }
  return null;
};
const inputs = () => {
  const found = [];
  const visit = node => {
    if (node.tagName === 'INPUT' || node.tagName === 'SELECT' || node.tagName === 'BUTTON') found.push(node);
    for (const child of node.children) visit(child);
  };
  visit(root);
  return found;
};

test('active cycle close form preserves edited values across background polling rerenders', async () => {
  render([cycle]);
  let controls = inputs();
  const cost = controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42');
  const received = controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42');
  const status = controls.find(node => node.tagName === 'SELECT');
  assert.ok(cost && received && status);
  cost.value = '9876,50';
  cost.dispatchEvent('input');
  received.value = '11223,75';
  received.dispatchEvent('input');
  status.value = 'PARTIAL';
  status.dispatchEvent('change');

  // Simulate the 15-second polling cycle replacing the Ledger DOM.
  render([cycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '9876,50');
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42').value, '11223,75');
  assert.equal(controls.find(node => node.tagName === 'SELECT').value, 'PARTIAL');

  // A failed POST must retain the draft for the next render.
  shouldFailClose = true;
  const closeButton = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl');
  await closeButton.dispatchEvent('click');
  render([cycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '9876,50');

  // Only a successful close clears the draft.
  shouldFailClose = false;
  await inputs().find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
  assert.equal(loadCalls, 1);
  assert.equal(requests.length, 2);
  render([cycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '1234');
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42').value, '');
  assert.equal(controls.find(node => node.tagName === 'SELECT').value, 'FULL');
});

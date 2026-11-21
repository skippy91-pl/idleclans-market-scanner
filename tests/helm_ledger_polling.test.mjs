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
  setAttribute(name, value) { this[name] = String(value); }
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
  cycleAccordionState: new Map(),
  latestCyclesData: [],
  selectedLedgerAccount: null,
  addTapCopy: () => null,
  showToast: () => {},
  window: { setTimeout: () => 1, clearTimeout: () => {}, setInterval: () => 1, clearInterval: () => {} },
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
  const accordions = [];
  const collectAccordions = node => {
    if (node.className === 'cycle-accordion') accordions.push(node);
    for (const child of node.children) collectAccordions(child);
  };
  collectAccordions(root);
  assert.equal(accordions.length, 2, 'BUY cycle has Partial fill and close accordions');
  assert.ok(accordions.every(node => node.children[1].hidden), 'ledger accordions start collapsed');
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

test('cycle age uses the latest phase timestamp and marks positions older than 24 hours', () => {
  const staleCycle = {
    ...cycle,
    phase: 'SELL',
    phase_changed_at: new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString(),
  };
  render([staleCycle]);
  const visit = node => {
    if (node.className.includes('cycle-age')) return node;
    for (const child of node.children) {
      const found = visit(child);
      if (found) return found;
    }
    return null;
  };
  const badge = visit(root);
  assert.ok(badge);
  assert.match(badge.className, /warning/);
  assert.match(badge.textContent, /1d/);
});

test('partial BUY and quick SELL forms preserve drafts during polling rerenders', () => {
  const filledCycle = {
    ...cycle,
    filled_quantity: 1,
    actual_cost_gp: '125',
    buy_unit_price_gp: '125',
    break_even_sell_unit_gp: '131.578947',
    predicted_sell_price_gp: '150',
    phase: 'BUY',
    phase_changed_at: '2026-11-21T10:00:00Z',
  };
  render([filledCycle]);
  let controls = inputs();
  const quantity = controls.find(node => node.id === 'partial-qty-active-cycle-42');
  const buyPrice = controls.find(node => node.id === 'partial-price-active-cycle-42');
  const sellQuantity = controls.find(node => node.id === 'sell-qty-active-cycle-42');
  const sellPrice = controls.find(node => node.id === 'sell-price-active-cycle-42');
  assert.ok(quantity && buyPrice && sellQuantity && sellPrice);

  quantity.value = '1';
  quantity.dispatchEvent('input');
  buyPrice.value = '126,50';
  buyPrice.dispatchEvent('input');
  sellQuantity.value = '1';
  sellQuantity.dispatchEvent('input');
  sellPrice.value = '155,75';
  sellPrice.dispatchEvent('input');

  // Re-render as the 15-second polling cycle would. The current drafts survive.
  render([filledCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'partial-qty-active-cycle-42').value, '1');
  assert.equal(controls.find(node => node.id === 'partial-price-active-cycle-42').value, '126,50');
  assert.equal(controls.find(node => node.id === 'sell-qty-active-cycle-42').value, '1');
  assert.equal(controls.find(node => node.id === 'sell-price-active-cycle-42').value, '155,75');
});

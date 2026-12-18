import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import test from 'node:test';

const html = (await readFile(new URL('../tools/helm.html', import.meta.url), 'utf8')).replace(/\r\n/g, '\n');
const scriptStart = html.indexOf('<script>');
const scriptEnd = html.indexOf('</script>', scriptStart);
assert.notEqual(scriptStart, -1);
assert.notEqual(scriptEnd, -1);
const script = html.slice(scriptStart + 8, scriptEnd);
const quoteStart = script.indexOf('      function scheduleQuote({notify = false} = {})');
const quoteEnd = script.indexOf('\n      quantity.addEventListener("input",()=>scheduleQuote({notify:true}));', quoteStart);
assert.notEqual(quoteStart, -1, 'Crafting quote refresh must define scheduleQuote');
assert.notEqual(quoteEnd, -1, 'Crafting quote refresh must wire explicit quantity input');
const quoteSource = script.slice(quoteStart, quoteEnd);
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
    this.open = false;
    this.dataset = {};
  }
  append(...nodes) { this.children.push(...nodes); }
  contains(target) { return this===target||this.children.some(child=>child.contains(target)); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
  addEventListener(type, callback) {
    const callbacks = this.listeners.get(type) || [];
    callbacks.push(callback);
    this.listeners.set(type, callbacks);
  }
  setAttribute(name, value) { this[name] = String(value); }
  dispatchEvent(type) {
    let result;
    for (const callback of this.listeners.get(type) || []) {
      result = callback({ target: this });
    }
    return result;
  }
}
const root = new Element('div');
const document = { activeElement: null, createElement: tag => new Element(tag) };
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
const confirmedCycle = overrides => ({
  ...cycle,
  cost_source: 'FLIPPER_BUY_FILLS',
  actual_cost_gp: '1234',
  ...overrides,
});
const requests = [];
const toasts = [];
let loadCalls = 0;
let shouldFailClose = false;
let failureStatus = 0;
let apiResponse = {};
const consoleErrors = [];
let confirmationResult = true;
const confirmationPrompts = [];
const context = {
  skippyModeEnabled: true,
  cycleAccordionState: new Map(),
  latestCyclesData: [],
  selectedFleetAccount: null,
  ACCOUNT_LABELS: {
    main: 'Konto 1 · główne',
    alt1: 'Konto 2 · alt1',
    alt2: 'Konto 3 · alt2',
  },
  accountDisplayName: accountId => ({
    main: 'Konto 1 · główne',
    alt1: 'Konto 2 · alt1',
    alt2: 'Konto 3 · alt2',
  })[accountId] || String(accountId),
  compactTimestamp: value => {
    const date = new Date(value);
    const pad = number => String(number).padStart(2, '0');
    return pad(date.getDate()) + '.' + pad(date.getMonth() + 1) + ' · ' +
      pad(date.getHours()) + ':' + pad(date.getMinutes());
  },
  bindGroupedNumericInput: () => {},
  normalizeNumericInput: value => String(value ?? '').trim().replace(/\s/g, '').replace(',', '.'),
  addTapCopy: () => null,
  addCopyAction: (parent, value, label) => {
    const button = new Element('button');
    button.className = 'tap-to-copy copy-action';
    button.textContent = '⧉ ' + label;
    button.setAttribute('data-copy-value', String(value));
    button.setAttribute('aria-label', 'Kopiuj ' + label);
    parent.append(button);
    return button;
  },
  showToast: (message, type) => { toasts.push({ message, type }); },
  console: { error: (...args) => consoleErrors.push(args) },
  crypto: { randomUUID: () => 'test-reconcile-key' },
  window: {
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    confirm: message => { confirmationPrompts.push(message); return confirmationResult; },
    localStorage: {
      values: new Map(),
      getItem(key) { return this.values.get(key) ?? null; },
      setItem(key, value) { this.values.set(key, String(value)); },
      removeItem(key) { this.values.delete(key); },
    },
  },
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
  fmt2: value => {
    if (value === null || value === undefined) return "n/d";
    const raw = String(value).trim();
    const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(raw);
    if (!match) return String(value);
    const fraction = match[3] || "";
    let scaled = BigInt(match[2]) * 100n + BigInt((fraction + "00").slice(0, 2));
    if ((fraction[2] || "0") >= "5") scaled += 1n;
    const integer = (scaled / 100n).toString().replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
    const decimals = (scaled % 100n).toString().padStart(2, "0");
    return match[1] + integer + "," + decimals;
  },
  fmt: value => String(value),
  api: async (path, options) => {
    requests.push({ path, options });
    if (shouldFailClose) throw new Error('simulated close failure');
    if (failureStatus) { const error=new Error('backend detail for status '+failureStatus);error.status=failureStatus;throw error; }
    return apiResponse;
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
    if (node.tagName === 'INPUT' || node.tagName === 'TEXTAREA' ||
      node.tagName === 'SELECT' || node.tagName === 'BUTTON') found.push(node);
    for (const child of node.children) visit(child);
  };
  visit(root);
  return found;
};
const byClass = (node, className) => {
  if (node.className.split(' ').includes(className)) return node;
  for (const child of node.children) {
    const found = byClass(child, className);
    if (found) return found;
  }
  return null;
};


const formattingStart = script.indexOf('const ACCOUNT_LABELS = Object.freeze({');
const formattingEnd = script.indexOf('  const fmt2 = value => {', formattingStart);
assert.notEqual(formattingStart, -1, 'shared HELM formatters must exist');
assert.notEqual(formattingEnd, -1, 'shared HELM formatter block must be complete');
const formattingContext = vm.createContext({});
vm.runInContext(script.slice(formattingStart, formattingEnd), formattingContext);

test('GP display abbreviates millions while grouping and normalization preserve the exact amount', () => {
  assert.equal(vm.runInContext('compactGpAmount("19230000.00")', formattingContext), '19,23M');
  assert.equal(vm.runInContext('compactGpAmount("999999.99")', formattingContext), null);
  assert.equal(vm.runInContext('groupNumericInput("19230000.50")', formattingContext), '19 230 000,50');
  assert.equal(vm.runInContext('normalizeNumericInput("19 230 000,50")', formattingContext), '19230000.50');
  assert.equal(
    vm.runInContext('compactTimestamp("2026-11-23T20:45:59")', formattingContext),
    '23.11 · 20:45',
  );
});

test('copy feedback shows a checkmark for 1.2 seconds and toasts the exact copied value', async () => {
  const copyStart = script.indexOf('  async function copyText(value,target,message) {');
  const copyEnd = script.indexOf('\n  function addCopyAction', copyStart);
  assert.notEqual(copyStart, -1, 'copyText must be present');
  assert.notEqual(copyEnd, -1, 'copyText boundary must be present');
  const timers = [];
  const clipboard = [];
  const toastMessages = [];
  const attributes = new Map();
  const classes = new Set(['tap-to-copy', 'copy-action']);
  const target = {
    textContent: '⧉ nazwa',
    classList: {
      contains: name => classes.has(name),
      add: name => classes.add(name),
      remove: name => classes.delete(name),
    },
    getAttribute: name => attributes.get(name) ?? null,
    setAttribute: (name, value) => attributes.set(name, String(value)),
  };
  const copyContext = vm.createContext({
    target,
    navigator: { clipboard: { writeText: async value => clipboard.push(value) } },
    document: {},
    window: {
      clearTimeout: () => {},
      setTimeout: (callback, delay) => {
        timers.push({ callback, delay });
        return timers.length;
      },
    },
    showToast: (message, type) => toastMessages.push({ message, type }),
  });
  vm.runInContext('const copyFeedbackTimers = new WeakMap();\n' + script.slice(copyStart, copyEnd), copyContext);
  await vm.runInContext('copyText("19230000.00", target, "Skopiowano 19230000.00 GP")', copyContext);
  assert.deepEqual(clipboard, ['19230000.00']);
  assert.equal(target.textContent, '✓ nazwa');
  assert.equal(timers.at(-1).delay, 1200);
  assert.deepEqual(toastMessages.at(-1), {
    message: 'Skopiowano 19230000.00 GP',
    type: 'success',
  });
  timers.at(-1).callback();
  assert.equal(target.textContent, '⧉ nazwa');
});

test('active cycle close form preserves edited values across background polling rerenders', async () => {
  const closeCycle = confirmedCycle({
    filled_quantity: 2,
    sell_quantity: 2,
    sold_quantity: 0,
  });
  render([closeCycle]);
  const accordions = [];
  const collectAccordions = node => {
    if (node.className === 'cycle-accordion') accordions.push(node);
    for (const child of node.children) collectAccordions(child);
  };
  collectAccordions(root);
  assert.equal(accordions.length, 4, 'filled BUY cycle has plan edit, partial fill, quick SELL and close accordions');
  assert.ok(accordions.every(node => node.children[1].hidden), 'ledger accordions start collapsed');
  let controls = inputs();
  const cost = controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42');
  const received = controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42');
  const status = controls.find(node => node.tagName === 'SELECT');
  const soldQuantity = controls.find(node => node.id === 'sold-quantity-active-cycle-42');
  assert.ok(cost && received && status && soldQuantity);
  assert.equal(cost.value, '1234', 'confirmed ledger cost must prefill the read-only assertion');
  assert.equal(cost.readOnly, true, 'the BUY cost assertion must not be editable');
  assert.equal(byClass(root, 'cycle-close-forecast-hint'), null);
  assert.equal(soldQuantity.disabled, true, 'FULL close disables sold quantity');
  assert.equal(cost.readOnly, true);
  assert.equal(cost.value, '1234');
  received.value = '11223,75';
  received.dispatchEvent('input');
  status.value = 'PARTIAL';
  status.dispatchEvent('change');
  assert.equal(soldQuantity.disabled, false, 'PARTIAL close enables sold quantity');
  assert.equal(soldQuantity.value, '1', 'PARTIAL close defaults to at least one sold item');

  // Simulate the 15-second polling cycle replacing the Ledger DOM.
  render([closeCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '1234');
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42').value, '11223,75');
  assert.equal(controls.find(node => node.tagName === 'SELECT').value, 'PARTIAL');
  const rerenderedSoldQuantity = controls.find(node => node.id === 'sold-quantity-active-cycle-42');
  assert.equal(rerenderedSoldQuantity.disabled, false);
  assert.equal(rerenderedSoldQuantity.value, '1');

  // A failed POST must retain the draft for the next render.
  shouldFailClose = true;
  const closeButton = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl');
  await closeButton.dispatchEvent('click');
  render([closeCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '1234');

  // Only a successful close clears the draft.
  shouldFailClose = false;
  await inputs().find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
  assert.equal(loadCalls, 1);
  assert.equal(requests.length, 2);
  assert.equal(JSON.parse(requests.at(-1).options.body).sold_quantity, 1);
  assert.equal(JSON.parse(requests.at(-1).options.body).actual_cost_gp, '1234');
  render([closeCycle]);
  controls = inputs();
  assert.equal(
    controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value,
    '1234',
    'the confirmed ledger cost remains the read-only assertion after close',
  );
  assert.equal(byClass(root, 'cycle-close-forecast-hint'), null);
  assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42').value, '');
  assert.equal(controls.find(node => node.tagName === 'SELECT').value, 'FULL');
});

test('legacy Flipper cycle exposes evidence-backed reconciliation without creating another BUY', async () => {
  const legacyCycle = {
    ...cycle,
    scanner: 'flipper',
    opportunity_id: 'flipper:42:legacy',
    quantity: 1474,
    filled_quantity: 1474,
    actual_cost_gp: '159531.00',
    cost_source: 'UNKNOWN',
  };
  context.cycleAccordionState.set(legacyCycle.cycle_id, 'reconcile-buy');
  render([legacyCycle]);
  let controls = inputs();
  const quantity = controls.find(node => node.id === 'reconcile-qty-' + legacyCycle.cycle_id);
  const cost = controls.find(node => node.id === 'reconcile-cost-' + legacyCycle.cycle_id);
  const reason = controls.find(node => node.id === 'reconcile-reason-' + legacyCycle.cycle_id);
  const evidence = controls.find(node => node.id === 'reconcile-evidence-' + legacyCycle.cycle_id);
  const submit = controls.find(node => node.tagName === 'BUTTON' &&
    node.textContent === 'Uzgodnij historyczny BUY');
  const close = controls.find(node => node.tagName === 'BUTTON' &&
    node.textContent === 'Zamknij cykl');
  assert.ok(quantity && cost && reason && evidence && submit && close);
  assert.equal(quantity.value, '1474');
  assert.equal(quantity.readOnly, true);
  assert.equal(cost.value, '159531.00');
  assert.equal(cost.readOnly, true);
  assert.equal(close.disabled, true, 'close remains blocked until reconciliation succeeds');

  const beforeMissingEvidence = requests.length;
  await submit.dispatchEvent('click');
  assert.equal(requests.length, beforeMissingEvidence);
  assert.match(toasts.at(-1).message, /powód oraz konkretne źródło dowodu/);

  reason.value = 'Reconcile historical BUY records saved before HELM D3 deployment.';
  reason.dispatchEvent('input');
  evidence.value = 'Pre-deploy HELM journal export; cycle aggregate 1474 units / 159531.00 GP.';
  evidence.dispatchEvent('input');
  apiResponse = { cost_source: 'FLIPPER_BUY_FILLS', actual_cost_gp: '159531.00' };
  const loadsBefore = loadCalls;
  await submit.dispatchEvent('click');

  const request = requests.at(-1);
  const payload = JSON.parse(request.options.body);
  assert.equal(request.path, '/api/cycles/' + legacyCycle.cycle_id + '/reconcile-buy');
  assert.equal(payload.quantity, 1474);
  assert.equal(payload.total_cost_gp, '159531.00');
  assert.equal(payload.complete, true);
  assert.equal(payload.reason, reason.value);
  assert.equal(payload.evidence, evidence.value);
  assert.equal(payload.idempotency_key, 'test-reconcile-key');
  assert.equal(loadCalls, loadsBefore + 1);
  assert.equal(toasts.at(-1).type, 'success');
  assert.match(toasts.at(-1).message, /koszt potwierdzony w ledgerze/);
  apiResponse = {};
  context.cycleAccordionState.clear();
});

test('close form blocks forecast-only cost instead of submitting it as actual BUY', async () => {
  render([cycle]);
  const controls = inputs();
  const cost = controls.find(node => node.id === 'cost-active-cycle-42');
  const close = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl');
  assert.equal(cost.value, '');
  assert.equal(cost.readOnly, true);
  assert.equal(close.disabled, true);
  const before = requests.length;
  await close.dispatchEvent('click');
  assert.equal(requests.length, before);
  assert.match(toasts.at(-1).message, /kompletny i potwierdzony ledger BUY/);
});


test('partial close success toast uses backend realized PnL instead of total BUY cost', async () => {
  const closeCycle = confirmedCycle({
    filled_quantity: 4,
    sell_quantity: 4,
    sold_quantity: 0,
    actual_cost_gp: '100',
  });
  render([closeCycle]);
  const controls = inputs();
  const cost = controls.find(node => node.id === 'cost-active-cycle-42');
  const received = controls.find(node => node.id === 'actual-active-cycle-42');
  const status = controls.find(node => node.tagName === 'SELECT');
  const sold = controls.find(node => node.id === 'sold-quantity-active-cycle-42');
  assert.ok(cost && received && status && sold);
  assert.equal(cost.readOnly, true);
  assert.equal(cost.value, '100');
  received.value = '60';
  status.value = 'PARTIAL';
  status.dispatchEvent('change');
  sold.value = '2';
  sold.dispatchEvent('input');
  apiResponse = { realized_profit_gp: '10' };
  toasts.length = 0;

  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl')
    .dispatchEvent('click');

  assert.equal(toasts.at(-1).message, 'Cykl zamknięty · zysk netto: 10,00 GP');
  assert.equal(toasts.at(-1).type, 'success');
  assert.equal(JSON.parse(requests.at(-1).options.body).actual_cost_gp, '100');
  assert.equal(JSON.parse(requests.at(-1).options.body).actual_received_net_gp, '60');
  apiResponse = {};
});

test('close form keeps BUY cost read-only and rejects malformed proceeds', async () => {
  render([confirmedCycle({ actual_cost_gp: '100' })]);
  const controls = inputs();
  const cost = controls.find(node => node.id === 'cost-active-cycle-42');
  const received = controls.find(node => node.id === 'actual-active-cycle-42');
  const close = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl');
  assert.ok(cost && received && close);
  assert.equal(cost.readOnly, true);
  assert.equal(cost.value, '100');

  received.value = '1e5';
  const requestCount = requests.length;
  await close.dispatchEvent('click');
  assert.equal(requests.length, requestCount);
  assert.match(toasts.at(-1).message, /Faktyczny wpływ netto musi być nieujemną kwotą dziesiętną/);
});

test('FULL close sends null sold quantity and PARTIAL blocks zero proceeds and pool overflow', async () => {
  const closeCycle = confirmedCycle({
    cycle_id: 'zero-proceeds-cycle',
    filled_quantity: 2,
    sell_quantity: 2,
    actual_received_net_gp: '50',
    actual_cost_gp: '1234',
  });
  render([closeCycle]);
  let controls = inputs();
  const sold = controls.find(node => node.id === 'sold-quantity-zero-proceeds-cycle');
  const status = controls.find(node => node.tagName === 'SELECT');
  assert.ok(sold && status);
  assert.equal(sold.disabled, true);
  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
  assert.equal(JSON.parse(requests.at(-1).options.body).sold_quantity, null);

  render([closeCycle]);
  controls = inputs();
  const partialStatus = controls.find(node => node.tagName === 'SELECT');
  const partialSold = controls.find(node => node.id === 'sold-quantity-zero-proceeds-cycle');
  partialStatus.value = 'PARTIAL';
  partialStatus.dispatchEvent('change');
  assert.equal(partialSold.value, '1');
  partialSold.value = '0';
  partialSold.dispatchEvent('input');
  const requestCount = requests.length;
  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
  assert.equal(requests.length, requestCount);
  assert.match(toasts.at(-1).message, /sold_quantity must be positive/);

  partialSold.value = '3';
  partialSold.dispatchEvent('input');
  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
  assert.equal(requests.length, requestCount);
  assert.match(toasts.at(-1).message, /docelowej puli/);
});

test('SELL form starts blank and records one-step idempotent sale data', async () => {
  const sellingCycle = {
    ...cycle,
    phase: 'SELL',
    filled_quantity: 3,
    actual_cost_gp: '300',
    cost_source: 'FLIPPER_BUY_FILLS',
    sell_quantity: 5,
    sold_quantity: 2,
    actual_received_net_gp: '240',
  };
  render([sellingCycle]);
  let controls = inputs();
  const sellQty = controls.find(node => node.id === 'partial-sell-qty-active-cycle-42');
  const revenue = controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42');
  assert.ok(sellQty && revenue);
  assert.equal(sellQty.value, '', 'SELL quantity must require an explicit operator entry');
  sellQty.value = '2';
  sellQty.dispatchEvent('input');
  revenue.value = '275,50';
  revenue.dispatchEvent('input');
  render([sellingCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'partial-sell-qty-active-cycle-42').value, '2');
  assert.equal(controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42').value, '275,50');
  const partialSellButton = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj SELL');
  assert.ok(partialSellButton);
  await partialSellButton.dispatchEvent('click');
  assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/record-sale');
  assert.deepEqual(JSON.parse(requests.at(-1).options.body), {
    quantity: 2,
    total_revenue_gp: '275.50',
    idempotency_key: 'test-reconcile-key',
  });
  assert.equal(context.cycleAccordionState.has(sellingCycle.cycle_id), false);
});

test('partial SELL uses secure random bytes when randomUUID is unavailable and reuses the key on retry', async () => {
  const sellingCycle = {
    ...cycle,
    phase: 'SELL',
    filled_quantity: 3,
    actual_cost_gp: '300',
    cost_source: 'FLIPPER_BUY_FILLS',
    sell_quantity: 5,
    sold_quantity: 2,
    actual_received_net_gp: '240',
  };
  const previousCrypto = context.crypto;
  const previousApiResponse = apiResponse;
  let randomCalls = 0;
  vm.runInContext('clearPartialSellIdempotencyKey("active-cycle-42")', run);
  vm.runInContext('cycleCloseDrafts.delete("active-cycle-42")', run);
  vm.runInContext('cycleAccordionState.delete("active-cycle-42")', run);
  context.crypto = {
    getRandomValues: bytes => {
      randomCalls += 1;
      for (let index = 0; index < bytes.length; index += 1) bytes[index] = index;
      return bytes;
    },
  };
  apiResponse = { status: 'ACTIVE' };
  try {
    render([sellingCycle]);
    const controls = inputs();
    const quantity = controls.find(node => node.id === 'partial-sell-qty-active-cycle-42');
    const revenue = controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42');
    const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj SELL');
    assert.ok(quantity && revenue && save);
    quantity.value = '2';
    revenue.value = '275,50';

    const initialRequestCount = requests.length;
    failureStatus = 503;
    await save.dispatchEvent('click');
    assert.equal(requests.length, initialRequestCount + 1);
    assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/record-sale');
    const firstPayload = JSON.parse(requests.at(-1).options.body);
    assert.deepEqual(firstPayload, {
      quantity: 2,
      total_revenue_gp: '275.50',
      idempotency_key: '00010203-0405-4607-8809-0a0b0c0d0e0f',
    });
    assert.equal(randomCalls, 1);
    assert.match(toasts.at(-1).message, /backend detail for status 503/);
    assert.equal(save.disabled, false, 'a failed request must leave SELL retryable');

    failureStatus = 0;
    await save.dispatchEvent('click');
    const retryPayload = JSON.parse(requests.at(-1).options.body);
    assert.equal(retryPayload.idempotency_key, firstPayload.idempotency_key);
    assert.equal(randomCalls, 1, 'an identical retry must reuse the persisted idempotency key');
    assert.equal(toasts.at(-1).type, 'success');
  } finally {
    failureStatus = 0;
    context.crypto = previousCrypto;
    apiResponse = previousApiResponse;
    vm.runInContext('clearPartialSellIdempotencyKey("active-cycle-42")', run);
    vm.runInContext('cycleCloseDrafts.delete("active-cycle-42")', run);
  }
});

test('partial SELL reports missing secure randomness without leaving the action disabled', async () => {
  const sellingCycle = {
    ...cycle,
    phase: 'SELL',
    filled_quantity: 3,
    actual_cost_gp: '300',
    cost_source: 'FLIPPER_BUY_FILLS',
    sell_quantity: 5,
    sold_quantity: 2,
  };
  const previousCrypto = context.crypto;
  vm.runInContext('clearPartialSellIdempotencyKey("active-cycle-42")', run);
  vm.runInContext('cycleCloseDrafts.delete("active-cycle-42")', run);
  vm.runInContext('cycleAccordionState.delete("active-cycle-42")', run);
  context.crypto = {};
  try {
    render([sellingCycle]);
    const controls = inputs();
    const quantity = controls.find(node => node.id === 'partial-sell-qty-active-cycle-42');
    const revenue = controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42');
    const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj SELL');
    assert.ok(quantity && revenue && save);
    quantity.value = '1';
    revenue.value = '100';

    const initialRequestCount = requests.length;
    await save.dispatchEvent('click');
    assert.equal(requests.length, initialRequestCount);
    assert.match(toasts.at(-1).message, /Bezpieczny generator identyfikatorów/);
    assert.equal(save.disabled, false, 'missing secure randomness must not strand the SELL action');
  } finally {
    context.crypto = previousCrypto;
    vm.runInContext('clearPartialSellIdempotencyKey("active-cycle-42")', run);
    vm.runInContext('cycleCloseDrafts.delete("active-cycle-42")', run);
  }
});

test('partial Flipper BUY uses secure random bytes when randomUUID is unavailable', async () => {
  const flipperCycle = { ...cycle, scanner: 'flipper' };
  const previousCrypto = context.crypto;
  let randomCalls = 0;
  vm.runInContext('clearPartialFillIdempotencyKey("active-cycle-42")', run);
  vm.runInContext('cycleAccordionState.delete("active-cycle-42")', run);
  context.crypto = {
    getRandomValues: bytes => {
      randomCalls += 1;
      for (let index = 0; index < bytes.length; index += 1) bytes[index] = index;
      return bytes;
    },
  };
  try {
    render([flipperCycle]);
    const controls = inputs();
    const quantity = controls.find(node => node.id === 'partial-qty-active-cycle-42');
    const cost = controls.find(node => node.id === 'partial-cost-active-cycle-42');
    const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj BUY');
    assert.ok(quantity && cost && save);
    quantity.value = '2';
    cost.value = '42,50';

    const initialRequestCount = requests.length;
    failureStatus = 503;
    await save.dispatchEvent('click');
    assert.equal(requests.length, initialRequestCount + 1);
    const firstPayload = JSON.parse(requests.at(-1).options.body);
    assert.equal(
      firstPayload.idempotency_key,
      '00010203-0405-4607-8809-0a0b0c0d0e0f',
      'fallback must produce an RFC 4122 version 4 UUID',
    );
    assert.equal(randomCalls, 1);
    assert.match(toasts.at(-1).message, /backend detail for status 503/);

    failureStatus = 0;
    await save.dispatchEvent('click');
    const retryPayload = JSON.parse(requests.at(-1).options.body);
    assert.equal(retryPayload.idempotency_key, firstPayload.idempotency_key);
    assert.equal(randomCalls, 1, 'a retry with the same payload must reuse its idempotency key');
  } finally {
    failureStatus = 0;
    context.crypto = previousCrypto;
    vm.runInContext('clearPartialFillIdempotencyKey("active-cycle-42")', run);
  }
});

test('partial BUY submits the total tranche cost contract', async () => {
  render([cycle]);
  let controls = inputs();
  controls.find(node => node.id === 'partial-qty-active-cycle-42').value = '2';
  controls.find(node => node.id === 'partial-cost-active-cycle-42').value = '42,50';
  const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj BUY');
  await save.dispatchEvent('click');
  assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/partial-fill');
  assert.deepEqual(JSON.parse(requests.at(-1).options.body), {
    quantity: 2,
    total_cost_gp: '42.50',
  });
  assert.equal(context.cycleAccordionState.has(cycle.cycle_id), false);
});

test('partial BUY rejects a quantity above the remaining pool without sending a request', async () => {
  const partiallyFilled = {
    ...cycle,
    quantity: 3,
    filled_quantity: 2,
  };
  render([partiallyFilled]);
  const controls = inputs();
  const quantity = controls.find(node => node.id === 'partial-qty-active-cycle-42');
  const cost = controls.find(node => node.id === 'partial-cost-active-cycle-42');
  const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj BUY');
  assert.ok(quantity && cost && save);
  quantity.value = '2';
  cost.value = '20';
  const requestCount = requests.length;
  const toastCount = toasts.length;
  await save.dispatchEvent('click');
  assert.equal(requests.length, requestCount);
  assert.equal(toasts.length, toastCount + 1);
  assert.equal(toasts.at(-1).type, 'warning');
  assert.match(toasts.at(-1).message, /pozostałej puli/);
});

test('Crafting ledger shows separate name and remaining-quantity copy actions and clear craft label', () => {
  const componentCycle = {
    ...cycle,
    cycle_id: 'component-copy-cycle',
    quantity: 4,
    filled_quantity: 2,
    sell_units_per_cycle: 10,
    ingredients: [{
      item_id: 8,
      item_name: 'Teak log',
      required_qty: 8,
      bought_qty: 4,
      remaining_qty: 4,
      realized_buy_cost_gp: '42',
      avg_unit_buy_price_gp: '10.5',
    }],
  };
  render([componentCycle]);
  const copyActions = [];
  const visit = node => {
    if (node.className.includes('copy-action')) copyActions.push(node);
    for (const child of node.children) visit(child);
  };
  visit(root);
  assert.ok(copyActions.some(button => button.textContent === '⧉ nazwa'));
  assert.ok(copyActions.some(button => button.textContent === '⧉ brakuje 4'));
  const labels = [];
  const collectText = node => {
    if (node.textContent) labels.push(node.textContent);
    for (const child of node.children) collectText(child);
  };
  collectText(root);
  assert.ok(labels.includes('Crafty możliwe / plan'));
  assert.match(html, /addCopyAction\(line,ingredient\.item_name,"nazwa"\)/);
  assert.match(html, /addCopyAction\(line,String\(ingredient\.required_qty\),"ilość"\)/);
});

test('single ingredient BUY uses a static label, keeps accordion open and autofills remaining quantity', async () => {
  const single = {
    ...cycle,
    cycle_id: 'single-component-cycle',
    quantity: 4,
    filled_quantity: 1,
    ingredients: [{
      item_id: 8,
      item_name: 'Iron bar',
      required_qty: 8,
      bought_qty: 2,
      remaining_qty: 6,
      realized_buy_cost_gp: '20',
      avg_unit_buy_price_gp: '10',
    }],
  };
  render([single]);
  let controls = inputs();
  assert.equal(controls.some(node => node.tagName === 'SELECT' && node.id === 'partial-ingredient-single-component-cycle'), false);
  const staticLabels = [];
  const collectStaticLabels = node => {
    if (node.textContent) staticLabels.push(node.textContent);
    for (const child of node.children) collectStaticLabels(child);
  };
  collectStaticLabels(root);
  assert.ok(staticLabels.includes('Składnik: Iron bar · pozostało 6'));
  const quantity = controls.find(node => node.id === 'partial-qty-single-component-cycle');
  const cost = controls.find(node => node.id === 'partial-cost-single-component-cycle');
  const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj BUY');
  assert.ok(quantity && cost && save);
  assert.equal(quantity.value, '6');
  quantity.value = '2';
  quantity.dispatchEvent('input');
  cost.value = '20';
  await save.dispatchEvent('click');
  assert.equal(context.cycleAccordionState.get(single.cycle_id), 'partial');

  const afterFirstBuy = {
    ...single,
    actual_cost_gp: '40',
    ingredients: [{
      ...single.ingredients[0],
      bought_qty: 4,
      remaining_qty: 4,
      realized_buy_cost_gp: '40',
      avg_unit_buy_price_gp: '10',
    }],
  };
  render([afterFirstBuy]);
  controls = inputs();
  assert.equal(controls.some(node => node.tagName === 'SELECT' && node.id === 'partial-ingredient-single-component-cycle'), false);
  assert.equal(controls.find(node => node.id === 'partial-qty-single-component-cycle').value, '4');
  const partialAccordion = root.children.flatMap(node => node.children || [])
    .find(node => node.className === 'cycle-accordion' && node.children[0]?.textContent === '+ Zarejestruj BUY');
  assert.ok(partialAccordion);
  assert.equal(partialAccordion.children[1].hidden, false);

  const completed = {
    ...afterFirstBuy,
    filled_quantity: 2,
    ingredients: [{
      ...afterFirstBuy.ingredients[0],
      bought_qty: 8,
      remaining_qty: 0,
      realized_buy_cost_gp: '80',
      avg_unit_buy_price_gp: '10',
    }],
  };
  render([completed]);
  assert.equal(context.cycleAccordionState.has(single.cycle_id), false);
  const completedCopyActions = [];
  const collectCopyActions = node => {
    if (node.className.includes('copy-action')) completedCopyActions.push(node);
    for (const child of node.children) collectCopyActions(child);
  };
  collectCopyActions(root);
  assert.equal(
    completedCopyActions.some(button => button.textContent === '⧉ brakuje 0'),
    false,
    'fully purchased ingredients must not show a zero-quantity copy action',
  );
});

test('multi-component BUY defaults to the next unfinished ingredient', () => {
  const componentCycle = {
    ...cycle,
    cycle_id: 'multi-select-cycle',
    quantity: 4,
    filled_quantity: 1,
    ingredients: [
      { item_id: 8, item_name: 'Teak log', required_qty: 8, bought_qty: 8, remaining_qty: 0 },
      { item_id: 36, item_name: 'Steel bar', required_qty: 12, bought_qty: 3, remaining_qty: 9 },
    ],
  };
  render([componentCycle]);
  const controls = inputs();
  const selected = controls.find(node => node.tagName === 'SELECT');
  const quantity = controls.find(node => node.id === 'partial-qty-multi-select-cycle');
  assert.ok(selected && quantity);
  assert.equal(selected.value, '36');
  assert.equal(quantity.value, '9');
});

test('Crafting SELL asks only for sold quantity and total net proceeds', () => {
  const componentCycle = {
    ...cycle,
    cycle_id: 'component-sell-cycle',
    phase: 'SELL',
    scanner: 'crafting',
    cost_source: 'CRAFTING_BUY_TRANCHES',
    quantity: 4,
    filled_quantity: 2,
    sell_units_per_cycle: 10,
    available_output_qty: 20,
    sell_quantity: 15,
    sold_quantity: 0,
    actual_cost_gp: '135',
    purchases_total_gp: '135',
    cogs_consumed_gp: '104',
    sell_tax_percentage: '5',
    ingredients: [{
      item_id: 8,
      item_name: 'Teak log',
      required_qty: 8,
      bought_qty: 4,
      remaining_qty: 4,
      realized_buy_cost_gp: '42',
    }],
  };
  render([componentCycle]);
  const controls = inputs();
  const quantity = controls.find(node => node.id === 'partial-sell-qty-component-sell-cycle');
  const revenue = controls.find(node => node.id === 'partial-sell-revenue-component-sell-cycle');
  assert.ok(quantity && revenue);
  assert.equal(quantity.value, '', 'component SELL quantity must not default to the full remainder');
  assert.equal(controls.some(node => node.id === 'sell-price-component-sell-cycle'), false);
  assert.equal(byClass(root, 'component-break-even-preview'), null);
  quantity.value = '10';
  quantity.dispatchEvent('input');
  revenue.value = '250';
  revenue.dispatchEvent('input');
  render([componentCycle]);
  const rerendered = inputs();
  assert.equal(rerendered.find(node => node.id === 'partial-sell-qty-component-sell-cycle').value, '10');
  assert.equal(rerendered.find(node => node.id === 'partial-sell-revenue-component-sell-cycle').value, '250');
});

test('cycle age warnings use started_at even after a recent phase transition', () => {
  const staleCycle = {
    ...cycle,
    phase: 'SELL',
    started_at: new Date(Date.now() - 26 * 60 * 60 * 1000).toISOString(),
    phase_changed_at: new Date().toISOString(),
  };
  render([staleCycle]);
  const badge = byClass(root, 'cycle-age');
  assert.ok(badge);
  assert.match(badge.className, /warning/);
  assert.match(badge.textContent, /1 d/);
  const renderedText = [];
  const collectRenderedText = node => {
    if (node.textContent) renderedText.push(node.textContent);
    for (const child of node.children) collectRenderedText(child);
  };
  collectRenderedText(root);
  assert.ok(renderedText.some(value => value.includes('Konto 1 · główne')));
  assert.ok(renderedText.some(value => value.includes('Cykl trwa ponad 24 godziny')));
});


test('closed cycle edit drafts survive polling and clear after a successful correction', async () => {
  const closedCycle = {
    ...cycle,
    cycle_id: 'closed-cycle-42',
    status: 'CLOSED_PARTIAL',
    filled_quantity: 2,
    actual_cost_gp: '1200',
    actual_received_net_gp: '1300',
    sold_quantity: 1,
    sell_quantity: 2,
    sell_price_gp: '700',
    closed_at: '2026-11-22T12:00:00Z',
    realized_profit_gp: '100',
    realized_roi_pct: '8.33',
    slot_hours: '4',
    realized_gp_per_hour: '25',
    forecast_deviation_pct: '50',
  };
  vm.runInContext('cycleAccordionState.set("closed-cycle-42", "edit-closed")', run);
  render([closedCycle]);
  let controls = inputs();
  const byId = id => controls.find(node => node.id === id);
  assert.ok(controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Edytuj rozliczenie'));
  assert.ok(byId('edit-filled_quantity-closed-cycle-42'));
  assert.ok(byId('edit-actual_cost_gp-closed-cycle-42'));
  assert.ok(byId('edit-actual_received_net_gp-closed-cycle-42'));
  assert.ok(byId('edit-sold_quantity-closed-cycle-42'));
  assert.ok(byId('edit-sell_quantity-closed-cycle-42'));
  assert.ok(byId('edit-sell_price_gp-closed-cycle-42'));
  assert.ok(byId('edit-closed_at-closed-cycle-42'));
  assert.ok(byId('edit-status-closed-cycle-42'));

  byId('edit-filled_quantity-closed-cycle-42').value = '3';
  byId('edit-filled_quantity-closed-cycle-42').dispatchEvent('input');
  byId('edit-actual_cost_gp-closed-cycle-42').value = '1250,75';
  byId('edit-actual_cost_gp-closed-cycle-42').dispatchEvent('input');
  byId('edit-actual_received_net_gp-closed-cycle-42').value = '1400,25';
  byId('edit-actual_received_net_gp-closed-cycle-42').dispatchEvent('input');
  byId('edit-sold_quantity-closed-cycle-42').value = '2';
  byId('edit-sold_quantity-closed-cycle-42').dispatchEvent('input');
  byId('edit-closed_at-closed-cycle-42').value = '2026-11-22T13:00:00';
  byId('edit-closed_at-closed-cycle-42').dispatchEvent('input');
  byId('edit-status-closed-cycle-42').value = 'CLOSED_FULL';
  byId('edit-status-closed-cycle-42').dispatchEvent('change');

  render([closedCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'edit-filled_quantity-closed-cycle-42').value, '3');
  assert.equal(controls.find(node => node.id === 'edit-actual_cost_gp-closed-cycle-42').value, '1250,75');
  assert.equal(controls.find(node => node.id === 'edit-actual_received_net_gp-closed-cycle-42').value, '1400,25');
  assert.equal(controls.find(node => node.id === 'edit-sold_quantity-closed-cycle-42').value, '2');
  assert.equal(controls.find(node => node.id === 'edit-closed_at-closed-cycle-42').type, 'datetime-local');
  assert.equal(controls.find(node => node.id === 'edit-closed_at-closed-cycle-42').value, '2026-11-22T13:00:00');
  assert.equal(controls.find(node => node.id === 'edit-status-closed-cycle-42').value, 'CLOSED_FULL');

  const previousLoadCalls = loadCalls;
  shouldFailClose = true;
  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zapisz korektę').dispatchEvent('click');
  render([closedCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'edit-actual_cost_gp-closed-cycle-42').value, '1250,75');

  shouldFailClose = false;
  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zapisz korektę').dispatchEvent('click');
  assert.equal(requests.at(-1).path, '/api/cycles/closed-cycle-42/edit-closed');
  const body = JSON.parse(requests.at(-1).options.body);
  assert.equal(body.actual_cost_gp, '1250.75');
  assert.equal(body.actual_received_net_gp, '1400.25');
  assert.equal(body.filled_quantity, 3);
  assert.equal(body.status, 'CLOSED_FULL');
  assert.equal(body.closed_at, vm.runInContext('localDateTimeToIso("2026-11-22T13:00:00")', run));
  assert.match(body.closed_at, /[+-]\d{2}:\d{2}$/);
  assert.equal(loadCalls, previousLoadCalls + 1);

  render([closedCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'edit-actual_cost_gp-closed-cycle-42').value, '1200');
  assert.equal(controls.find(node => node.id === 'edit-status-closed-cycle-42').value, 'CLOSED_PARTIAL');
});

test('closed cycle polling does not replace the focused edit control', () => {
  const closedCycle = {
    ...cycle,
    cycle_id: 'focused-edit-cycle',
    status: 'CLOSED_FULL',
    filled_quantity: 2,
    actual_cost_gp: '120',
    actual_received_net_gp: '140',
    sold_quantity: 2,
    sell_quantity: 2,
    closed_at: '2026-11-22T12:00:00Z',
  };
  vm.runInContext('cycleAccordionState.set("focused-edit-cycle", "edit-closed")', run);
  render([closedCycle]);
  const focused = inputs().find(node => node.id === 'edit-actual_cost_gp-focused-edit-cycle');
  assert.ok(focused);
  document.activeElement = focused;
  const before = root.children[0];
  render([closedCycle]);
  assert.equal(root.children[0], before, 'polling guard must avoid replacing the focused form');
  assert.equal(document.activeElement, focused);
  document.activeElement = null;
});

test('closed cycle edit maps HTTP 409 and 422 to Polish operator messages and logs details', async () => {
  const closedCycle = {
    ...cycle,
    cycle_id: 'localized-error-cycle',
    status: 'CLOSED_FULL',
    filled_quantity: 2,
    actual_cost_gp: '120',
    actual_received_net_gp: '140',
    sold_quantity: 2,
    sell_quantity: 2,
    closed_at: '2026-11-22T12:00:00Z',
  };
  vm.runInContext('cycleAccordionState.set("localized-error-cycle", "edit-closed")', run);
  for (const [status, expected] of [
    [409, /Cykl został zmieniony lub nie jest już zamknięty/],
    [422, /Dane korekty są nieprawidłowe/],
  ]) {
    render([closedCycle]);
    failureStatus = status;
    const save = inputs().find(node => node.tagName === 'BUTTON' && node.textContent === 'Zapisz korektę');
    await save.dispatchEvent('click');
    assert.match(toasts.at(-1).message, expected);
    assert.equal(toasts.at(-1).type, 'error');
    assert.match(consoleErrors.at(-1)[0], /Cycle correction failed/);
    assert.equal(consoleErrors.at(-1)[1].status, status);
    assert.match(consoleErrors.at(-1)[1].detail, /backend detail/);
  }
  failureStatus = 0;
});

test('datetime-local conversion preserves an explicit local offset in ISO payloads', () => {
  const value = '2026-11-22T13:45:30';
  const iso = vm.runInContext('localDateTimeToIso("2026-11-22T13:45:30")', run);
  assert.match(iso, /^2026-11-22T13:45:30[+-]\d{2}:\d{2}$/);
  assert.equal(vm.runInContext('isoToLocalDateTimeInput('+JSON.stringify(iso)+')', run), value);
  assert.equal(vm.runInContext('localDateTimeToIso("not-a-date")', run), null);
  assert.equal(
    vm.runInContext('localDateTimeToIso("2026-02-30T12:00:00")', run),
    null,
    'calendar-impossible dates must be rejected instead of rolling into March',
  );
});


test('closed cycle editor marks required quantities and clarifies empty SKIPPED cost', async () => {
  const skippedCycle = {
    ...cycle,
    cycle_id: 'skipped-cost-semantics',
    status: 'SKIPPED',
    filled_quantity: 1,
    actual_cost_gp: '20',
    predicted_cost_gp: '100',
    actual_received_net_gp: null,
    sold_quantity: 0,
    sell_quantity: null,
    sell_price_gp: null,
    closed_at: '2026-11-22T12:00:00Z',
  };
  vm.runInContext('cycleAccordionState.set("skipped-cost-semantics", "edit-closed")', run);
  render([skippedCycle]);
  const controls = inputs();
  const byId = id => controls.find(node => node.id === id);
  const labelFor = id => {
    let found = null;
    const visit = node => {
      if (node.tagName === 'LABEL' && node.children.some(child => child.id === id)) found = node;
      for (const child of node.children) visit(child);
    };
    visit(root);
    return found;
  };
  assert.equal(labelFor('edit-filled_quantity-skipped-cost-semantics')?.className, 'cycle-edit-required');
  assert.equal(labelFor('edit-sold_quantity-skipped-cost-semantics')?.className, 'cycle-edit-required');
  const hint = byClass(root, 'cycle-edit-skipped-hint');
  assert.match(hint.textContent, /puste pole.*czyści actual_cost_gp/);
  assert.match(hint.textContent, /koszt prognozowany pozostaje punktem odniesienia/);

  const cost = byId('edit-actual_cost_gp-skipped-cost-semantics');
  assert.equal(cost.value, '20', 'an existing explicit cost is shown rather than silently discarded');
  cost.value = '';
  cost.dispatchEvent('input');
  const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zapisz korektę');
  await save.dispatchEvent('click');
  const body = JSON.parse(requests.at(-1).options.body);
  assert.equal(body.status, 'SKIPPED');
  assert.equal(body.actual_cost_gp, null, 'an empty SKIPPED cost is sent as an explicit clear');
});

test('canceling a closed cycle edit discards its per-cycle draft', () => {
  const skippedCycle = {
    ...cycle,
    cycle_id: 'skipped-cycle-9',
    status: 'SKIPPED',
    filled_quantity: 1,
    actual_cost_gp: '20',
    actual_received_net_gp: null,
    sold_quantity: 0,
    sell_quantity: null,
    sell_price_gp: null,
    closed_at: '2026-11-22T12:00:00Z',
  };
  vm.runInContext('cycleAccordionState.set("skipped-cycle-9", "edit-closed")', run);
  render([skippedCycle]);
  let controls = inputs();
  const cost = controls.find(node => node.id === 'edit-actual_cost_gp-skipped-cycle-9');
  assert.ok(cost);
  cost.value = '25';
  cost.dispatchEvent('input');
  render([skippedCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'edit-actual_cost_gp-skipped-cycle-9').value, '25');
  controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Anuluj').dispatchEvent('click');
  render([skippedCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'edit-actual_cost_gp-skipped-cycle-9').value, '20');
});

test('BUY and one-step SELL forms preserve drafts during polling rerenders', () => {
  const filledCycle = {
    ...confirmedCycle({
      filled_quantity: 1,
      phase: 'BUY',
      phase_changed_at: '2026-11-21T10:00:00Z',
      available_output_qty: 1,
    }),
  };
  render([filledCycle]);
  let controls = inputs();
  const quantity = controls.find(node => node.id === 'partial-qty-active-cycle-42');
  const buyCost = controls.find(node => node.id === 'partial-cost-active-cycle-42');
  const sellQuantity = controls.find(node => node.id === 'partial-sell-qty-active-cycle-42');
  const totalRevenue = controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42');
  assert.ok(quantity && buyCost && sellQuantity && totalRevenue);

  quantity.value = '1';
  quantity.dispatchEvent('input');
  buyCost.value = '126,50';
  buyCost.dispatchEvent('input');
  sellQuantity.value = '1';
  sellQuantity.dispatchEvent('input');
  totalRevenue.value = '155,75';
  totalRevenue.dispatchEvent('input');

  render([filledCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'partial-qty-active-cycle-42').value, '1');
  assert.equal(controls.find(node => node.id === 'partial-cost-active-cycle-42').value, '126,50');
  assert.equal(controls.find(node => node.id === 'partial-sell-qty-active-cycle-42').value, '1');
  assert.equal(controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42').value, '155,75');
});

test('active BUY plan editor preserves its draft and submits a compare-and-swap quantity', async () => {
  const craftingCycle = {
    ...cycle,
    quantity: 10,
    filled_quantity: 2,
    actual_cost_gp: '12.00',
    phase: 'BUY',
    ingredients: [
      { item_id: 11, item_name: 'Oak', required_qty: 20, remaining_qty: 16, bought_qty: 4 },
    ],
  };
  vm.runInContext('cycleAccordionState.set("active-cycle-42", "edit-buy-plan")', run);
  render([craftingCycle]);
  let controls = inputs();
  const quantity = controls.find(node => node.id === 'buy-plan-qty-active-cycle-42');
  assert.ok(quantity);
  assert.equal(quantity.value, '10');
  const renderedText = [];
  const collectText = node => {
    if (node.textContent) renderedText.push(node.textContent);
    for (const child of node.children) collectText(child);
  };
  collectText(root);
  assert.ok(renderedText.some(value => value.includes('qty_per_craft')));

  quantity.value = '6';
  quantity.dispatchEvent('input');
  render([craftingCycle]);
  controls = inputs();
  assert.equal(controls.find(node => node.id === 'buy-plan-qty-active-cycle-42').value, '6');
  const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zapisz plan BUY');
  const requestCount = requests.length;
  await save.dispatchEvent('click');
  assert.equal(requests.length, requestCount + 1);
  assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/edit-buy-plan');
  assert.deepEqual(JSON.parse(requests.at(-1).options.body), { expected_quantity: 10, quantity: 6 });
  assert.equal(vm.runInContext('cycleBuyPlanDrafts.has("active-cycle-42")', run), false);
});

test('active BUY plan editor does not appear after the cycle enters SELL', () => {
  const sellCycle = { ...cycle, phase: 'SELL', phase_changed_at: '2026-11-21T10:00:00Z' };
  render([sellCycle]);
  assert.equal(inputs().some(node => node.id === 'buy-plan-qty-active-cycle-42'), false);
});

test('canceling the active BUY plan correction clears its per-cycle draft', () => {
  vm.runInContext('cycleAccordionState.set("active-cycle-42", "edit-buy-plan")', run);
  const activeCycle = { ...cycle, quantity: 10, phase: 'BUY' };
  render([activeCycle]);
  let controls = inputs();
  const quantity = controls.find(node => node.id === 'buy-plan-qty-active-cycle-42');
  quantity.value = '8';
  quantity.dispatchEvent('input');
  render([activeCycle]);
  controls = inputs();
  controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Anuluj').dispatchEvent('click');
  render([activeCycle]);
  assert.equal(inputs().find(node => node.id === 'buy-plan-qty-active-cycle-42').value, '10');
  assert.equal(vm.runInContext('cycleBuyPlanDrafts.has("active-cycle-42")', run), false);
});


test('Ledger separates active cycles from closed history and preserves expansion during polling', () => {
  vm.runInContext('closedCyclesExpanded = false', run);
  const activeFirst = {
    ...cycle,
    cycle_id: 'active-first',
    item_name: 'Active first',
    started_at: '2026-11-20T10:00:00Z',
  };
  const closedOlder = {
    ...cycle,
    cycle_id: 'closed-older',
    item_name: 'Closed older',
    status: 'CLOSED_FULL',
    started_at: '2026-11-19T10:00:00Z',
    closed_at: '2026-11-20T10:00:00Z',
  };
  const activeSecond = {
    ...cycle,
    cycle_id: 'active-second',
    item_name: 'Active second',
    started_at: '2026-11-21T10:00:00Z',
  };
  const closedNewer = {
    ...cycle,
    cycle_id: 'closed-newer',
    item_name: 'Closed newer',
    status: 'CLOSED_PARTIAL',
    started_at: '2026-11-18T10:00:00Z',
    closed_at: '2026-11-22T10:00:00Z',
  };
  const mixedCycles = [activeFirst, closedOlder, activeSecond, closedNewer];
  const cardName = card => card.children[0].children.find(node => node.tagName === 'STRONG').textContent;

  render(mixedCycles);
  const activeCards = root.children.filter(node => node.tagName === 'ARTICLE');
  assert.deepEqual(activeCards.map(cardName), ['Active first', 'Active second']);

  const history = root.children.find(node => node.tagName === 'DETAILS');
  assert.ok(history, 'closed cycles must be rendered in a separate details section');
  assert.equal(history.open, false, 'closed history starts collapsed');
  assert.equal(history.children[0].textContent, 'Zakończone cykle (2)');
  assert.deepEqual(history.children[1].children.map(cardName), ['Closed newer', 'Closed older']);

  history.open = true;
  history.dispatchEvent('toggle');
  render(mixedCycles);
  const rerenderedHistory = root.children.find(node => node.className === 'closed-cycles');
  assert.ok(rerenderedHistory);
  assert.equal(rerenderedHistory.open, true, 'polling rerenders must preserve the manually expanded history');

  vm.runInContext('closedCyclesExpanded = false', run);
  render([closedOlder, closedNewer]);
  assert.equal(root.children[0].textContent, 'Brak aktywnych pozycji na mostku.');
  assert.equal(find(root, 'DETAILS').open, false);
});
 
test('closed cycles can be reopened after explicit confirmation while skipped cycles stay terminal', async () => {
  const closedCycle = confirmedCycle({
    cycle_id: 'closed-cycle-reopen',
    status: 'CLOSED_PARTIAL',
    phase: 'SELL',
    filled_quantity: 2,
    sell_quantity: 2,
    sold_quantity: 2,
    actual_received_net_gp: '250',
    cogs_gp: '200',
    closed_at: '2026-12-10T12:00:00Z',
  });
  const skippedCycle = {
    ...cycle,
    cycle_id: 'skipped-cycle-reopen',
    status: 'SKIPPED',
    closed_at: '2026-12-10T12:00:00Z',
  };
  confirmationResult = false;
  const beforeCancel = requests.length;
  render([closedCycle, skippedCycle], { force: true });
  let controls = inputs();
  const reopen = controls.find(node => node.id === 'cycle-reopen-closed-cycle-reopen');
  assert.ok(reopen);
  assert.equal(controls.some(node => node.id === 'cycle-reopen-skipped-cycle-reopen'), false);
  await reopen.dispatchEvent('click');
  assert.equal(requests.length, beforeCancel, 'cancelled confirmation must not call the API');
  assert.match(confirmationPrompts.at(-1), /Historia BUY.*pozostaną zachowane/);

  confirmationResult = true;
  const beforeOpen = requests.length;
  const previousLoads = loadCalls;
  controls = inputs();
  await controls.find(node => node.id === 'cycle-reopen-closed-cycle-reopen').dispatchEvent('click');
  assert.equal(requests.length, beforeOpen + 1);
  assert.equal(requests.at(-1).path, '/api/cycles/closed-cycle-reopen/reopen');
  assert.equal(requests.at(-1).options.method, 'POST');
  assert.equal(Object.hasOwn(requests.at(-1).options, 'body'), false);
  assert.equal(loadCalls, previousLoads + 1);
  assert.equal(toasts.at(-1).type, 'success');
  assert.match(toasts.at(-1).message, /historia transakcji zachowana/);
  confirmationResult = true;
});

test('Crafting quote validation during background polling does not toast when C-lite limit is exceeded', async () => {
  const errorMessage = 'Ilość przekracza aktualny limit C-lite wybranego konta.';
  assert.ok(
    script.includes('if(item.scanner==="crafting")scheduleQuote();'),
    'initial render and polling must call scheduleQuote without notification permission',
  );
  assert.ok(
    script.includes('quantity.addEventListener("input",()=>scheduleQuote({notify:true}));'),
    'manual quantity changes must opt into quote feedback',
  );

  const toasts = [];
  const callbacks = [];
  const requests = [];
  const quoteContext = vm.createContext({
    quantity: { value: '12' },
    summaryAccount: { account_id: 'main' },
    item: { opportunity_id: 'crafting:teak-shield' },
    rememberInputs: () => {},
    clearQuote: () => {},
    applyQuote: () => {},
    showToast: (message, type) => toasts.push({ message, type }),
    api: async (path, options) => {
      requests.push({ path, body: JSON.parse(options.body) });
      throw new Error(errorMessage);
    },
    window: {
      clearTimeout: () => {},
      setTimeout: callback => { callbacks.push(callback); return callbacks.length; },
    },
  });
  vm.runInContext(`let quoteTimer = null, quoteVersion = 0;\n${quoteSource}`, quoteContext);

  // renderOpportunities invokes this default path on the initial render and every polling refresh.
  for (let tick = 0; tick < 2; tick += 1) {
    vm.runInContext('scheduleQuote()', quoteContext);
    await callbacks[tick]();
  }

  assert.equal(requests.length, 2);
  assert.ok(requests.every(request => request.path === '/api/opportunities/quote'));
  assert.ok(requests.every(request => request.body.quantity === 12));
  assert.deepEqual(toasts, [], 'background quote validation must never emit a toast');

  // A user-initiated quantity change explicitly opts into the same validation feedback.
  vm.runInContext('scheduleQuote({ notify: true })', quoteContext);
  await callbacks[2]();
  assert.deepEqual(toasts, [{ message: errorMessage, type: 'warning' }]);
});


test('background opportunity polling preserves active sizing input and focus', () => {
  const guardStart = script.indexOf('  function shouldPreserveOpportunityDom(root) {');
  const renderStart = script.indexOf('  function renderOpportunities(data,{backgroundPolling=false,force=false}={})', guardStart);
  const renderEnd = script.indexOf('\n  const cycleCloseDrafts = new Map();', renderStart);
  assert.notEqual(guardStart, -1, 'opportunity DOM guard must exist');
  assert.notEqual(renderStart, -1, 'opportunity renderer must exist');
  assert.notEqual(renderEnd, -1, 'opportunity renderer boundary must exist');
  const rendererSource = script.slice(guardStart, renderEnd);

  class OpportunityElement {
    constructor(tag) {
      this.tagName = tag.toUpperCase();
      this.children = [];
      this.listeners = new Map();
      this.attributes = new Map();
      this.className = '';
      this.style = { setProperty: () => {} };
      this.value = '';
      this.textContent = '';
      this.disabled = false;
      this.hidden = false;
      this.open = false;
    }
    append(...nodes) {
      for (const node of nodes) {
        node.parentElement = this;
        this.children.push(node);
      }
    }
    replaceChildren(...nodes) {
      for (const child of this.children) child.parentElement = null;
      this.children = [];
      this.append(...nodes);
    }
    addEventListener(type, callback) {
      const callbacks = this.listeners.get(type) || [];
      callbacks.push(callback);
      this.listeners.set(type, callbacks);
    }
    dispatchEvent(type) {
      for (const callback of this.listeners.get(type) || []) {
        callback({ target: this, preventDefault: () => {} });
      }
    }
    setAttribute(name, value) {
      this.attributes.set(name, String(value));
      this[name] = String(value);
    }
    getAttribute(name) {
      return this.attributes.get(name) ?? null;
    }
    contains(target) {
      return this === target || this.children.some(child => child.contains(target));
    }
    querySelector(selector) {
      if (selector !== 'details[open], [aria-expanded="true"]') return null;
      const visit = parent => {
        for (const child of parent.children) {
          if ((child.tagName === 'DETAILS' && child.open) ||
              child.getAttribute('aria-expanded') === 'true') return child;
          const found = visit(child);
          if (found) return found;
        }
        return null;
      };
      return visit(this);
    }
  }

  const opportunityList = new OpportunityElement('div');
  const opportunitiesSection = new OpportunityElement('section');
  opportunitiesSection.append(opportunityList);
  const document = {
    activeElement: null,
    createElement: tag => new OpportunityElement(tag),
    querySelector: () => null,
  };
  const add = (parent, tag, className, value) => {
    const element = new OpportunityElement(tag);
    element.className = className || '';
    if (value !== undefined) element.textContent = String(value);
    parent.append(element);
    return element;
  };
  const context = vm.createContext({
    document,
    window: {
      setTimeout: () => 1,
      clearTimeout: () => {},
      setInterval: () => 1,
      clearInterval: () => {},
    },
    $: selector => selector === '#opportunities'
      ? opportunitiesSection
      : selector === '#opportunityList' ? opportunityList : null,
    add,
    renderOpportunityAccountFilter: () => {},
    compactTimestamp: value => String(value),
    fmt: value => String(value ?? 'n/d'),
    fmt2: value => String(value ?? 'n/d'),
    esc: value => String(value ?? ''),
    accountDisplayName: (accountId, label) => label || String(accountId),
    addTapCopy: (parent, value, label) => add(parent, 'button', 'tap-to-copy', label),
    addPriceChip: (parent, label, value) => add(parent, 'span', 'price-chip', label + String(value ?? '')),
    addCopyAction: (parent, value, label) => add(parent, 'button', 'copy-action', label),
    updateTapCopy: () => {},
    setDisplayValue: (node, value) => { node.textContent = String(value); },
    updatePriceChip: () => {},
    addLoreLine: () => {},
    accountLockReason: () => '',
    api: async () => ({}),
    showToast: () => {},
    copyText: () => {},
    load: async () => {},
    encodeURIComponent,
    Date,
    Map,
    Set,
    String,
    Number,
    Math,
    JSON,
  });
  vm.runInContext(`
    let opportunityStrategy = "all";
    let hideZeroVolume = true;
    let selectedFleetAccount = null;
    let latestOpportunitiesData = null;
    const opportunityInputValues = new Map();
    const opportunityDirtyKeys = new Set();
    let lastOpportunityDataSignature = null;
    ${rendererSource}
  `, context);
  const renderOpportunities = vm.runInContext('renderOpportunities', context);
  const data = {
    accounts: [{
      account_id: 'main',
      label: 'Main',
      occupied_slots: 0,
      max_slots: 2,
      available_slots: 2,
      free_slots: 2,
      budget_gp: 1000,
      free_budget_gp: 1000,
      free_budget_label: '1000',
    }],
    opportunities: [{
      opportunity_id: 'opportunity-42',
      scanner: 'flipper',
      item_id: 42,
      name: 'Test ore',
      captured_at: '2026-11-23T22:00:00Z',
      sizing: {
        main: {
          profitable: true,
          optimal_qty: 5,
          optimal_net_profit_gp: '125',
          optimal_invested_gp: '500',
          max_qty: 10,
          free_slots: 2,
          quantity_kind: 'items',
          buy_unit_price_gp: '100',
          sell_unit_price_gp: '130',
          sizable: true,
        },
      },
    }],
  };
  const findQuantity = () => {
    const visit = node => {
      if (node.tagName === 'INPUT' && node.type === 'number') return node;
      for (const child of node.children) {
        const found = visit(child);
        if (found) return found;
      }
      return null;
    };
    return visit(opportunityList);
  };

  renderOpportunities(data);
  const quantity = findQuantity();
  assert.ok(quantity, 'opportunity sizing quantity input must render');
  assert.equal(quantity.value, '5');
  const originalCard = opportunityList.children[0];

  // Identical backend data must not replace the existing opportunity cards.
  renderOpportunities(data, { backgroundPolling: true });
  assert.strictEqual(opportunityList.children[0], originalCard);

  // A changed payload must still leave the active sizing control and focus untouched.
  document.activeElement = quantity;
  const changedWhileFocused = {
    ...data,
    opportunities: [{
      ...data.opportunities[0],
      captured_at: '2026-11-23T22:00:15Z',
      sizing: {
        main: { ...data.opportunities[0].sizing.main, optimal_qty: 6 },
      },
    }],
  };
  renderOpportunities(changedWhileFocused, { backgroundPolling: true });
  assert.strictEqual(opportunityList.children[0], originalCard);
  assert.strictEqual(document.activeElement, quantity);

  // After the operator edits the amount, the draft remains protected even after blur.
  quantity.value = '7';
  quantity.dispatchEvent('input');
  document.activeElement = null;
  const changedAfterEdit = {
    ...changedWhileFocused,
    opportunities: [{
      ...changedWhileFocused.opportunities[0],
      captured_at: '2026-11-23T22:00:30Z',
      sizing: {
        main: { ...changedWhileFocused.opportunities[0].sizing.main, optimal_qty: 8 },
      },
    }],
  };
  renderOpportunities(changedAfterEdit, { backgroundPolling: true });
  assert.strictEqual(opportunityList.children[0], originalCard);
  assert.strictEqual(findQuantity(), quantity);
  assert.equal(quantity.value, '7');
  assert.strictEqual(vm.runInContext('latestOpportunitiesData', context), changedAfterEdit);

  // Explicit refresh can bypass the polling freeze while restoring the user's sizing draft.
  renderOpportunities(changedAfterEdit, { backgroundPolling: true, force: true });
  assert.notStrictEqual(opportunityList.children[0], originalCard);
  assert.equal(findQuantity().value, '7');
});


test('manual refresh waits for Crafting and Flipper before reloading dashboard data', async () => {
  const refreshStart = script.indexOf('  async function waitForRefreshCompletion() {');
  const refreshEnd = script.indexOf('\n  initSkippyMode();', refreshStart);
  assert.notEqual(refreshStart, -1, 'manual refresh completion polling must exist');
  assert.notEqual(refreshEnd, -1, 'manual refresh handler boundary must exist');
  const refreshSource = script.slice(refreshStart, refreshEnd);

  class RefreshButton {
    constructor() {
      this.disabled = false;
      this.textContent = 'Odśwież dane';
      this.listeners = new Map();
    }
    addEventListener(type, callback) { this.listeners.set(type, callback); }
    dispatchEvent(type) { return this.listeners.get(type)?.({ target: this }); }
  }

  const button = new RefreshButton();
  const freshnessChip = new RefreshButton();
  const requests = [];
  const refreshStates = [
    { state: 'running', retry_after_seconds: 0 },
    { state: 'completed', completed_scanners: ['crafting', 'flipper'], retry_after_seconds: 0 },
  ];
  const reloads = [];
  const statusUpdates = [];
  const toasts = [];
  const context = vm.createContext({
    $: selector => selector === '#refreshBtn' ? button : selector === '#dataFreshness' ? freshnessChip : null,
    api: async (path, options = {}) => {
      requests.push({ path, options });
      if (path === '/api/refresh' && options.method === 'POST') {
        return { state: 'running', job_id: 'refresh-job' };
      }
      if (path === '/api/refresh') return refreshStates.shift();
      throw new Error('Unexpected API request: ' + path);
    },
    renderRefreshButton: refresh => statusUpdates.push(refresh.state),
    setState: (...args) => statusUpdates.push(args[0]),
    showToast: (message, type) => toasts.push({ message, type }),
    load: async options => reloads.push(options),
    window: {
      setTimeout: (callback, delay) => {
        assert.equal(delay, 1000);
        callback();
        return 1;
      },
    },
  });
  vm.runInContext(refreshSource, context, { filename: 'tools/helm.html' });
  await button.dispatchEvent('click');

  assert.deepEqual(requests.map(request => request.path), [
    '/api/refresh',
    '/api/refresh',
    '/api/refresh',
  ]);
  assert.equal(requests[0].options.method, 'POST');
  assert.deepEqual(JSON.parse(requests[0].options.body), {
    scanners: ['crafting', 'flipper'],
  });
  assert.equal(reloads.length, 1);
  assert.equal(reloads[0].forceOpportunities, true);
  assert.ok(statusUpdates.includes('Odświeżono Crafting + Market Flipper'));
  assert.deepEqual(toasts, []);
});

test('inventory view exposes liquidation profiles, current bids and aggregate history labels', () => {
  assert.match(html, /data-tab="inventory">Ładownia<\/button>/);
  assert.match(html, /\.active\{[^}]*border-color:var\(--action\)/);
  assert.match(script, /button\.scrollIntoView\(\{behavior:"smooth",block:"nearest",inline:"center"\}\)/);
  assert.match(html, /ASK konkurencji/);
  assert.match(script, /SELL_NOW:"🟢 SPRZEDAJ TERAZ",LIST_AND_WAIT:"🔵 WYSTAW I CZEKAJ",HOLD:"🟣 TRZYMAJ"/);
  assert.match(script, /history_coverage_days/);
  assert.match(html, /inventoryProfile/);
  assert.match(html, /FAST CASH/);
  assert.match(script, /const inventoryEditDrafts = new Map\(\)/);
  assert.match(script, /function inventoryFrozen\(\)[\s\S]*?inventoryRoot\?\.contains\(active\)/);
  assert.match(script, /inventoryEditDrafts\.set\(editKey,[\s\S]*?value:quantityInput\.value/);
  assert.match(script, /api\("\/api\/inventory\/upsert"/);
  assert.match(html, /\.inventory-edit>summary\{[^}]*min-height:44px/);
  assert.match(html, /\.inventory-edit-actions\{[^}]*gap:10px/);
  assert.match(script, /const fragment=document\.createDocumentFragment\(\)/);
  assert.match(script, /item\.tradeable\?"":"📦 "/);
  assert.match(script, /showUndoToast\(saleId\)[\s\S]*?"COFNIJ"[\s\S]*?"X"[\s\S]*?setTimeout\(dismiss,5000\)/);
  assert.match(script, /api\("\/api\/inventory\/undo-sale"/);
  assert.match(script, /net\.value=quantity\.value\&\&item\.net_average_gp/);
  assert.match(script, /option\.setAttribute\("role","option"\)/);
  assert.match(script, /itemIdInput\.value=String\(item\.item_id\)/);
  assert.match(script, /String\(inventorySelected\.item_id\)!==\$\("#inventoryItemId"\)\.value/);
  assert.match(script, /input\.value\.replace\(\/\\D\/g,""\)/);
  assert.match(script, /\\u00a0/);
  assert.match(html, /\.inventory-stat\{[^}]*display:flex;flex-direction:column;gap:6px/);
  assert.match(html, /#inventorySubmit\{grid-column:1\/-1;width:100%;min-height:48px\}/);
  assert.match(html, /\.inventory-stats\{display:grid;grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
  assert.match(html, /\.inventory-card\{grid-template-columns:minmax\(0,1fr\)/);
  assert.ok(html.includes('.inventory-actions{display:flex;align-items:center;justify-content:space-between;'));
  assert.match(script, /function formatInventoryDecimal\(value,maxFractionDigits=2\)/);
  assert.match(script, /function formatInventoryTrend\(item\)/);
  assert.match(script, /function formatInventoryRefreshStatus\(item\)/);
  assert.match(script, /refresh_telemetry/);
  assert.match(script, /ostatni przebieg/);
  assert.match(script, /partia/);
  assert.match(script, /⚪ BRAK REKOMENDACJI/);
  assert.match(script, /Szczegóły danych rynkowych/);
  assert.match(html, /\.inventory-metrics\{display:grid;grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
  assert.match(html, /\.inventory-manual-actions\{display:flex/);
});
test('inventory card quantity editor preserves drafts across polling and handles save, cancel and API errors', async () => {
  class InventoryElement {
    constructor(tag, ownerDocument) {
      this.tagName = tag.toUpperCase();
      this.ownerDocument = ownerDocument;
      this.children = [];
      this.listeners = new Map();
      this.className = '';
      this.textContent = '';
      this.value = '';
      this.disabled = false;
      this.open = false;
    }
    append(...nodes) { this.children.push(...nodes); }
    contains(target) {
      return this === target || this.children.some(child => child.contains(target));
    }
    replaceChildren(...nodes) {
      this.children = nodes.flatMap(node => node.tagName === 'FRAGMENT' ? node.children : [node]);
    }
    addEventListener(type, callback) {
      const callbacks = this.listeners.get(type) || [];
      callbacks.push(callback);
      this.listeners.set(type, callbacks);
    }
    setAttribute(name, value) { this[name] = String(value); }
    dispatchEvent(type) {
      let result;
      for (const callback of this.listeners.get(type) || []) result = callback({ target: this });
      return result;
    }
    focus() { this.ownerDocument.activeElement = this; }
    blur() {
      if (this.ownerDocument.activeElement === this) this.ownerDocument.activeElement = null;
    }
  }

  const document = {
    activeElement: null,
    createElement: tag => new InventoryElement(tag, document),
    createDocumentFragment: () => new InventoryElement('fragment', document),
  };
  const inventoryRoot = new InventoryElement('div', document);
  const statsRoot = new InventoryElement('div', document);
  const taxRoot = new InventoryElement('div', document);
  const slotsRoot = new InventoryElement('div', document);
  const roots = new Map([
    ['#inventoryList', inventoryRoot],
    ['#inventoryStats', statsRoot],
    ['#inventoryTax', taxRoot],
    ['#inventorySlots', slotsRoot],
  ]);
  let latestItems = [{
    item_id: 77,
    item_name: 'Iron ore',
    quantity: 10,
    tradeable: true,
    catalog_known: true,
    data_quality: 'OK',
    samples: 36,
    window_days: 1,
    quick_liquidation_covered_net_gp: '100',
    covered_quantity: 10,
    estimated_patient_net_gp: '100',
    data_status: 'OK',
    history_status: 'OK',
    coverage_ratio: '1',
    observed_competitive_ask_gp: '13',
    recommended_action: 'HOLD',
    recommended_quantity: 10,
    decision_quality: 'HIGH',
    reason_codes: ['RECENT_BUCKET_MEAN_RISING_VS_PRIOR_WINDOW'],
    trend_status: 'UP',
    trend_change_pct: '12',
    history_coverage_days: '4',
    recent_bucket_mean_gross_gp: '12',
    prior_bucket_mean_gross_gp: '10',
    bid_unit_net_gp: '9.5',
    listing_quote_gross_gp: '13',
    listing_quote_net_gp: '123.5',
    q_max: 10,
    q_sellable: 10,
    signal_state: 'HOLD',
    net_average_gp: '10',
    book_status: 'fresh',
    refresh_status: {
      book: {
        status: 'RETRY_WAIT', consecutive_failures: 2,
        last_attempt_at: '2026-12-18T10:00:00+00:00',
        next_retry_at: '2026-12-18T10:02:00+00:00', error_type: 'RateLimited',
      },
      history: {
        status: 'OK', consecutive_failures: 0,
        last_attempt_at: '2026-12-18T09:00:00+00:00',
        next_retry_at: null, error_type: null,
      },
    },
    book_age_seconds: 30,
  }];
  let failWrite = false;
  let writeFailureStatus = 422;
  const requests = [];
  const toasts = [];
  const findAll = (node, predicate) => {
    const found = [];
    const visit = current => {
      if (predicate(current)) found.push(current);
      for (const child of current.children) visit(child);
    };
    visit(node);
    return found;
  };
  const findClass = (node, className) =>
    findAll(node, candidate => candidate.className.split(/\s+/).includes(className))[0] || null;
  const findButton = (node, label) =>
    findAll(node, candidate => candidate.tagName === 'BUTTON' && candidate.textContent === label)[0] || null;
  const response = () => ({
    items: latestItems,
    net_now_gp: '100',
    potential_p75_gp: '0',
    patience_gp: '0',
    realized_gp: '0',
    tax_rate: '0',
    tax_source: 'api_cache',
    slots: { slots_unavailable: false, accounts: [] },
  });
  const inventoryContext = vm.createContext({
    document,
    $: selector => roots.get(selector),
    add: (parent, tag, className, value) => {
      const element = document.createElement(tag);
      element.className = className || '';
      if (value !== undefined) element.textContent = String(value);
      parent.append(element);
      return element;
    },
    fmt: value => String(value ?? 'n/d'),
    showToast: (message, type) => toasts.push({ message, type }),
    copyText: () => {},
    openInventorySale: () => {},
    api: async (path, options = {}) => {
      requests.push({ path, options });
    if (path.startsWith('/api/inventory?profile=')) return response();
      if (path === '/api/inventory/upsert') {
        if (failWrite) {
          const error = new Error('Nieprawidłowa ilość');
          error.status = writeFailureStatus;
          throw error;
        }
        const body = JSON.parse(options.body);
        latestItems = body.quantity === 0
          ? latestItems.filter(item => item.item_id !== body.item_id)
          : latestItems.map(item => item.item_id === body.item_id
            ? { ...item, item_name: body.item_name, quantity: body.quantity }
            : item);
        return { ok: true, item_id: body.item_id };
      }
      throw new Error('Unexpected API route: ' + path);
    },
  });
  const inventoryStart = script.indexOf('  let latestInventoryData=null;');
  const inventoryEnd = script.indexOf('  function openInventorySale(item)', inventoryStart);
  assert.notEqual(inventoryStart, -1, 'inventory renderer state must exist');
  assert.notEqual(inventoryEnd, -1, 'inventory card renderer block must be complete');
  vm.runInContext(script.slice(inventoryStart, inventoryEnd), inventoryContext);

  await vm.runInContext('loadInventory()', inventoryContext);
  assert.ok(findAll(inventoryRoot, node => node.textContent.includes('TRZYMAJ')).length > 0);
  assert.ok(findAll(inventoryRoot, node => node.textContent === 'Trend: ↑ +12%').length > 0);
  assert.ok(findAll(inventoryRoot, node => node.textContent === 'Pokrycie BID: 100%').length > 0);
  assert.ok(findClass(inventoryRoot, 'inventory-recommendation'));
  const refreshStatus = findClass(inventoryRoot, 'inventory-refresh-status');
  assert.match(refreshStatus.textContent, /Księga BID: oczekuje na retry/);
  assert.match(refreshStatus.textContent, /ostatnia próba 2026-12-18 10:00:00 UTC/);
  assert.match(refreshStatus.textContent, /następna próba 2026-12-18 10:02:00 UTC/);
  assert.match(refreshStatus.textContent, /przyczyna RateLimited/);
  assert.match(refreshStatus.textContent, /Historia: OK/);
  assert.ok(findClass(inventoryRoot, 'inventory-metrics'));
  assert.ok(findClass(inventoryRoot, 'inventory-details'));
  assert.ok(findClass(inventoryRoot, 'inventory-copy-actions'));
  assert.ok(findClass(inventoryRoot, 'inventory-manual-actions'));
  assert.ok(findAll(inventoryRoot, node => node.textContent.includes('ASK konkurencji')).length > 0);
  let editor = findClass(inventoryRoot, 'inventory-edit');
  let summary = findClass(inventoryRoot, 'inventory-edit-summary');
  let quantity = findClass(inventoryRoot, 'inventory-edit-input');
  assert.ok(editor && summary && quantity);
  assert.equal(editor.open, false);
  assert.equal(quantity.value, '10');

  summary.dispatchEvent('click');
  editor.open = true;
  editor.dispatchEvent('toggle');
  quantity.value = '7';
  document.activeElement = quantity;
  quantity.dispatchEvent('input');

  latestItems = [{ ...latestItems[0], quantity: 12 }];
  await vm.runInContext('loadInventory()', inventoryContext);
  assert.equal(document.activeElement, quantity, 'polling must not replace the focused input');
  assert.equal(quantity.value, '7', 'polling must not overwrite the typed draft');

  document.activeElement = null;
  await vm.runInContext('loadInventory()', inventoryContext);
  editor = findClass(inventoryRoot, 'inventory-edit');
  quantity = findClass(inventoryRoot, 'inventory-edit-input');
  assert.equal(editor.open, true, 'the expanded editor must survive a background rerender');
  assert.equal(quantity.value, '7', 'the draft must survive a background rerender');

  failWrite = true;
  let save = findButton(inventoryRoot, 'Zapisz stan');
  document.activeElement = save;
  for (const status of [409, 422]) {
    writeFailureStatus = status;
    await save.dispatchEvent('click');
    assert.equal(save.disabled, false, 'failed writes must re-enable save');
    assert.equal(quantity.value, '7', 'failed writes must leave the field untouched');
    assert.equal(vm.runInContext('inventoryEditDrafts.get("77").value', inventoryContext), '7');
    assert.equal(toasts.at(-1).message, 'Nieprawidłowa ilość');
  }

  failWrite = false;
  save = findButton(inventoryRoot, 'Zapisz stan');
  document.activeElement = save;
  await save.dispatchEvent('click');
  const writes = requests.filter(request => request.path === '/api/inventory/upsert');
  assert.equal(writes.length, 3, 'both failed requests and the successful retry must be recorded');
  assert.deepEqual(JSON.parse(writes[2].options.body), {
    item_id: 77,
    item_name: 'Iron ore',
    quantity: 7,
  });
  assert.equal(vm.runInContext('inventoryEditDrafts.has("77")', inventoryContext), false);
  assert.equal(latestItems[0].quantity, 7);
  assert.equal(findClass(inventoryRoot, 'inventory-edit-input').value, '7');

  editor = findClass(inventoryRoot, 'inventory-edit');
  summary = findClass(inventoryRoot, 'inventory-edit-summary');
  summary.dispatchEvent('click');
  editor.open = true;
  quantity = findClass(inventoryRoot, 'inventory-edit-input');
  quantity.value = '5';
  document.activeElement = quantity;
  quantity.dispatchEvent('input');
  const writesBeforeCancel = writes.length;
  const cancel = findButton(inventoryRoot, 'Anuluj');
  document.activeElement = cancel;
  await cancel.dispatchEvent('click');
  assert.equal(vm.runInContext('inventoryEditDrafts.has("77")', inventoryContext), false);
  assert.equal(requests.filter(request => request.path === '/api/inventory/upsert').length, writesBeforeCancel);
  assert.equal(findClass(inventoryRoot, 'inventory-edit').open, false);
  assert.equal(findClass(inventoryRoot, 'inventory-edit-input').value, '7');

  editor = findClass(inventoryRoot, 'inventory-edit');
  summary = findClass(inventoryRoot, 'inventory-edit-summary');
  summary.dispatchEvent('click');
  editor.open = true;
  editor.dispatchEvent('toggle');
  quantity = findClass(inventoryRoot, 'inventory-edit-input');
  quantity.value = '6';
  document.activeElement = quantity;
  quantity.dispatchEvent('input');
  summary.dispatchEvent('click');
  editor.open = false;
  editor.dispatchEvent('toggle');
  assert.equal(
    vm.runInContext('inventoryEditDrafts.has("77")', inventoryContext),
    false,
    'collapsing the editor must remove the uncommitted draft',
  );

  latestItems = [{
    ...latestItems[0],
    item_name: 'Legendary Ancient Dragonbone Longblade of the Forgotten Kingdom',
    recommended_action: 'INSUFFICIENT_DATA',
    reason_codes: ['FRESH_TRADEABLE_BOOK_AND_TAX_REQUIRED'],
    data_status: 'MISSING',
    history_status: 'MISSING',
    trend_status: 'ERROR',
    trend_change_pct: null,
    book_status: 'missing',
    book_age_seconds: null,
    covered_quantity: null,
    coverage_ratio: null,
    bid_unit_net_gp: null,
    quick_liquidation_covered_net_gp: null,
    listing_quote_gross_gp: null,
    observed_competitive_ask_gp: null,
    recent_bucket_mean_gross_gp: null,
    history_coverage_days: null,
  }];
  document.activeElement = null;
  await vm.runInContext('loadInventory()', inventoryContext);
  const noDataRecommendation = findClass(inventoryRoot, 'inventory-recommendation');
  assert.equal(noDataRecommendation.textContent, '⚪ BRAK REKOMENDACJI');
  assert.equal(findClass(inventoryRoot, 'inventory-trend-row').textContent, 'Trend niedostępny');
  assert.equal(findClass(inventoryRoot, 'inventory-book-status').textContent, 'Brak księgi BID');
  assert.equal(findClass(inventoryRoot, 'inventory-metric').children[1].textContent, 'n/d');
  assert.equal(findButton(inventoryRoot, '✓ sprzedaj').disabled, false, 'manual sale remains separate from the system recommendation');
  assert.equal(findClass(inventoryRoot, 'inventory-copy-actions').children[1].disabled, true, 'unknown BID coverage must not be copied as zero');
  assert.equal(findClass(inventoryRoot, 'inventory-details').children[0].textContent, 'Szczegóły danych rynkowych');
});

test('inventory display formatters preserve missing values and use Polish precision', () => {
  const helperStart = script.indexOf('  function multiplyInventoryDecimal(value,multiplier){');
  const helperEnd = script.indexOf('\n  function renderInventoryCards(data)', helperStart);
  assert.notEqual(helperStart, -1, 'inventory formatting helpers must exist');
  assert.notEqual(helperEnd, -1, 'inventory formatting helpers must be complete');
  const context = vm.createContext({});
  vm.runInContext(script.slice(helperStart, helperEnd), context);
  const format = expression => vm.runInContext(expression, context);
  const grouped = '1' + String.fromCharCode(160) + '234' + String.fromCharCode(160) + '567,9';
  assert.equal(format('formatInventoryDecimal("946.61000",2)'), '946,61');
  assert.equal(format('formatInventoryDecimal("891.000",2)'), '891');
  assert.equal(format('formatInventoryDecimal("1234567.895",2)'), grouped);
  assert.equal(format('formatInventoryDecimal(null,2)'), 'n/d');
  assert.equal(format('formatInventoryDecimal("invalid",2)'), 'n/d');
  assert.equal(format('formatInventoryPercent("0.9876")'), '98,8%');
  assert.equal(format('formatInventoryDays("2.8")'), '2,8 dnia');
  assert.equal(format('formatInventoryDays("1")'), '1 dzień');
  assert.equal(format('formatInventoryTrend({data_status:"OK",history_status:"OK",trend_status:"UP",trend_change_pct:"12.04"})'), 'Trend: ↑ +12%');
  assert.equal(format('formatInventoryTrend({data_status:"OK",history_status:"OK",trend_status:"DOWN",trend_change_pct:"-12.34"})'), 'Trend: ↓ -12,3%');
  assert.equal(format('formatInventoryTrend({data_status:"OK",history_status:"OK",trend_status:"FLAT",trend_change_pct:"0"})'), 'Trend: → 0%');
  assert.equal(format('formatInventoryTrend({data_status:"MISSING",history_status:"ERROR",trend_status:"ERROR",trend_change_pct:null})'), 'Trend niedostępny');
});

test('inventory liquidation estimates render null as n/d without a GP suffix', () => {
  const formatterStart = script.indexOf('  const fmt = value => {');
  const formatterEnd = script.indexOf('  const ACCOUNT_LABELS', formatterStart);
  const statsStart = script.indexOf('  function inventoryStat(parent,label,value){');
  const statsEnd = script.indexOf('  function renderInventoryCards(data)', statsStart);
  assert.notEqual(formatterStart, -1, 'shared GP formatter must exist');
  assert.notEqual(formatterEnd, -1, 'shared GP formatter block must be complete');
  assert.notEqual(statsStart, -1, 'inventory statistics renderer must exist');
  assert.notEqual(statsEnd, -1, 'inventory statistics renderer block must be complete');

  const inventoryStats = new Element('div');
  const inventoryTax = new Element('div');
  const inventorySlots = new Element('div');
  const roots = new Map([
    ['#inventoryStats', inventoryStats],
    ['#inventoryTax', inventoryTax],
    ['#inventorySlots', inventorySlots],
  ]);
  const inventoryContext = vm.createContext({
    $: selector => roots.get(selector),
    add: (parent, tag, className, value) => {
      const element = new Element(tag);
      element.className = className || '';
      if (value !== undefined) element.textContent = value;
      parent.append(element);
      return element;
    },
  });
  vm.runInContext(script.slice(formatterStart, formatterEnd), inventoryContext);
  vm.runInContext(script.slice(statsStart, statsEnd), inventoryContext);
  inventoryContext.data = {
    quick_liquidation_covered_net_gp: null,
    estimated_patient_net_gp: null,
    net_sales_receipts_gp: '12',
    covered_quantity: 0,
    stock_quantity: 5,
    leader: null,
    tax_rate: '0',
    tax_source: 'api_cache',
    slots: { slots_unavailable: false, accounts: [] },
  };
  vm.runInContext('renderInventoryStats(data)', inventoryContext);

  const tile = label => inventoryStats.children.find(
    candidate => candidate.children[0]?.textContent === label,
  );
  for (const label of ['Szybka likwidacja · pokryta część netto', 'Szacunek netto przy średniej cenie z historii']) {
    const stat = tile(label);
    assert.ok(stat, label + ' tile must render');
    assert.equal(stat.children[1].children[0].textContent, 'n/d');
    assert.equal(stat.children[1].children.length, 1, 'unknown values must not receive a GP suffix');
  }
  assert.equal(tile('Znane wpływy netto ze sprzedaży').children[1].children[0].textContent, '12');
  assert.equal(tile('Znane wpływy netto ze sprzedaży').children[1].children[1].textContent, 'GP');
});


test('account budget drafts and focus survive changed 15-second polling payloads', () => {
  const start = script.indexOf('  let lastAccountsDataSignature=null;');
  const end = script.indexOf('  function renderStatus(data)', start);
  assert.notEqual(start, -1, 'account render signature state must exist');
  assert.notEqual(end, -1, 'account renderer boundary must exist');
  const source = script.slice(start, end);

  const accountRoot = new Element('div');
  const document = { activeElement: null };
  const findInput = node => {
    if (node.tagName === 'INPUT') return node;
    for (const child of node.children) {
      const match = findInput(child);
      if (match) return match;
    }
    return null;
  };
  const context = vm.createContext({
    $: selector => selector === '#accountList' ? accountRoot : null,
    document,
    accountDisplayName: accountId => String(accountId),
    fmt: value => String(value),
    bindGroupedNumericInput: () => {},
    add: (parent, tag, className, value) => {
      const element = new Element(tag);
      element.className = className || '';
      if (value !== undefined) element.textContent = String(value);
      parent.append(element);
      return element;
    },
    showLedgerForAccount: () => {},
    api: async () => ({}),
    load: async () => {},
  });
  vm.runInContext(source, context, { filename: 'tools/helm.html' });
  const renderAccounts = context.renderAccounts;
  const initial = [{
    account_id: 'main', label: 'Main', occupied_slots: 1, max_slots: 6,
    available_slots: 5, budget_gp: '1000',
  }];
  renderAccounts(initial);
  const accountCard = accountRoot.children[0];
  const accountButton = accountCard.children.find(node => node.tagName === 'BUTTON');
  const accountSelect = new Element('select');
  accountSelect.value = 'alt1';
  accountCard.append(accountSelect);
  const tabbable = new Element('div');
  tabbable.hasAttribute = name => name === 'tabindex';
  tabbable.getAttribute = name => name === 'tabindex' ? '0' : null;
  accountCard.append(tabbable);
  const budget = findInput(accountRoot);
  assert.ok(budget, 'account budget input must render');
  budget.value = '1234';
  budget.dispatchEvent('input');
  const slots = accountCard.children.find(node => node.className === 'account-limit-field').children[0];
  slots.value = '8';
  slots.dispatchEvent('input');
  document.activeElement = budget;

  const changed = [{
    ...initial[0], budget_gp: '2000', occupied_slots: 2, available_slots: 4,
  }];
  document.activeElement = accountSelect;
  renderAccounts(changed);
  assert.strictEqual(accountRoot.children[0], accountCard, 'polling must preserve a focused select and its card');
  assert.strictEqual(accountCard.children.includes(accountSelect), true);
  assert.equal(accountSelect.value, 'alt1', 'focused select value must survive polling');

  document.activeElement = accountButton;
  renderAccounts(changed);
  assert.strictEqual(accountRoot.children[0], accountCard, 'polling must preserve a focused button and its card');
  assert.strictEqual(accountCard.children.includes(accountButton), true);

  document.activeElement = tabbable;
  renderAccounts(changed);
  assert.strictEqual(accountRoot.children[0], accountCard, 'polling must preserve focused tabindex controls');

  document.activeElement = budget;
  renderAccounts(changed);
  assert.strictEqual(findInput(accountRoot), budget, 'polling must not replace the focused input');
  assert.equal(budget.value, '1234', 'operator draft must remain untouched while focused');

  document.activeElement = null;
  renderAccounts(changed);
  assert.notStrictEqual(findInput(accountRoot), budget, 'polling may rebuild the account card after blur');
  assert.equal(findInput(accountRoot).value, '1234', 'blurred budget draft must survive changed server data');
  assert.equal(
    accountRoot.children[0].children.find(node => node.className === 'account-limit-field').children[0].value,
    '8',
    'blurred max_slots draft must survive changed server data',
  );
});


test('dashboard, inventory and vault loaders coalesce overlapping polling requests', async () => {
  const makeDeferredApi = () => {
    const pending = [];
    let active = 0;
    let maximumActive = 0;
    const api = path => {
      active += 1;
      maximumActive = Math.max(maximumActive, active);
      let resolve;
      let reject;
      const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
      pending.push({
        path,
        resolve: value => resolve(value),
        reject: error => reject(error),
      });
      return promise.finally(() => { active -= 1; });
    };
    return { api, pending, maximumActive: () => maximumActive };
  };

  const dashboardApi = makeDeferredApi();
  const dashboardStates = [];
  const opportunityRenders = [];
  const dashboardStart = script.indexOf('  let dashboardLoadInFlight=false;');
  const dashboardEnd = script.indexOf('\n\n  async function waitForRefreshCompletion()', dashboardStart);
  assert.notEqual(dashboardStart, -1, 'dashboard in-flight state must exist');
  assert.notEqual(dashboardEnd, -1, 'dashboard loader boundary must exist');
  const dashboardContext = vm.createContext({
    api: dashboardApi.api,
    renderFleetHeader: () => {},
    renderFreshness: () => {},
    renderRefreshButton: () => {},
    renderOpportunities: (...args) => opportunityRenders.push(args),
    renderCycles: () => {},
    renderAccounts: () => {},
    renderStatus: () => {},
    setState: (...args) => dashboardStates.push(args),
  });
  vm.runInContext(script.slice(dashboardStart, dashboardEnd), dashboardContext);
  const dashboardFirst = vm.runInContext('load({backgroundPolling:true})', dashboardContext);
  await Promise.resolve();
  vm.runInContext('load({forceOpportunities:true})', dashboardContext);
  assert.equal(dashboardApi.pending.length, 1, 'dashboard polling must not start a second request in flight');
  dashboardApi.pending[0].reject(Object.assign(new Error('HTTP 503'), { status: 503 }));
  await dashboardFirst;
  assert.equal(dashboardApi.pending.length, 2, 'a queued dashboard refresh must run after a failed request');
  dashboardApi.pending[1].resolve({
    accounts: [], opportunities: [], cycles: [], scan_runs: [], cache: {},
    market_history: {}, services: [], refresh: {}, process_rss_mb: null,
    process_rss_target_mb: 60,
  });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(dashboardApi.maximumActive(), 1, 'dashboard requests must remain single-flight');
  assert.equal(dashboardStates.some(state => state[0] === 'Brak dostępu'), true);
  assert.equal(dashboardStates.some(state => state[0] === 'Połączono'), true);
  assert.equal(opportunityRenders.at(-1)[1].force, true, 'queued manual refresh options must be retained');

  const inventoryApi = makeDeferredApi();
  const inventoryRoot = { textContent: 'existing focused editor', addEventListener() {} };
  const inventoryStart = script.indexOf('  async function loadInventory(){');
  const inventoryEnd = script.indexOf('\n  function openInventorySale(item)', inventoryStart);
  assert.notEqual(inventoryStart, -1, 'inventory loader must exist');
  assert.notEqual(inventoryEnd, -1, 'inventory loader boundary must exist');
  const inventoryContext = vm.createContext({
    $: () => inventoryRoot,
    api: inventoryApi.api,
    inventoryFrozen: () => true,
    renderInventoryStats: () => {},
  });
  vm.runInContext(
    'let inventoryLoadInFlight=false;let inventoryLoadQueued=false;let latestInventoryData=null;\n' +
    script.slice(inventoryStart, inventoryEnd),
    inventoryContext,
  );
  const inventoryFirst = vm.runInContext('loadInventory()', inventoryContext);
  await Promise.resolve();
  vm.runInContext('loadInventory()', inventoryContext);
  assert.equal(inventoryApi.pending.length, 1, 'inventory polling must not overlap');
  inventoryApi.pending[0].reject(new Error('temporary network failure'));
  await inventoryFirst;
  assert.equal(inventoryRoot.textContent, 'existing focused editor', 'a failed poll must not destroy focused draft DOM');
  assert.equal(inventoryApi.pending.length, 2, 'inventory polling must retry a queued refresh after failure');
  inventoryApi.pending[1].resolve({ items: [] });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(inventoryApi.maximumActive(), 1, 'inventory requests must remain single-flight');

  const vaultApi = makeDeferredApi();
  const vaultRoot = { replaceChildren() {} };
  const vaultRenders = [];
  const vaultStart = script.indexOf('  async function loadVault() {');
  const vaultEnd = script.indexOf('\n\n  let opportunityStrategy', vaultStart);
  assert.notEqual(vaultStart, -1, 'vault loader must exist');
  assert.notEqual(vaultEnd, -1, 'vault loader boundary must exist');
  const vaultContext = vm.createContext({
    $: () => vaultRoot,
    api: vaultApi.api,
    URLSearchParams,
    renderVault: data => vaultRenders.push(data),
    add: () => {},
  });
  vm.runInContext(
    'let vaultPeriod="7d";let vaultAccount="all";let lastVaultDataSignature=null;\n' +
    'let vaultLoadInFlight=false;let vaultLoadQueued=false;\n' +
    script.slice(vaultStart, vaultEnd),
    vaultContext,
  );
  const vaultFirst = vm.runInContext('loadVault()', vaultContext);
  await Promise.resolve();
  vm.runInContext('vaultPeriod="30d";loadVault()', vaultContext);
  assert.equal(vaultApi.pending.length, 1, 'vault filter changes must queue behind the current request');
  vaultApi.pending[0].resolve({ period: '7d' });
  await vaultFirst;
  assert.equal(vaultRenders.length, 0, 'a response for an obsolete filter must not render');
  assert.equal(vaultApi.pending.length, 2);
  assert.match(vaultApi.pending[1].path, /period=30d/);
  vaultApi.pending[1].resolve({ period: '30d' });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(vaultRenders, [{ period: '30d' }]);
  assert.equal(vaultApi.maximumActive(), 1, 'vault requests must remain single-flight');
});

test('collapsing a Ledger accordion clears only that form draft', async () => {
  const closeCycle = confirmedCycle({
    phase: 'SELL',
    filled_quantity: 2,
    sell_quantity: 2,
    sold_quantity: 0,
  });
  vm.runInContext(
    'cycleAccordionState.set("active-cycle-42", "close");' +
      'cycleCloseDrafts.set("active-cycle-42", {partial_quantity:"3"})',
    run,
  );
  document.activeElement = null;
  render([closeCycle]);
  const toggle = inputs().find(
    node => node.tagName === 'BUTTON' && node.textContent === 'ⓘ Zamknięcie cyklu / nota',
  );
  assert.ok(toggle);
  const controls = inputs();
  const cost = controls.find(node => node.id === 'cost-active-cycle-42');
  const received = controls.find(node => node.id === 'actual-active-cycle-42');
  assert.ok(cost && received);
  assert.equal(cost.readOnly, true);
  assert.equal(cost.value, '1234');
  received.value = '11223,75';
  received.dispatchEvent('input');
  assert.equal(
    Object.hasOwn(vm.runInContext('cycleCloseDrafts.get("active-cycle-42")', run), 'actual_cost_gp'),
    false,
  );

  await toggle.dispatchEvent('click');
  assert.deepEqual(
    JSON.parse(JSON.stringify(vm.runInContext('cycleCloseDrafts.get("active-cycle-42")', run))),
    { partial_quantity: '3' },
    'closing the form accordion must discard only its fields and preserve another form draft',
  );
  render([closeCycle]);
  const refreshedControls = inputs();
  assert.equal(
    refreshedControls.find(node => node.id === 'cost-active-cycle-42').value,
    '1234',
    'the read-only cost continues to come from the confirmed ledger',
  );
  assert.equal(byClass(root, 'cycle-close-forecast-hint'), null);
  assert.equal(refreshedControls.find(node => node.id === 'actual-active-cycle-42').value, '');
});

test('Ledger accordion updates ARIA and panel visibility through forced rerenders', () => {
  const closeCycle = confirmedCycle({
    phase: 'SELL',
    filled_quantity: 2,
    sell_quantity: 2,
    sold_quantity: 0,
  });
  vm.runInContext('cycleAccordionState.set("active-cycle-42", "close")', run);
  document.activeElement = null;
  render([closeCycle]);

  const findCloseAccordion = () => {
    const visit = node => {
      if (
        node.className.split(' ').includes('cycle-accordion') &&
        node.children[0]?.tagName === 'BUTTON' &&
        node.children[0].textContent === 'ⓘ Zamknięcie cyklu / nota'
      ) return node;
      for (const child of node.children) {
        const found = visit(child);
        if (found) return found;
      }
      return null;
    };
    return visit(root);
  };

  const expandedAccordion = findCloseAccordion();
  assert.ok(expandedAccordion, 'expanded close accordion must exist');
  const expandedToggle = expandedAccordion.children[0];
  assert.equal(expandedToggle['aria-expanded'], 'true');
  assert.equal(expandedAccordion.children[1].hidden, false);

  expandedToggle.dispatchEvent('click');

  const collapsedAccordion = findCloseAccordion();
  assert.ok(collapsedAccordion, 'the accordion must rerender during the click handler');
  const collapsedToggle = collapsedAccordion.children[0];
  assert.notStrictEqual(collapsedToggle, expandedToggle, 'the accordion must be rebuilt');
  assert.equal(collapsedToggle['aria-expanded'], 'false', 'aria-expanded must update in the same click');
  assert.equal(collapsedAccordion.children[1].hidden, true, 'the accordion panel must hide in the same click');

  const renderedCard = root.children[0];
  render([closeCycle], { force: false });
  assert.notStrictEqual(root.children[0], renderedCard, 'without active focus, background rendering may proceed');
  const polledAccordion = findCloseAccordion();
  assert.equal(polledAccordion.children[0]['aria-expanded'], 'false');
  assert.equal(polledAccordion.children[1].hidden, true);

  polledAccordion.children[0].dispatchEvent('click');
  const reopenedAccordion = findCloseAccordion();
  assert.ok(reopenedAccordion);
  assert.equal(reopenedAccordion.children[0]['aria-expanded'], 'true');
  assert.equal(reopenedAccordion.children[1].hidden, false);
});

test('fleet filtering, freshness and refresh controls expose their behavioral states', async () => {
  const fleetStart = script.indexOf('  let opportunityStrategy="all";');
  const fleetEnd = script.indexOf('\n  function renderOpportunityFilters()', fleetStart);
  assert.notEqual(fleetStart, -1, 'fleet UI state must exist');
  assert.notEqual(fleetEnd, -1, 'fleet renderer boundaries must exist');

  const fleetRoot = new Element('div');
  const accountFilterRoot = new Element('div');
  const freshnessRoot = new Element('span');
  const refreshRoot = new Element('button');
  let currentTime = Date.parse('2026-12-01T10:00:00Z');
  class ClockDate extends Date {
    static now() { return currentTime; }
  }
  const roots = new Map([
    ['#fleetBar', fleetRoot],
    ['#opportunityAccountFilter', accountFilterRoot],
    ['#dataFreshness', freshnessRoot],
    ['#refreshBtn', refreshRoot],
  ]);
  const ledgerSelections = [];
  const uiContext = vm.createContext({
    $: selector => roots.get(selector) || null,
    document: { createElement: tag => new Element(tag) },
    renderCycles: () => ledgerSelections.push(vm.runInContext('selectedFleetAccount', uiContext)),
    Date: ClockDate,
    accountDisplayName: accountId => ({
      main: 'Konto 1 · główne',
      alt1: 'Konto 2 · alt1',
      alt2: 'Konto 3 · alt2',
    })[accountId] || String(accountId),
    fmt: value => String(value ?? 'n/d'),
    add: (parent, tag, className, value) => {
      const element = new Element(tag);
      element.className = className || '';
      if (value !== undefined) element.textContent = String(value);
      parent.append(element);
      return element;
    },
  });
  vm.runInContext(
    script.slice(formattingStart, formattingEnd) + '\n' + script.slice(fleetStart, fleetEnd),
    uiContext,
    { filename: 'tools/helm.html' },
  );
  uiContext.accounts = [
    {
      account_id: 'main',
      label: 'Konto 1 — Premium',
      occupied_slots: 1,
      max_slots: 6,
      budget_gp: '1000',
      free_budget_gp: '750',
      free_budget_label: '750 GP',
    },
    {
      account_id: 'alt1',
      label: 'Konto 2 — Alt 1',
      occupied_slots: 0,
      max_slots: 3,
      budget_gp: '500',
      free_budget_gp: '500',
      free_budget_label: '500 GP',
    },
    {
      account_id: 'alt2',
      label: 'Konto 3 — Alt 2',
      occupied_slots: 0,
      max_slots: 3,
      budget_gp: '250',
      free_budget_gp: '250',
      free_budget_label: '250 GP',
    },
  ];

  vm.runInContext('renderFleetHeader(accounts)', uiContext);
  assert.equal(fleetRoot.children.length, 3, 'all three fleet accounts must render as interactive pills');
  const fleetButton = accountId => fleetRoot.children.find(button => button.dataset.accountId === accountId);
  assert.ok(fleetButton('main') && fleetButton('alt1') && fleetButton('alt2'));
  assert.equal(fleetButton('main')['aria-pressed'], 'false');
  await fleetButton('main').dispatchEvent('click');
  assert.equal(vm.runInContext('selectedFleetAccount', uiContext), 'main');
  assert.equal(ledgerSelections.at(-1), 'main', 'the main account button must apply its selection to the Ledger');
  assert.equal(fleetButton('main')['aria-pressed'], 'true');
  assert.equal(accountFilterRoot.hidden, false);
  assert.equal(accountFilterRoot.children[0].textContent, 'Filtr: Konto 1 · główne ✕');

  await fleetButton('alt1').dispatchEvent('click');
  assert.equal(vm.runInContext('selectedFleetAccount', uiContext), 'alt1');
  assert.equal(ledgerSelections.at(-1), 'alt1');
  await fleetButton('alt2').dispatchEvent('click');
  assert.equal(vm.runInContext('selectedFleetAccount', uiContext), 'alt2');
  assert.equal(ledgerSelections.at(-1), 'alt2');

  await accountFilterRoot.children[0].dispatchEvent('click');
  assert.equal(vm.runInContext('selectedFleetAccount', uiContext), null);
  assert.equal(ledgerSelections.at(-1), null, 'clearing the opportunities chip must clear the Ledger filter too');
  assert.equal(accountFilterRoot.hidden, true, 'clearing the chip must remove the account filter');

  vm.runInContext('renderFreshness("2026-12-01T09:45:00Z")', uiContext);
  assert.equal(freshnessRoot.textContent, 'Dane sprzed 15 min');
  assert.equal(freshnessRoot.className, 'pill freshness fresh');
  currentTime = Date.parse('2026-12-01T10:00:00Z');
  vm.runInContext('renderFreshness("2026-12-01T09:00:00Z")', uiContext);
  assert.equal(freshnessRoot.className, 'pill freshness aging');
  vm.runInContext('renderFreshness("2026-12-01T07:00:00Z")', uiContext);
  assert.equal(freshnessRoot.className, 'pill freshness stale');
  vm.runInContext('renderFreshness("not-a-date")', uiContext);
  assert.equal(freshnessRoot.textContent, 'Dane: n/d');
  vm.runInContext('renderFreshness(null)', uiContext);
  assert.equal(freshnessRoot.className, 'pill freshness');

  vm.runInContext('renderRefreshButton({state:"running"})', uiContext);
  assert.equal(refreshRoot.disabled, true);
  assert.equal(refreshRoot.textContent, 'Skan w toku…');
  vm.runInContext('renderRefreshButton({state:"idle",retry_after_seconds:3})', uiContext);
  assert.equal(refreshRoot.disabled, true);
  assert.equal(refreshRoot.textContent, 'Odśwież dane · 3 s');
  vm.runInContext('renderRefreshButton({state:"completed",retry_after_seconds:0})', uiContext);
  assert.equal(refreshRoot.disabled, false);
  assert.equal(refreshRoot.textContent, 'Odśwież dane');
});

test('partial BUY action verifies POST contract and keeps drafts after HTTP 409, 422 and 500', async () => {
  const partialCycle = { ...cycle, quantity: 3, filled_quantity: 0 };
  for (const status of [409, 422, 500]) {
    document.activeElement = null;
    context.selectedFleetAccount = null;
    context.cycleAccordionState.clear();
    render([partialCycle], { force: true });
    const findPartialAccordion = () => {
      let found = null;
      const visit = node => {
        if (
          node.className === 'cycle-accordion' &&
          node.children[0]?.textContent === '+ Zarejestruj BUY'
        ) found = node;
        for (const child of node.children) visit(child);
      };
      visit(root);
      return found;
    };
    const partialAccordion = findPartialAccordion();
    assert.ok(partialAccordion);
    assert.equal(partialAccordion.children[1].hidden, true);
    await partialAccordion.children[0].dispatchEvent('click');
    assert.equal(findPartialAccordion().children[1].hidden, false, 'the BUY action must open its form');
    let controls = inputs();
    const quantity = controls.find(node => node.id === 'partial-qty-active-cycle-42');
    const cost = controls.find(node => node.id === 'partial-cost-active-cycle-42');
    const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj BUY');
    assert.ok(quantity && cost && save);
    quantity.value = '2';
    quantity.dispatchEvent('input');
    cost.value = '42,50';
    cost.dispatchEvent('input');

    const requestCount = requests.length;
    failureStatus = status;
    await save.dispatchEvent('click');
    assert.equal(requests.length, requestCount + 1);
    const request = requests.at(-1);
    assert.equal(request.path, '/api/cycles/active-cycle-42/partial-fill');
    assert.equal(request.options.method, 'POST');
    assert.deepEqual(JSON.parse(request.options.body), {
      quantity: 2,
      total_cost_gp: '42.50',
    });
    assert.equal(toasts.at(-1).message, 'backend detail for status ' + status);
    assert.equal(toasts.at(-1).type, 'error');

    failureStatus = 0;
    document.activeElement = null;
    render([partialCycle], { force: true });
    controls = inputs();
    assert.equal(controls.find(node => node.id === 'partial-qty-active-cycle-42').value, '2');
    assert.equal(controls.find(node => node.id === 'partial-cost-active-cycle-42').value, '42,50');
  }
});

test('BUY phase records a real SELL directly and retains the idempotency key after HTTP errors', async () => {
  const filledCycle = confirmedCycle({
    phase: 'BUY',
    quantity: 2,
    filled_quantity: 1,
    available_output_qty: 1,
  });
  document.activeElement = null;
  context.selectedFleetAccount = null;
  context.cycleAccordionState.clear();
  render([filledCycle], { force: true });
  let controls = inputs();
  const quantity = controls.find(node => node.id === 'partial-sell-qty-active-cycle-42');
  const revenue = controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42');
  const save = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj SELL');
  assert.ok(quantity && revenue && save);
  assert.equal(quantity.value, '');
  quantity.value = '1';
  quantity.dispatchEvent('input');
  revenue.value = '155,75';
  revenue.dispatchEvent('input');
  const requestCount = requests.length;
  const previousLoadCount = loadCalls;
  await save.dispatchEvent('click');
  assert.equal(requests.length, requestCount + 1);
  assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/record-sale');
  assert.deepEqual(JSON.parse(requests.at(-1).options.body), {
    quantity: 1,
    total_revenue_gp: '155.75',
    idempotency_key: 'test-reconcile-key',
  });
  assert.equal(loadCalls, previousLoadCount + 1);

  for (const status of [409, 422, 500]) {
    document.activeElement = null;
    context.selectedFleetAccount = null;
    context.cycleAccordionState.clear();
    render([filledCycle], { force: true });
    controls = inputs();
    const retryQuantity = controls.find(node => node.id === 'partial-sell-qty-active-cycle-42');
    const retryRevenue = controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42');
    const retry = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zarejestruj SELL');
    assert.ok(retryQuantity && retryRevenue && retry);
    retryQuantity.value = '1';
    retryQuantity.dispatchEvent('input');
    retryRevenue.value = '155,75';
    retryRevenue.dispatchEvent('input');
    failureStatus = status;
    const before = requests.length;
    await retry.dispatchEvent('click');
    assert.equal(requests.length, before + 1);
    assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/record-sale');
    assert.equal(JSON.parse(requests.at(-1).options.body).idempotency_key, 'test-reconcile-key');
    assert.equal(toasts.at(-1).message, 'backend detail for status ' + status);
    assert.equal(toasts.at(-1).type, 'error');
    failureStatus = 0;
    document.activeElement = null;
    render([filledCycle], { force: true });
    controls = inputs();
    assert.equal(controls.find(node => node.id === 'partial-sell-qty-active-cycle-42').value, '1');
    assert.equal(controls.find(node => node.id === 'partial-sell-revenue-active-cycle-42').value, '155,75');
  }
});

test('SELL phase keeps the advanced manual close form available for exceptional cases', async () => {
  const sellingCycle = confirmedCycle({
    phase: 'SELL',
    filled_quantity: 2,
    sell_quantity: 2,
    sold_quantity: 0,
  });
  document.activeElement = null;
  context.selectedFleetAccount = null;
  render([sellingCycle], { force: true });
  const initialRequestCount = requests.length;
  const findCloseAccordion = () => {
    let found = null;
    const visit = node => {
      if (
        node.className === 'cycle-accordion' &&
        node.children[0]?.textContent === 'ⓘ Zamknięcie cyklu / nota'
      ) found = node;
      for (const child of node.children) visit(child);
    };
    visit(root);
    return found;
  };
  let closeAccordion = findCloseAccordion();
  assert.ok(closeAccordion);
  assert.ok(closeAccordion.children[1], 'the advanced close form remains in the DOM');

  for (const status of [409, 422, 500]) {
    document.activeElement = null;
    render([sellingCycle], { force: true });
    let controls = inputs();
    const cost = controls.find(node => node.id === 'cost-active-cycle-42');
    const received = controls.find(node => node.id === 'actual-active-cycle-42');
    const close = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl');
    const closeStatus = controls.find(node => node.tagName === 'SELECT');
    assert.ok(cost && received && close && closeStatus);
    assert.equal(cost.value, '1234', 'the close form uses the confirmed ledger cost');
    assert.equal(cost.readOnly, true, 'the confirmed BUY cost must remain read-only');
    closeStatus.value = 'FULL';
    closeStatus.dispatchEvent('change');
    received.value = '11223,75';
    received.dispatchEvent('input');

    const requestCount = requests.length;
    failureStatus = status;
    await close.dispatchEvent('click');
    assert.equal(requests.length, requestCount + 1);
    const request = requests.at(-1);
    assert.equal(request.path, '/api/cycles/active-cycle-42/close');
    assert.equal(request.options.method, 'POST');
    assert.deepEqual(JSON.parse(request.options.body), {
      actual_received_net_gp: '11223.75',
      actual_cost_gp: '1234',
      status: 'FULL',
      sold_quantity: null,
    });
    assert.equal(toasts.at(-1).message, 'backend detail for status ' + status);
    assert.equal(toasts.at(-1).type, 'error');

    failureStatus = 0;
    document.activeElement = null;
    render([sellingCycle], { force: true });
    controls = inputs();
    const restoredCost = controls.find(node => node.id === 'cost-active-cycle-42');
    assert.equal(restoredCost.value, '1234', 'the confirmed BUY cost must not become an editable draft');
    assert.equal(restoredCost.readOnly, true);
    assert.equal(controls.find(node => node.id === 'actual-active-cycle-42').value, '11223,75');
  }
});


test('active cycle age warnings use started_at and never change the cycle state', () => {
  const cases = [
    { hours: 12, message: null },
    { hours: 24, message: /ponad 24 godziny/ },
    { hours: 48, message: /ponad 48 godzin/ },
    { hours: 168, message: /ponad 7 dni/ },
  ];
  for (const item of cases) {
    const requestCount = requests.length;
    const startedAt = new Date(Date.now() - item.hours * 60 * 60 * 1000 - 1000).toISOString();
    render([{ ...cycle, started_at: startedAt, phase_changed_at: new Date().toISOString() }]);
    const warning = byClass(root, 'cycle-age-warning');
    if (item.message === null) {
      assert.equal(warning, null);
    } else {
      assert.ok(warning, 'long-running cycles must display an informational warning');
      assert.match(warning.textContent, item.message);
    }
    assert.equal(requests.length, requestCount, 'age rendering must not call a mutation endpoint');
  }
});

test('manual skip requires confirmation and calls the explicit skip endpoint', async () => {
  const skipCycle = confirmedCycle({
    started_at: new Date(Date.now() - 9 * 86400000).toISOString(),
  });
  render([skipCycle]);
  let skipButton = inputs().find(node => node.tagName === 'BUTTON' && node.textContent === 'Pomiń cykl');
  assert.ok(skipButton);
  const promptCount = confirmationPrompts.length;
  const requestCountBeforeSkip = requests.length;
  confirmationResult = false;
  await skipButton.dispatchEvent('click');
  assert.equal(confirmationPrompts.length, promptCount + 1);
  assert.equal(requests.length, requestCountBeforeSkip, 'cancelled confirmation must not issue a request');

  confirmationResult = true;
  const previousLoadCount = loadCalls;
  await skipButton.dispatchEvent('click');
  assert.equal(requests.length, requestCountBeforeSkip + 1);
  assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/skip');
  assert.equal(requests.at(-1).options.method, 'POST');
  assert.equal(Object.hasOwn(requests.at(-1).options, 'body'), false);
  assert.equal(loadCalls, previousLoadCount + 1);
  assert.match(toasts.at(-1).message, /ręcznie pominięty/i);

  for (const status of [409, 500]) {
    failureStatus = status;
    render([skipCycle], { force: true });
    skipButton = inputs().find(node => node.tagName === 'BUTTON' && node.textContent === 'Pomiń cykl');
    assert.ok(skipButton);
    const requestCount = requests.length;
    await skipButton.dispatchEvent('click');
    assert.equal(requests.length, requestCount + 1);
    assert.equal(requests.at(-1).path, '/api/cycles/active-cycle-42/skip');
    assert.equal(
      toasts.at(-1).message,
      status === 409
        ? 'Cykl został już zamknięty lub pominięty. Odśwież Ledger.'
        : 'backend detail for status ' + status,
    );
    assert.equal(toasts.at(-1).type, 'error');
    assert.equal(skipButton.disabled, false);
  }
  failureStatus = 0;
  confirmationResult = true;
});

test('shared fleet account selection filters Ledger cycles and clears back to all accounts', async () => {
  const ledgerFilterRoot = new Element('div');
  const roots = new Map([
    ['#cycleList', root],
    ['#ledgerAccountFilter', ledgerFilterRoot],
  ]);
  context.$ = selector => roots.get(selector) || null;
  context.ACCOUNT_LABELS = {
    main: 'Konto 1 · główne',
    alt1: 'Konto 2 · alt1',
    alt2: 'Konto 3 · alt2',
  };
  document.activeElement = null;
  vm.runInContext(
    'var selectedFleetAccount=null; var renderedLedgerFilterAccount; ' +
    'var applyFleetAccountFilter=accountId=>{selectedFleetAccount=accountId;renderCycles(latestCyclesData,{force:true});};',
    run,
  );

  const mainCycle = { ...cycle, cycle_id: 'main-cycle', item_name: 'Main-only item', account_id: 'main' };
  const altCycle = { ...cycle, cycle_id: 'alt-cycle', item_name: 'Alt-only item', account_id: 'alt1' };
  const alt2Cycle = { ...cycle, cycle_id: 'alt2-cycle', item_name: 'Alt2-only item', account_id: 'alt2' };
  const cycles = [mainCycle, altCycle, alt2Cycle];
  const textTree = node => [node.textContent, ...node.children.flatMap(textTree)].join(' ');

  vm.runInContext('selectedFleetAccount="main"', run);
  render(cycles, { force: true });
  assert.equal(ledgerFilterRoot.hidden, false);
  assert.equal(ledgerFilterRoot.children[0].textContent, 'Filtr: Konto 1 · główne ✕');
  assert.equal(root.children.length, 1, 'the Ledger must show only cycles belonging to the selected account');
  assert.match(textTree(root), /Main-only item/);
  assert.doesNotMatch(textTree(root), /Alt-only item/);

  vm.runInContext('selectedFleetAccount="alt1"', run);
  render(cycles, { force: true });
  assert.equal(ledgerFilterRoot.children[0].textContent, 'Filtr: Konto 2 · alt1 ✕');
  assert.equal(root.children.length, 1);
  assert.match(textTree(root), /Alt-only item/);
  assert.doesNotMatch(textTree(root), /Main-only item/);

  vm.runInContext('selectedFleetAccount="alt2"', run);
  render(cycles, { force: true });
  assert.equal(ledgerFilterRoot.children[0].textContent, 'Filtr: Konto 3 · alt2 ✕');
  assert.equal(root.children.length, 1);
  assert.match(textTree(root), /Alt2-only item/);
  assert.doesNotMatch(textTree(root), /Alt-only item/);

  await ledgerFilterRoot.children[0].dispatchEvent('click');
  assert.equal(vm.runInContext('selectedFleetAccount', run), null, 'clearing the Ledger chip must clear the shared account selection');
  assert.equal(ledgerFilterRoot.hidden, true);
  assert.equal(root.children.length, 3, 'clearing the shared filter must restore all Ledger cycles');
});

test('selected fleet account does not block opportunity polling, while active edits still do', () => {
  const guardStart = script.indexOf('  function shouldPreserveOpportunityDom(root) {');
  const guardEnd = script.indexOf('\n  function renderOpportunities', guardStart);
  assert.notEqual(guardStart, -1, 'opportunity polling guard must exist');
  assert.notEqual(guardEnd, -1, 'opportunity polling guard boundary must exist');
  const opportunitySection = new Element('section');
  const previewRoot = { querySelector: () => null };
  const guardContext = vm.createContext({
    $: selector => selector === '#opportunities' ? opportunitySection : null,
    document: { activeElement: null },
    opportunityDirtyKeys: new Set(),
    selectedFleetAccount: 'main',
  });
  vm.runInContext(script.slice(guardStart, guardEnd), guardContext);
  guardContext.previewRoot = previewRoot;
  assert.equal(
    vm.runInContext('shouldPreserveOpportunityDom(previewRoot)', guardContext),
    false,
    'an account selection alone must not freeze background data refresh',
  );

  const focusedControl = new Element('button');
  opportunitySection.append(focusedControl);
  guardContext.document.activeElement = focusedControl;
  assert.equal(
    vm.runInContext('shouldPreserveOpportunityDom(previewRoot)', guardContext),
    true,
    'active interaction must still preserve the opportunity DOM',
  );
  guardContext.document.activeElement = null;
  guardContext.opportunityDirtyKeys.add('main:item:quantity');
  assert.equal(
    vm.runInContext('shouldPreserveOpportunityDom(previewRoot)', guardContext),
    true,
    'dirty sizing drafts must still preserve the opportunity DOM',
  );
});

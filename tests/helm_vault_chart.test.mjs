import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import test from 'node:test';
import './helm_ledger_polling.test.mjs';

const html = await readFile(new URL('../tools/helm.html', import.meta.url), 'utf8');
const scriptStart = html.indexOf('<script>');
const scriptEnd = html.indexOf('</script>', scriptStart);
assert.notEqual(scriptStart, -1, 'HELM page must contain an inline script');
assert.notEqual(scriptEnd, -1, 'HELM page inline script must be closed');
const script = html.slice(scriptStart + '<script>'.length, scriptEnd);

function extractBetween(startMarker, endMarker) {
  const start = script.indexOf(startMarker);
  assert.notEqual(start, -1, 'Missing HELM source marker: ' + startMarker);
  const end = script.indexOf(endMarker, start);
  assert.notEqual(end, -1, 'Missing HELM source marker: ' + endMarker);
  return script.slice(start, end);
}

class TestElement {
  constructor(tagName) {
    this.tagName = tagName.toUpperCase();
    this.children = [];
    this.attributes = new Map();
    this.style = {};
    this.className = '';
    this.textContent = '';
    this.listeners = new Map();
    this.value = '';
    this.checked = false;
    this.disabled = false;
  }

  append(...nodes) {
    this.children.push(...nodes);
  }

  replaceChildren(...nodes) {
    this.children = [...nodes];
  }

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }

  addEventListener(type, callback) {
    this.listeners.set(type, callback);
  }

  dispatchEvent(type, event = {}) {
    const listener = this.listeners.get(type);
    return listener?.({ ...event, target: event.target ?? this });
  }
}

function createDomElement(tagName) {
  if (typeof tagName !== 'string' || !/^[A-Za-z][A-Za-z0-9._:-]*$/.test(tagName)) {
    throw new DOMException('Invalid element name: ' + tagName, 'InvalidCharacterError');
  }
  return new TestElement(tagName);
}

const root = new TestElement('div');
const document = {
  createElement: createDomElement,
  createElementNS(_namespace, qualifiedName) {
    return createDomElement(qualifiedName);
  },
  createTextNode(value) {
    return { nodeType: 3, textContent: String(value) };
  },
};

const payload = {
  kpi: {
    total_net_profit_gp: '50', total_cost_gp: '100', total_revenue_gp: '150',
    weighted_roi_pct: '50', avg_gp_per_slot_hour: '25', avg_cycle_hours: '2',
    closed_count: 2, win_rate_pct: '100', forecast_accuracy_pct: '125',
  },
  operational_counts: { open_count: 1, skipped_count: 0 },
  daily_series: [
    { date: '2026-11-20', daily_net_gp: '20', cumulative_net_gp: '20', cumulative_expected_gp: '16' },
    { date: '2026-11-21', daily_net_gp: '30', cumulative_net_gp: '50', cumulative_expected_gp: '40' },
  ],
  by_source: {
    CRAFTING: { cycles_count: 1, net_profit_gp: '30', weighted_roi_pct: '30', avg_gp_per_slot_hour: '15' },
    FLIPPER: { cycles_count: 1, net_profit_gp: '20', weighted_roi_pct: '20', avg_gp_per_slot_hour: '10' },
  },
  by_account: [
    {
      account_id: 'main', label: 'Konto 1 — Premium',
      net_profit_gp: '100', cycles_count: 4, avg_gp_per_slot_hour: '25',
    },
    {
      account_id: 'alt1', label: 'Konto 2 — Free',
      net_profit_gp: '60', cycles_count: 3, avg_gp_per_slot_hour: '15',
    },
    {
      account_id: 'alt2', label: 'Konto 3 — Free',
      net_profit_gp: '45', cycles_count: 2, avg_gp_per_slot_hour: '15',
    },
    {
      account_id: 'alt2', label: 'Konto 3 — Free',
      net_profit_gp: '30', cycles_count: 1, avg_gp_per_slot_hour: '9',
    },
  ],
  top_items: [],
};

test('renderVault renders charts and exactly three unique account cards from duplicated API rows', () => {
  assert.ok(payload.daily_series.length > 0, 'fixture must contain daily_series');
  const source = [
    extractBetween('  const fmt = value => {', '  const add = (parent, tag, cls, value) => {'),
    extractBetween('  const add = (parent, tag, cls, value) => {', '  const kv = (parent, key, value) => {'),
    extractBetween('  const kv = (parent, key, value) => {', '  const setState ='),
    extractBetween('  const svgNamespace=', '  function svgElement('),
    extractBetween('  function svgElement(parent,name,attributes={},value) {', '  function renderVaultFilters()'),
    extractBetween('  function vaultSvgFrame(title,description) {', '  function renderCumulativeChart(series) {'),
    extractBetween('  function renderCumulativeChart(series) {', '  function renderDailyChart(series) {'),
    extractBetween('  function renderDailyChart(series) {', '  function renderVault(data) {'),
    extractBetween('  function renderVault(data) {', '  async function loadVault() {'),
    'renderVault(payload);',
  ].join('\n\n');

  vm.runInNewContext(source, {
    document,
    payload,
    $: selector => selector === '#vaultContent' ? root : null,
  }, { filename: 'tools/helm.html' });

  const chartCards = root.children.filter(
    node => node.tagName === 'ARTICLE' && node.className.split(/\s+/).includes('vault-chart-card'),
  );
  assert.equal(chartCards.length, 2, 'both cumulative and daily charts should render');

  const cumulativeSvg = chartCards[0].children.find(node => node.tagName === 'SVG');
  assert.ok(cumulativeSvg, 'cumulative SVG should be attached to the vault');
  assert.equal(cumulativeSvg.children.filter(node => node.tagName === 'PATH').length, 2);

  const legend = chartCards[0].children.find(node => node.className === 'vault-legend');
  assert.ok(legend, 'cumulative chart legend should render');
  const forecastIcon = legend.children[1].children.find(node => node.tagName === 'I');
  assert.ok(forecastIcon, 'forecast legend marker should be an <i> element');
  assert.equal(forecastIcon.className, 'expected');

  const accountTitleIndex = root.children.findIndex(
    node => node.tagName === 'H2' && node.textContent === 'Konta 1–3',
  );
  assert.notEqual(accountTitleIndex, -1, 'the account section title should render');
  const accountGrid = root.children[accountTitleIndex + 1];
  assert.equal(accountGrid.className, 'grid');
  assert.equal(accountGrid.children.length, 3, 'the account section must contain exactly three cards');

  const accountCards = accountGrid.children;
  assert.deepEqual(
    accountCards.map(card => card.children[0].textContent),
    ['Konto 1 — Premium', 'Konto 2 — Free', 'Konto 3 — Free'],
  );
  assert.deepEqual(
    accountCards.map(card => findByClass(card, 'vault-rate')[0].textContent),
    ['25,00', '15,00', '9,00'],
    'each account card must retain its own API GP / slot-hour value; the final alt2 row is authoritative',
  );
});


function findByClass(root, className) {
  const matches = [];
  const visit = node => {
    if (node.className?.split(/\s+/).includes(className)) matches.push(node);
    for (const child of node.children || []) visit(child);
  };
  visit(root);
  return matches;
}

function findByTag(root, tagName) {
  const matches = [];
  const visit = node => {
    if (node.tagName === tagName.toUpperCase()) matches.push(node);
    for (const child of node.children || []) visit(child);
  };
  visit(root);
  return matches;
}

test('renderOpportunities keeps one shared card, routes account actions and hides zero-volume offers by default', async () => {
  const opportunityRoot = new TestElement('div');
  const filterRoot = new TestElement('div');
  const hideZeroVolumeToggle = new TestElement('input');
  hideZeroVolumeToggle.checked = true;
  const opportunityDocument = {
    createElement: createDomElement,
    querySelector(selector) {
      assert.equal(selector, '[data-tab="ledger"]');
      return { click() { ledgerClicks += 1; } };
    },
  };
  const roots = new Map([
    ['#opportunityList', opportunityRoot],
    ['#opportunityFilters', filterRoot],
    ['#hideZeroVolume', hideZeroVolumeToggle],
  ]);
  const requests = [];
  const alerts = [];
  let loadCalls = 0;
  let ledgerClicks = 0;

  const sizing = (overrides = {}) => ({
    profitable: false,
    sizable: true,
    optimal_qty: 0,
    max_qty: 0,
    optimal_invested_gp: '0',
    optimal_net_profit_gp: '0',
    quantity_kind: 'units',
    free_slots: 3,
    ...overrides,
  });
  const accounts = [
    { account_id: 'main', label: 'Konto 1 — Premium', free_slots: 4 },
    { account_id: 'alt1', label: 'Konto 2 — Free', free_slots: 3 },
    { account_id: 'alt2', label: 'Konto 3 — Free', free_slots: 3 },
  ];
  const payload = {
    accounts,
    opportunities: [
      {
        opportunity_id: 'flipper:profitable',
        scanner: 'flipper',
        captured_at: '2026-11-21T10:00:00+00:00',
        item_id: 7,
        name: 'Test commodity',
        sizing: {
          main: sizing({
            profitable: true, optimal_qty: 5, max_qty: 8,
            optimal_invested_gp: '100', optimal_net_profit_gp: '20',
            buy_unit_price_gp: '20', sell_unit_price_gp: '25', free_slots: 4,
          }),
          alt1: sizing({
            profitable: true, optimal_qty: 2, max_qty: 5,
            optimal_invested_gp: '40', optimal_net_profit_gp: '12', free_slots: 3,
          }),
          alt2: sizing({ free_slots: 3 }),
        },
      },
      {
        opportunity_id: 'flipper:zero',
        scanner: 'flipper',
        captured_at: '2026-11-21T10:01:00+00:00',
        item_id: 8,
        name: 'After-tax zero',
        sizing: {
          main: sizing({ max_qty: 4, free_slots: 4 }),
          alt1: sizing({ max_qty: 2, free_slots: 3 }),
          alt2: sizing({ max_qty: 3, free_slots: 3 }),
        },
      },
    ],
  };

  const source = [
    extractBetween('  const esc = value =>', '  const setState ='),
    extractBetween('  let opportunityStrategy="all";', '\n  function renderCycles(cycles)'),
    'renderOpportunityFilters(); renderOpportunities(payload);',
  ].join('\n\n');

  const vmContext = {
    document: opportunityDocument,
    payload,
    $: selector => roots.get(selector),
    api: async (path, options) => {
      requests.push({ path, options });
      return {};
    },
    load: async () => { loadCalls += 1; },
    alert: message => alerts.push(message),
  };
  vm.runInNewContext(source, vmContext, { filename: 'tools/helm.html' });

  assert.equal(hideZeroVolumeToggle.checked, true, 'zero-volume hiding should be enabled by default');
  const cardsByDefault = findByClass(opportunityRoot, 'card');
  assert.equal(cardsByDefault.length, 1, 'zero-volume Flipper offers should be hidden by default');
  assert.equal(findByClass(cardsByDefault[0], 'opportunity-summary').length, 1);
  assert.equal(findByClass(cardsByDefault[0], 'opportunity-controls').length, 1);
  const summaryValues = findByClass(cardsByDefault[0], 'opportunity-metric');
  assert.equal(summaryValues.length, 5, 'Flipper cards should add two unit-price metrics');
  assert.deepEqual(
    summaryValues.slice(3).map(metric => metric.children.map(child => child.textContent)),
    [['Kupuj (BID):', '20,00 GP'], ['Sprzedawaj (ASK):', '25,00 GP']],
  );

  const controls = findByClass(cardsByDefault[0], 'opportunity-controls')[0];
  const inputs = findByTag(controls, 'INPUT');
  assert.equal(inputs.length, 2, 'one shared quantity input and one shared slots input');
  assert.equal(inputs[0].value, '5', 'quantity should default to the best account optimum');
  assert.equal(inputs[1].value, '1', 'slot count should default to one');

  inputs[0].value = '3';
  inputs[1].value = '2';
  inputs[0].dispatchEvent('input');
  inputs[1].dispatchEvent('input');
  hideZeroVolumeToggle.checked = false;
  hideZeroVolumeToggle.dispatchEvent('change');

  const cardsWithZeroVolume = findByClass(opportunityRoot, 'card');
  assert.equal(cardsWithZeroVolume.length, 2, 'turning off the hide filter should reveal zero-volume offers');
  const refreshedInputs = findByTag(
    findByClass(cardsWithZeroVolume[0], 'opportunity-controls')[0],
    'INPUT',
  );
  assert.equal(refreshedInputs[0].value, '3', 'quantity should survive a card re-render');
  assert.equal(refreshedInputs[1].value, '2', 'slot count should survive a card re-render');

  const activeButtons = findByClass(cardsWithZeroVolume[0], 'account-action');
  assert.deepEqual(activeButtons.map(button => button.textContent), [
    'Konto 1 (4)', 'Konto 2 (3)', 'Konto 3 (3)',
  ]);
  assert.equal(activeButtons.length, 3);
  assert.equal(activeButtons[0].disabled, false);
  assert.equal(activeButtons[1].disabled, false);
  assert.equal(activeButtons[2].disabled, true, 'account without positive C-lite sizing should be disabled');

  const zeroCard = cardsWithZeroVolume[1];
  const zeroButtons = findByClass(zeroCard, 'account-action');
  assert.equal(zeroButtons.length, 3);
  assert.ok(zeroButtons.every(button => button.disabled), 'all account actions should be disabled at zero volume');
  const statusMessages = findByClass(zeroCard, 'opportunity-status');
  assert.equal(statusMessages.length, 1, 'one card-level status message should replace per-account messages');
  assert.match(statusMessages[0].textContent, /Brak dodatniego wolumenu po podatku/);

  await activeButtons[1].dispatchEvent('click');
  assert.equal(requests.length, 1);
  assert.equal(requests[0].path, '/api/cycles');
  assert.deepEqual(JSON.parse(requests[0].options.body), {
    opportunity_id: 'flipper:profitable',
    account_id: 'alt1',
    quantity: 3,
    reserved_slots: 2,
  });
  assert.equal(loadCalls, 1, 'slot state should refresh after a successful account action');
  assert.equal(ledgerClicks, 1, 'successful reservation should open the ledger');
  assert.deepEqual(alerts, []);

  const renderOpportunities = vm.runInNewContext('renderOpportunities', vmContext);
  renderOpportunities({
    accounts,
    opportunities: [{
      opportunity_id: 'crafting:unchanged',
      scanner: 'crafting',
      captured_at: '2026-11-21T10:02:00+00:00',
      recipe_id: 'fixture-recipe',
      name: 'Crafting fixture',
      sizing: {
        main: sizing({
          profitable: true, optimal_qty: 2, max_qty: 3,
          quantity_kind: 'crafts',
          optimal_invested_gp: '60', optimal_net_profit_gp: '20', free_slots: 4,
        }),
      },
    }],
  });
  const craftingCard = findByClass(opportunityRoot, 'card')[0];
  assert.equal(
    findByClass(craftingCard, 'opportunity-metric').length,
    3,
    'Crafting cards must retain the existing three summary metrics',
  );
});


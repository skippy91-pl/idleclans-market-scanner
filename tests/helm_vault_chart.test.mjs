import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import test from 'node:test';
import './helm_ledger_polling.test.mjs';
import './helm_systemd_status.test.mjs';
import './helm_navigation.test.mjs';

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
    this._textContent = '';
    this.listeners = new Map();
    this.listenerOptions = new Map();
    this.value = '';
    this.checked = false;
    this.disabled = false;
  }

  get textContent() {
    return this._textContent + this.children.map(node => String(node.textContent ?? '')).join('');
  }

  set textContent(value) {
    this._textContent = String(value);
    this.children = [];
  }

  append(...nodes) {
    if (this._textContent) {
      this.children.unshift({ textContent: this._textContent });
      this._textContent = '';
    }
    this.children.push(...nodes);
  }

  replaceChildren(...nodes) {
    this._textContent = '';
    this.children = [...nodes];
  }

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  removeAttribute(name) { this.attributes.delete(name); }

  addEventListener(type, callback, options) {
    this.listeners.set(type, callback);
    this.listenerOptions.set(type, options);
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
    total_net_proceeds_gp: '150', costed_net_proceeds_gp: '150', uncosted_net_proceeds_gp: '0',
    weighted_roi_pct: '50', avg_gp_per_slot_hour: '25', avg_cycle_hours: '2',
    slot_hours_eligible_cycles_count: 2, slot_hours_missing_cycles_count: 1,
    gp_per_slot_hour_sample_complete: false,
    closed_count: 2, costed_cycles_count: 2, uncosted_cycles_count: 0,
    missing_proceeds_count: 0, total_closed_count: 2,
    cost_coverage_by_count_pct: '100.00', cost_coverage_by_proceeds_pct: '100.00',
    win_rate_pct: '100', forecast_accuracy_pct: '125',
  },
  operational_counts: { open_count: 1, skipped_count: 0, forecast_only_count: 0 },
  daily_series: [
    { date: '2026-11-20', daily_net_gp: '20', cumulative_net_gp: '20', cumulative_expected_gp: '16', daily_net_proceeds_gp: '60', cumulative_net_proceeds_gp: '60', daily_costed_net_proceeds_gp: '60', cumulative_costed_net_proceeds_gp: '60', daily_uncosted_net_proceeds_gp: '0', cumulative_uncosted_net_proceeds_gp: '0' },
    { date: '2026-11-21', daily_net_gp: '30', cumulative_net_gp: '50', cumulative_expected_gp: '40', daily_net_proceeds_gp: '90', cumulative_net_proceeds_gp: '150', daily_costed_net_proceeds_gp: '90', cumulative_costed_net_proceeds_gp: '150', daily_uncosted_net_proceeds_gp: '0', cumulative_uncosted_net_proceeds_gp: '0' },
  ],
  by_source: {
    CRAFTING: { cycles_count: 1, net_profit_gp: '30', weighted_roi_pct: '30', avg_gp_per_slot_hour: '15', slot_hours_missing_cycles_count: 1 },
    FLIPPER: { cycles_count: 1, net_profit_gp: '20', weighted_roi_pct: '20', avg_gp_per_slot_hour: '10', slot_hours_missing_cycles_count: 0 },
  },
  by_account: [
    {
      account_id: 'main', label: 'Konto 1 — Premium',
      net_profit_gp: '100', cycles_count: 4, avg_gp_per_slot_hour: '25', slot_hours_missing_cycles_count: 1,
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

test('GP amount suffix is visually separated and n/d remains distinct from zero', () => {
  const source = [
    extractBetween('  const ACCOUNT_LABELS = Object.freeze({', '  const fmt2 = value => {'),
    extractBetween('  const add = (parent, tag, cls, value) => {', '  const kv = (parent, key, value) => {'),
  ].join('\n\n');
  const result = vm.runInNewContext(source + String.fromCharCode(10) + 'const root=document.createElement("div"); const amount=add(root,"strong","metric","123,45 GP / szt."); const missing=add(root,"span","small","n/d"); ({amount,missing});', { document });
  assert.equal(result.amount.textContent, '123,45\u202fGP / szt.');
  assert.match(result.amount.className, /money/);
  assert.equal(result.amount.children[0].className, 'money-amount');
  assert.equal(result.amount.children[1].className, 'money-unit');
  assert.equal(result.amount.children[1].textContent, 'GP / szt.');
  assert.equal(result.missing.textContent, 'n/d');
  assert.match(result.missing.className, /value-na/);
});

test('large GP amounts above 100M preserve exact decimal precision', () => {
  const source = extractBetween('  const fmt2 = value => {', '  const add = (parent, tag, cls, value) => {');
  const result = vm.runInNewContext(
    source + '\n[fmt2("100000000.25"), fmt2("9007199254740993.99")];',
    {},
  );
  assert.deepEqual(Array.from(result), [
    '100\u00a0000\u00a0000,25',
    '9\u00a0007\u00a0199\u00a0254\u00a0740\u00a0993,99'
  ]);
});

test('compact SVG labels use Polish decimal comma and compact units', () => {
  const source = extractBetween('  function formatCompactPl(value) {', '  function attachVaultTooltip(');
  const result = vm.runInNewContext(source + '\nformatCompactPl(4500000) + "|" + formatCompactPl(850000)', {});
  assert.equal(result, '4,5M|850k');
});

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
    'let vaultPeriod="30d"; let vaultAccount="all";',
    extractBetween('  function renderVault(data) {', '  async function loadVault() {'),
    'renderVault(payload);',
  ].join('\n\n');

  const context = {
    document,
    payload,
    $: selector => selector === '#vaultContent' ? root : null,
  };
  vm.runInNewContext(source, context, { filename: 'tools/helm.html' });
  const initialRender = root.children[0];
  vm.runInContext('renderVault(payload)', context);
  assert.strictEqual(root.children[0], initialRender, 'identical data and filters must skip DOM reconstruction');
  vm.runInContext('vaultPeriod="7d"; renderVault(payload)', context);
  assert.notStrictEqual(root.children[0], initialRender, 'changing filters must rebuild the vault even when the API payload is identical');
  const filteredRender = root.children[0];
  vm.runInContext('renderVault({...payload,kpi:{...payload.kpi,total_net_profit_gp:"75"}})', context);
  assert.notStrictEqual(root.children[0], filteredRender, 'changing data must rebuild the vault');

  const chartCards = root.children.filter(
    node => node.tagName === 'ARTICLE' && node.className.split(/\s+/).includes('vault-chart-card'),
  );
  assert.equal(chartCards.length, 2, 'both cumulative and daily charts should render');

  const cumulativeSvg = chartCards[0].children.find(node => node.tagName === 'SVG');
  assert.ok(cumulativeSvg, 'cumulative SVG should be attached to the vault');
  assert.equal(cumulativeSvg.children.filter(node => node.tagName === 'PATH').length, 4, 'actual filled area, two trend lines and the gold record reticle should render');
  assert.equal(cumulativeSvg.style.touchAction, 'pan-y');
  assert.ok(cumulativeSvg.listeners.has('pointermove'), 'pointer movement should expose chart tooltip');
  assert.ok(cumulativeSvg.listeners.has('touchmove'), 'touch movement should expose chart tooltip');
  assert.equal(cumulativeSvg.listenerOptions.get('touchmove')?.passive, true, 'touch tooltip must keep vertical scrolling passive');
  const yAxisLabels = findByTag(cumulativeSvg, 'text').filter(node => node.getAttribute('data-axis') === 'y');
  assert.ok(yAxisLabels.length > 0, 'compact Polish Y-axis tick labels should render');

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
    ['Konto 1 · główne', 'Konto 2 · alt1', 'Konto 3 · alt2'],
  );
  assert.deepEqual(
    accountCards.map(card => findByClass(card, 'vault-rate')[0].textContent),
    ['25,00', '15,00', '9,00'],
    'each account card must retain its own API GP / slot-hour value; the final alt2 row is authoritative',
  );
  const forecastOnlyPill = findByClass(root, 'pill').find(node =>
    node.textContent.startsWith('Bez COGS (poza PnL):'),
  );
  assert.equal(forecastOnlyPill?.textContent, 'Bez COGS (poza PnL): 0');
  const missingProceedsPill = findByClass(root, 'pill').find(node =>
    node.textContent.startsWith('Brak wpływu netto:'),
  );
  assert.equal(missingProceedsPill?.textContent, 'Brak wpływu netto: 0');
  const missingSlotHoursPill = findByClass(root, 'pill').find(node =>
    node.textContent.startsWith('Brak czasu slotów:'),
  );
  assert.equal(missingSlotHoursPill?.textContent, 'Brak czasu slotów: 1 (wyłączone z\u202fGP/slot-hour)');
  assert.ok(findByClass(root, 'vault-kpi').some(node => node.title.includes('próba niepełna. Wyłączone cykle: 1; cykle z dostępnym czasem: 2.')));
  assert.ok(findByClass(accountGrid, 'small').some(node => node.textContent.includes('Wyłączone z\u202fGP/slot-hour (brak czasu): 1')));
  assert.ok(findByClass(root, 'vault-kpi').some(node => node.textContent.includes('Wpływy bez COGS')));
});



test('vault distinguishes an empty slot-hour sample from a complete sample with a zero denominator', () => {
  const renderWithPayload = sample => {
    const vaultRoot = new TestElement('div');
    const source = [
      extractBetween('  const fmt = value => {', '  const add = (parent, tag, cls, value) => {'),
      extractBetween('  const add = (parent, tag, cls, value) => {', '  const kv = (parent, key, value) => {'),
      extractBetween('  const kv = (parent, key, value) => {', '  const setState ='),
      extractBetween('  const svgNamespace=', '  function svgElement('),
      extractBetween('  function svgElement(parent,name,attributes={},value) {', '  function renderVaultFilters()'),
      extractBetween('  function vaultSvgFrame(title,description) {', '  function renderCumulativeChart(series) {'),
      extractBetween('  function renderCumulativeChart(series) {', '  function renderDailyChart(series) {'),
      extractBetween('  function renderDailyChart(series) {', '  function renderVault(data) {'),
      'let vaultPeriod="30d"; let vaultAccount="all";',
      extractBetween('  function renderVault(data) {', '  async function loadVault() {'),
      'renderVault(sample);',
    ].join('\n\n');
    vm.runInNewContext(
      source,
      { document, sample, $: selector => selector === '#vaultContent' ? vaultRoot : null },
      { filename: 'tools/helm.html' },
    );
    return vaultRoot;
  };

  const emptyRoot = renderWithPayload({
    ...payload,
    kpi: {
      ...payload.kpi,
      costed_cycles_count: 0,
      closed_count: 0,
      total_closed_count: 0,
      slot_hours_eligible_cycles_count: 0,
      slot_hours_missing_cycles_count: 0,
      gp_per_slot_hour_sample_complete: false,
      avg_gp_per_slot_hour: null,
    },
  });
  const emptyRate = findByClass(emptyRoot, 'vault-kpi').find(
    node => node.children[0]?.textContent === 'GP / godz. slotu',
  );
  assert.ok(emptyRate?.title.includes('brak próby'));

  const zeroDenominatorRoot = renderWithPayload({
    ...payload,
    kpi: {
      ...payload.kpi,
      costed_cycles_count: 1,
      closed_count: 1,
      total_closed_count: 1,
      slot_hours_eligible_cycles_count: 1,
      slot_hours_missing_cycles_count: 0,
      gp_per_slot_hour_sample_complete: true,
      avg_gp_per_slot_hour: null,
    },
  });
  const zeroDenominatorRate = findByClass(zeroDenominatorRoot, 'vault-kpi').find(
    node => node.children[0]?.textContent === 'GP / godz. slotu',
  );
  assert.ok(zeroDenominatorRate?.title.includes('próba kompletna'));
  assert.ok(zeroDenominatorRate?.title.includes('wskaźnik nieokreślony'));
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


test('vault renders loot rank, efficiency badges and cruise record markers', () => {
  const vaultRoot = new TestElement('div');
  const strongPayload = {
    ...payload,
    kpi: { ...payload.kpi, total_net_profit_gp: '25000000', weighted_roi_pct: '325', avg_gp_per_slot_hour: '85000', win_rate_pct: '100', forecast_accuracy_pct: '99' },
    top_items: [
      { item_name: 'Best item', item_id: 7, cycles_count: 4, costed_cycles_count: 4, uncosted_cycles_count: 0, total_qty: 10, total_net_proceeds_gp: '600000', uncosted_net_proceeds_gp: '0', net_profit_gp: '500000', weighted_roi_pct: '300', avg_gp_per_slot_hour: '80000' },
      { item_name: 'Second item', item_id: 8, cycles_count: 2, costed_cycles_count: 2, uncosted_cycles_count: 0, total_qty: 5, total_net_proceeds_gp: '150000', uncosted_net_proceeds_gp: '0', net_profit_gp: '100000', weighted_roi_pct: '100', avg_gp_per_slot_hour: '40000' },
      { item_name: 'Uncosted item', item_id: 9, cycles_count: 0, costed_cycles_count: 0, uncosted_cycles_count: 1, total_qty: 0, total_net_proceeds_gp: '200', uncosted_net_proceeds_gp: '200', net_profit_gp: '0', weighted_roi_pct: null, avg_gp_per_slot_hour: null },
    ],
  };
  const source = [
    extractBetween('  const fmt = value => {', '  const add = (parent, tag, cls, value) => {'),

    extractBetween('  const add = (parent, tag, cls, value) => {', '  const kv = (parent, key, value) => {'),
    extractBetween('  const kv = (parent, key, value) => {', '  const setState ='),
    extractBetween('  const svgNamespace=', '  function svgElement('),
    extractBetween('  function svgElement(parent,name,attributes={},value) {', '  function renderVaultFilters()'),
    extractBetween('  function vaultSvgFrame(title,description) {', '  function renderCumulativeChart(series) {'),
    extractBetween('  function renderCumulativeChart(series) {', '  function renderDailyChart(series) {'),
    extractBetween('  function renderDailyChart(series) {', '  function renderVault(data) {'),
    'let vaultPeriod="30d"; let vaultAccount="all";',
    extractBetween('  function renderVault(data) {', '  async function loadVault() {'),
    'renderVault(payload);',
  ].join('\n\n');
  vm.runInNewContext(source, { document, payload: strongPayload, $: selector => selector === '#vaultContent' ? vaultRoot : null }, { filename: 'tools/helm.html' });
  assert.equal(findByClass(vaultRoot, 'loot-rank-name')[0].textContent, 'Wspaniały');
  assert.equal(findByClass(vaultRoot, 'loot-progress-fill')[0].style.width, '100.0%');
  assert.deepEqual(findByClass(vaultRoot, 'loot-badge').map(node => node.textContent), [
    '✦ Łup królewski', '✦ Tempo Holendra', '✦ Klątwa zdjęta', "✦ Oko Skippy'ego",
  ]);
  assert.equal(findByClass(vaultRoot, 'vault-record-row').length, 1);
  const itemRows = findByTag(vaultRoot, 'tr');
  const uncostedRow = itemRows.find(node => node.textContent.includes('Uncosted item'));
  assert.ok(uncostedRow, 'uncosted items must remain visible in the proceeds ranking');
  const uncostedProceedsCell = uncostedRow.children.find(
    node => node.getAttribute('data-label') === 'Wpływy bez COGS',
  );
  assert.ok(uncostedProceedsCell, 'uncosted proceeds column must be rendered');
  assert.ok(
    uncostedProceedsCell.textContent.includes('200'),
    `uncosted proceeds must remain visible; got: ${uncostedProceedsCell.textContent}`,
  );
  assert.ok(!uncostedRow.className.includes('vault-record-row'), 'uncosted proceeds must not become a realized-profit record');
  assert.ok(findByTag(findByClass(vaultRoot, 'vault-chart-card')[0], 'text').some(node => node.textContent === 'REKORD REJSU'));
});

test('renderOpportunities keeps one shared card, routes account actions and hides zero-volume offers by default', async () => {
  const opportunityRoot = new TestElement('div');
  const filterRoot = new TestElement('div');
  const accountFilterRoot = new TestElement('div');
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
    ['#opportunityAccountFilter', accountFilterRoot],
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
    { account_id: 'main', label: 'Konto 1 — Premium', free_slots: 4, available_slots: 4, free_budget_gp: '100' },
    { account_id: 'alt1', label: 'Konto 2 — Free', free_slots: 3, available_slots: 3, free_budget_gp: '80' },
    { account_id: 'alt2', label: 'Konto 3 — Free', free_slots: 3, available_slots: 3, free_budget_gp: '80' },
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
            buy_unit_price_gp: '20', buy_unit_cost_gp: '20', sell_unit_price_gp: '25', free_slots: 4,
          }),
          alt1: sizing({
            profitable: true, optimal_qty: 8, max_qty: 8,
            optimal_invested_gp: '160', optimal_net_profit_gp: '12',
            buy_unit_price_gp: '20', sell_unit_price_gp: '25', free_slots: 3,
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
    extractBetween('  let toastTimer=null;', '  let vaultPeriod="30d";'),
    extractBetween('  let opportunityStrategy="all";', '\n  function renderCycles(cycles, { force = false } = {})'),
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
    window: { setTimeout: () => 1, clearTimeout: () => {}, setInterval: () => 1, clearInterval: () => {} },
  };
  vm.runInNewContext(source, vmContext, { filename: 'tools/helm.html' });

  assert.equal(hideZeroVolumeToggle.checked, true, 'zero-volume hiding should be enabled by default');
  const cardsByDefault = findByClass(opportunityRoot, 'card');
  assert.equal(cardsByDefault.length, 1, 'zero-volume Flipper offers should be hidden by default');
  assert.equal(findByClass(cardsByDefault[0], 'opportunity-summary').length, 1);
  assert.equal(findByClass(cardsByDefault[0], 'opportunity-controls').length, 1);
  const summaryValues = findByClass(cardsByDefault[0], 'opportunity-metric');
  assert.equal(summaryValues.length, 3, 'opportunity summary keeps three headline metrics');
  assert.ok(summaryValues[0].textContent.startsWith('Zysk netto12,00\u202fGP'));
  assert.ok(summaryValues[1].textContent.startsWith('Kapitał160,00\u202fGP'));
  assert.match(summaryValues[2].textContent, /★ Wolumen · Konto 2 · alt1/);
  assert.ok(summaryValues[2].textContent.includes('8 szt.'));
  const priceChips = findByClass(cardsByDefault[0], 'price-chip');
  assert.equal(priceChips.length, 2, 'Flipper card exposes BUY and SELL price chips');
  assert.equal(priceChips[0].textContent, 'BUY ≤ 20,00\u202fGP');
  assert.equal(priceChips[1].textContent, 'SELL ≥ 25,00\u202fGP');
  const copyControls = findByClass(cardsByDefault[0], 'tap-to-copy');
  assert.ok(copyControls.length >= 5, 'key financial values expose tap-to-copy controls');
  assert.equal(priceChips[0].getAttribute('data-tap-to-copy'), 'true');
  assert.equal(findByClass(cardsByDefault[0], 'copy-plan').length, 1);
  assert.equal(findByClass(cardsByDefault[0], 'opportunity-sector')[0].textContent, 'SEKTOR #7');

  const controls = findByClass(cardsByDefault[0], 'opportunity-controls')[0];
  const inputs = findByTag(controls, 'INPUT');
  assert.equal(inputs.length, 2, 'one shared quantity input and one shared slots input');
  assert.equal(inputs[0].value, '8', 'quantity should default to the highest rentable volume');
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
    'Konto 1 · główne · 4 wolne', '★ Konto 2 · alt1 · 3 wolne', 'Konto 3 · alt2 · 3 wolne',
  ]);
  assert.equal(activeButtons.length, 3);
  assert.equal(activeButtons[0].disabled, false);
  assert.equal(activeButtons[1].disabled, false);
  assert.equal(activeButtons[2].disabled, false, 'blocked account remains tappable to explain the reason');
  assert.equal(activeButtons[2].getAttribute('aria-disabled'), 'true');
  assert.match(findByClass(cardsWithZeroVolume[0], 'account-lock-reason')[0].textContent, /Brak|Budżet/);
  await activeButtons[2].dispatchEvent('click');
  assert.equal(requests.length, 0, 'blocked account tap must not create a cycle');

  const zeroCard = cardsWithZeroVolume[1];
  assert.equal(findByClass(zeroCard, 'max-button')[0].disabled, true, 'MAX is disabled when no profitable optimum exists');
  const zeroButtons = findByClass(zeroCard, 'account-action');
  assert.equal(zeroButtons.length, 3);
  assert.ok(zeroButtons.every(button => button.getAttribute('aria-disabled') === 'true'), 'zero-volume account actions expose blocked state');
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
  const shoppingDetails = findByClass(craftingCard, 'opportunity-shopping-list')[0];
  assert.ok(shoppingDetails, 'Crafting cards expose the shopping list progressively');
  assert.equal(shoppingDetails.tagName, 'DETAILS');
  assert.equal(shoppingDetails.children[0].tagName, 'SUMMARY');
  assert.equal(shoppingDetails.children[0].textContent, 'Lista zakupów (BUY)');
  assert.equal(shoppingDetails.open, false, 'long ingredient details stay collapsed by default');
  shoppingDetails.open = true;
  shoppingDetails.dispatchEvent('toggle');
  assert.equal(
    vm.runInContext('opportunityInputValues.get("crafting:unchanged").shoppingListOpen', vmContext),
    true,
    'expanded ingredient details should survive a later card render',
  );

  // A stale account filter must not hide sizing when its account metadata is absent.
  vm.runInNewContext('selectedFleetAccount = "alt1"', vmContext);
  // Sizing data remains renderable if account metadata is missing or keyed differently.
  renderOpportunities({
    accounts: [],
    opportunities: [{
      opportunity_id: 'crafting:sizing-only',
      scanner: 'crafting',
      item_id: 99,
      name: 'Sizing without account metadata',
      sizing: {
        main: sizing({
          profitable: true,
          optimal_qty: 2,
          max_qty: 2,
          quantity_kind: 'crafts',
          optimal_invested_gp: '30',
          optimal_net_profit_gp: '10',
          buy_unit_cost_gp: '15',
          sell_unit_price_gp: '25',
          free_slots: 3,
        }),
      },
    }],
  });
  assert.equal(vm.runInNewContext('selectedFleetAccount', vmContext), null);
  const fallbackCard = findByClass(opportunityRoot, 'card')[0];
  const fallbackMetrics = findByClass(fallbackCard, 'opportunity-metric');
  assert.ok(
    fallbackMetrics[0].textContent.startsWith('Zysk netto10,00\u202fGP'),
    'Expected numeric fallback metric; actual=' + JSON.stringify(fallbackMetrics[0].textContent) +
      '; rendererState=' + vm.runInNewContext(
        'JSON.stringify({selectedFleetAccount,opportunityStrategy,hideZeroVolume,sizing:latestOpportunitiesData.opportunities[0].sizing})',
        vmContext,
      ),
  );
  assert.ok(fallbackMetrics[1].textContent.startsWith('Kapitał30,00\u202fGP'));
  assert.ok(fallbackMetrics[2].textContent.includes('2 craftów'));
  assert.equal(
    findByClass(fallbackCard, 'price-chip')[0].textContent,
    'Koszt/szt ≤ 15,00\u202fGP',
  );
});



test('HELM mobile layout uses card rows, wrapped filters and accessible touch targets', () => {
  assert.match(html, /@media\(max-width:559px\)\{[\s\S]*?nav\{display:grid;grid-template-columns:repeat\(3,minmax\(0,1fr\)\)/);
  assert.match(html, /@container\(max-width:1200px\)\{[\s\S]*?\.vault-table\{display:block;width:100%;min-width:0/);
  assert.match(html, /@media\(max-width:760px\)\{\.head\{display:grid;grid-template-columns:minmax\(0,1fr\)/);
  assert.match(html, /\.vault-table td::before\{content:attr\(data-label\)[^}]*font:700 11px/);
  assert.equal((html.match(/@media\(max-width:559px\)/g)||[]).length, 1, 'mobile 559px rules must share one media block');
  assert.match(html, /textarea:focus-visible,summary:focus-visible,a\[href\]:focus-visible,\[tabindex\]:not\(\[tabindex="-1"\]\):focus-visible/);
  assert.match(script, /setAttribute\("data-label","Przedmiot"\)/);
  assert.match(script, /setAttribute\("data-label","GP \/ godz\. slotu"\)/);
  assert.match(script, /JSON.stringify\(\{data,period:vaultPeriod,account:vaultAccount\}\)/);
  assert.match(script, /if\(dataSignature===lastVaultDataSignature\)return/);
  assert.match(script, /lastVaultDataSignature=null/);
  assert.match(html, /button\{min-height:44px;min-width:44px;touch-action:manipulation\}/);
  assert.match(html, /--dim:#8098AD/);
  assert.match(html, /\.inventory-stats\{display:grid;grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
  assert.ok(html.includes('.inventory-actions{display:flex;align-items:center;justify-content:space-between;'));
  assert.ok(html.includes('.inventory-copy-actions button{min-width:44px;min-height:44px;'));
  assert.ok(html.includes('.inventory-manual-actions{display:flex;'));
  assert.match(html, /\.inventory-recommendation--none\{[^}]*color:var\(--muted\)/);
  assert.match(html, /\.inventory-metrics\{display:grid;grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
});

test('account management polling guard is limited to focused form controls', () => {
  assert.match(script, /if\(dataSignature===lastAccountsDataSignature\)return/);
  assert.match(script, /\["INPUT","SELECT","TEXTAREA","BUTTON","SUMMARY"\]\.includes\(activeElement\?\.tagName\)/);
  assert.match(script, /hasAttribute\?\.\("tabindex"\)/);
  assert.match(script, /catch\(error\) \{lastAccountsDataSignature=null;setState\("Brak dostępu",false\);\}/);
  assert.match(script, /lastAccountsDataSignature=dataSignature/);
});


function createInventoryComboboxHarness(catalog) {
  const input = new TestElement('input');
  const listbox = new TestElement('div');
  const status = new TestElement('div');
  const itemIdInput = new TestElement('input');
  const state = { selected: null, queryChanges: 0 };
  const comboboxContext = vm.createContext({
    document,
    input,
    listbox,
    status,
    itemIdInput,
    catalog,
    state,
    getCatalog: () => catalog,
    onQueryChange: () => { state.queryChanges += 1; state.selected = null; },
    onSelect: item => { state.selected = item; },
  });
  const source = extractBetween(
    '  function initializeInventoryCombobox({',
    '\n  let inventoryLoadInFlight=false;',
  );
  vm.runInContext(source, comboboxContext, { filename: 'tools/helm.html' });
  const combobox = vm.runInContext(
    'initializeInventoryCombobox({input,listbox,status,itemIdInput,getCatalog,onQueryChange,onSelect})',
    comboboxContext,
  );
  return { input, listbox, status, itemIdInput, state, combobox };
}

const inventoryCatalogFixture = [
  { item_id: 123, item_name: 'Bronze Sword', tradeable: 1 },
  { item_id: 456, item_name: 'Iron Sword', tradeable: 1 },
  { item_id: 789, item_name: 'Swordfish', tradeable: null },
];

test('HELM inventory search exposes editable combobox and dynamic listbox semantics', () => {
  assert.ok(html.includes('<label for="inventoryItem">Przedmiot</label>'));
  assert.match(html, /id="inventoryItem" role="combobox" aria-autocomplete="list" aria-haspopup="listbox" aria-expanded="false" aria-controls="inventorySuggestions"/);
  assert.match(html, /id="inventorySuggestions" role="listbox" aria-label="Sugestie przedmiotów" hidden/);
  assert.match(html, /id="inventorySuggestionStatus" class="sr-only" role="status" aria-live="polite" aria-atomic="true"/);
});

test('HELM inventory combobox supports Arrow navigation, Enter selection and matching item IDs', () => {
  const harness = createInventoryComboboxHarness(inventoryCatalogFixture);
  const { input, listbox, itemIdInput, state } = harness;
  input.value = 'sword';
  input.dispatchEvent('input');
  assert.equal(listbox.children.length, 3);
  assert.equal(input.getAttribute('aria-expanded'), 'true');

  let prevented = false;
  input.dispatchEvent('keydown', { key: 'ArrowDown', preventDefault: () => { prevented = true; } });
  assert.equal(prevented, true);
  assert.equal(input.getAttribute('aria-activedescendant'), 'inventory-suggestion-0');
  assert.equal(listbox.children[0].getAttribute('aria-selected'), 'true');

  input.dispatchEvent('keydown', { key: 'ArrowDown', preventDefault: () => {} });
  assert.equal(input.getAttribute('aria-activedescendant'), 'inventory-suggestion-1');
  assert.equal(listbox.children[0].getAttribute('aria-selected'), 'false');
  assert.equal(listbox.children[1].getAttribute('aria-selected'), 'true');

  input.dispatchEvent('keydown', { key: 'ArrowUp', preventDefault: () => {} });
  assert.equal(input.getAttribute('aria-activedescendant'), 'inventory-suggestion-0');
  input.dispatchEvent('keydown', { key: 'Enter', preventDefault: () => { prevented = true; } });

  assert.equal(state.selected.item_id, 123);
  assert.equal(input.value, 'Bronze Sword');
  assert.equal(itemIdInput.value, '123');
  assert.equal(input.getAttribute('aria-expanded'), 'false');
  assert.equal(input.getAttribute('aria-activedescendant'), null);
  assert.equal(listbox.hidden, true);
});

test('HELM inventory combobox supports pointer selection and retains unavailable catalog entries', () => {
  const harness = createInventoryComboboxHarness(inventoryCatalogFixture);
  const { input, listbox, itemIdInput, state } = harness;
  input.value = 'sword';
  input.dispatchEvent('input');
  const unavailableOption = listbox.children[2];
  assert.ok(unavailableOption.className.includes('inventory-untradeable'));
  assert.match(unavailableOption.textContent, /📦 Swordfish/);
  unavailableOption.dispatchEvent('click');

  assert.equal(state.selected.item_id, 789);
  assert.equal(input.value, 'Swordfish');
  assert.equal(itemIdInput.value, '789');
  assert.equal(input.getAttribute('aria-expanded'), 'false');
});

test('HELM inventory combobox Escape closes without selection and filtering resets active state', () => {
  const harness = createInventoryComboboxHarness(inventoryCatalogFixture);
  const { input, listbox, status, itemIdInput, state } = harness;
  input.value = 'sword';
  input.dispatchEvent('input');
  input.dispatchEvent('keydown', { key: 'ArrowDown', preventDefault: () => {} });
  input.dispatchEvent('keydown', { key: 'Escape', preventDefault: () => {} });

  assert.equal(state.selected, null);
  assert.equal(input.value, 'sword');
  assert.equal(itemIdInput.value, '');
  assert.equal(input.getAttribute('aria-expanded'), 'false');
  assert.equal(input.getAttribute('aria-activedescendant'), null);
  assert.equal(listbox.hidden, true);
  assert.ok(status.textContent.includes('zamknięte'));

  input.dispatchEvent('keydown', { key: 'ArrowDown', preventDefault: () => {} });
  assert.equal(input.getAttribute('aria-expanded'), 'true');
  input.value = 'not-a-real-item';
  input.dispatchEvent('input');
  assert.equal(listbox.children.length, 0);
  assert.equal(listbox.hidden, true);
  assert.equal(input.getAttribute('aria-expanded'), 'false');
  assert.equal(input.getAttribute('aria-activedescendant'), null);
  assert.equal(status.textContent, 'Brak pasujących przedmiotów.');

  input.value = 'sword';
  input.dispatchEvent('input');
  assert.equal(listbox.children.length, 3);
  assert.equal(listbox.children.every(option => option.getAttribute('aria-selected') === 'false'), true);
  assert.equal(input.getAttribute('aria-activedescendant'), null);
  assert.equal(state.queryChanges, 3);
});

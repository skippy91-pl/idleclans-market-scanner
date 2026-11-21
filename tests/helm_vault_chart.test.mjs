import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import test from 'node:test';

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
  by_account: [],
  top_items: [],
};

test('renderVault renders a non-empty daily_series without invalid DOM element names', () => {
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
});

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
const start = script.indexOf('  function renderStatus(data) {');
const end = script.indexOf('\n  let latestInventoryData=null;', start);
assert.notEqual(start, -1, 'systemd telemetry renderer must exist');
assert.notEqual(end, -1, 'systemd telemetry renderer must end before inventory state');

class Element {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.className = ''; this.textContent = ''; }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = [...nodes]; }
}

function renderService(service) {
  const statusRoot = new Element('div');
  const runRoot = new Element('div');
  const document = { createElement: tag => new Element(tag) };
  const context = {
    $: selector => selector === '#statusGrid' ? statusRoot : selector === '#runList' ? runRoot : null,
    add: (parent, tag, className, value) => {
      const element = new Element(tag);
      element.className = className || '';
      if (value !== undefined) element.textContent = String(value);
      parent.append(element);
      return element;
    },
    kv: () => {}, fmt: String, fmt2: String, esc: String, compactTime: String,
    setSonarStatus: () => {}, addLoreLine: () => {}, document,
  };
  vm.runInNewContext(`${script.slice(start, end)};renderStatus(input);`, { ...context, input: { services: [service], scan_runs: [] } });
  const visit = element => [element.textContent, ...element.children.flatMap(visit)].join(' ');
  return statusRoot.children.map(visit).join(' ');
}

test('oneshot timer displays WAITING and the successful last ExecMainStatus', () => {
  const details = renderService({
    unit: 'idleclans-market-scanner.service', type: 'oneshot', active_state: 'inactive', sub_state: 'dead',
    result: 'success', exec_main_status: '0', last_run_at: 'Sat 2026-11-28 14:00:00 CET',
    timer_active_state: 'active', timer_sub_state: 'waiting', timer_next_elapse: 'Sat 2026-11-28 15:00:00 CET',
  });
  assert.match(details, /WAITING/);
  assert.match(details, /SUCCESS/);
  assert.match(details, /ExecMainStatus 0/);
  assert.match(details, /timer: active \/ waiting/);
});

test('failed oneshot displays FAILED and its nonzero exit status', () => {
  const details = renderService({
    unit: 'idleclans-market-scanner.service', type: 'oneshot', active_state: 'failed', sub_state: 'failed',
    result: 'exit-code', exec_main_status: '1', last_run_at: 'Sat 2026-11-28 14:00:00 CET',
    timer_active_state: 'inactive', timer_sub_state: 'dead', timer_next_elapse: 'n/a',
  });
  assert.match(details, /FAILED/);
  assert.match(details, /ExecMainStatus 1/);
  assert.match(details, /timer: inactive \/ dead/);
});

test('unknown units do not display a fabricated prior success', () => {
  const details = renderService({ unit: 'idleclans-market-scanner.service' });
  assert.match(details, /brak danych o poprzednim uruchomieniu/);
  assert.doesNotMatch(details, /SUCCESS/);
});
test('running simple service takes precedence over a stale failed result', () => {
  const details = renderService({
    unit: 'helm-dashboard.service', type: 'simple', active_state: 'active', sub_state: 'running',
    result: 'exit-code', exec_main_status: '1', last_run_at: 'Sat 2026-11-28 14:00:00 CET',
  });
  assert.match(details, /RUNNING/);
  assert.doesNotMatch(details, /ostatni wynik: FAILED/);
});

test('first oneshot execution with an active waiting timer is not an error', () => {
  const details = renderService({
    unit: 'idleclans-market-scanner.service', type: 'oneshot', active_state: 'inactive', sub_state: 'dead',
    result: 'success', exec_main_status: '0', last_run_at: 'n/a',
    timer_active_state: 'active', timer_sub_state: 'waiting', timer_next_elapse: 'Mon 2026-11-30 18:30:00 CET',
  });
  assert.match(details, /WAITING/);
  assert.doesNotMatch(details, /FAILED/);
});

test('oneshot with unavailable timer data is UNKNOWN rather than SUCCESS', () => {
  const details = renderService({
    unit: 'idleclans-market-scanner.service', type: 'oneshot', active_state: 'inactive', sub_state: 'dead',
    result: 'success', exec_main_status: '0', last_run_at: 'Sat 2026-11-28 14:00:00 CET',
    timer_active_state: 'unknown', timer_sub_state: 'unknown', timer_next_elapse: 'unknown',
  });
  assert.match(details, /UNKNOWN/);
});

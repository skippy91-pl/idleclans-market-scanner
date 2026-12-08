import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';
import test from 'node:test';

const html = await readFile(new URL('../tools/helm.html', import.meta.url), 'utf8');

const expectedViews = [
  ['opportunities', 'Okazje & sizing'],
  ['ledger', 'Ledger cykli'],
  ['status', 'Status & telemetry'],
  ['accounts', 'Konta & budżety'],
  ['vault', "Skarbiec Skippy'ego"],
  ['inventory', 'Ładownia'],
];

test('HELM navigation exposes six correctly labelled tabs and panels', () => {
  const navMatch = html.match(/<nav role="tablist" aria-label="Widoki HELM">([\s\S]*?)<\/nav>/);
  assert.ok(navMatch, 'navigation must expose a named tablist');
  const tabs = Array.from(navMatch[1].matchAll(/<button\b([^>]*)>([^<]*)<\/button>/g));
  assert.equal(tabs.length, expectedViews.length);

  const sections = Array.from(html.matchAll(/<section\b([^>]*)>/g));
  const panels = sections.filter(([, attributes]) => /\brole="tabpanel"/.test(attributes));
  assert.equal(panels.length, expectedViews.length);

  expectedViews.forEach(([view, label], index) => {
    const [attributes, text] = tabs[index].slice(1);
    assert.match(attributes, new RegExp('id="tab-' + view + '"'));
    assert.match(attributes, /role="tab"/);
    assert.match(attributes, new RegExp('aria-controls="' + view + '"'));
    assert.match(attributes, /type="button"/);
    assert.equal(text, label);

    const panel = panels.find(([, panelAttributes]) => new RegExp('id="' + view + '"').test(panelAttributes));
    assert.ok(panel, 'tab must reference an existing panel: ' + view);
    assert.match(panel[1], new RegExp('aria-labelledby="tab-' + view + '"'));
    assert.match(panel[1], /tabindex="0"/);
  });

  assert.equal(tabs.filter(([, attributes]) => /aria-selected="true"/.test(attributes)).length, 1);
  assert.equal(panels.filter(([, attributes]) => /class="active"/.test(attributes)).length, 1);
  assert.match(tabs[0][1], /tabindex="0"/);
  assert.match(tabs[1][1], /tabindex="-1"/);
});

class NavigationElement {
  constructor(id, dataset = {}) {
    this.id = id;
    this.dataset = dataset;
    this.attributes = new Map();
    this.listeners = new Map();
    this.classes = new Set();
    this.tabIndex = -1;
    this.focused = false;
    this.scrolled = false;
    this.classList = {
      toggle: (name, force) => {
        if (force) this.classes.add(name);
        else this.classes.delete(name);
      },
    };
  }

  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  getAttribute(name) { return this.attributes.get(name) ?? null; }
  addEventListener(name, callback) { this.listeners.set(name, callback); }
  dispatch(name, event = {}) {
    const callback = this.listeners.get(name);
    let prevented = false;
    callback?.({
      ...event,
      preventDefault() { prevented = true; },
    });
    return prevented;
  }
  focus() { this.focused = true; }
  scrollIntoView() { this.scrolled = true; }
}

test('HELM tabs support manual arrow/Home/End focus and activate the linked panel on click', () => {
  const tabs = expectedViews.map(([view]) => new NavigationElement('tab-' + view, { tab: view }));
  const panels = expectedViews.map(([view]) => new NavigationElement(view));
  tabs.forEach((tab, index) => {
    tab.setAttribute('aria-controls', expectedViews[index][0]);
    tab.setAttribute('aria-selected', String(index === 0));
    tab.tabIndex = index === 0 ? 0 : -1;
  });
  panels.forEach((panel, index) => panel.classList.toggle('active', index === 0));

  let vaultLoads = 0;
  let inventoryLoads = 0;
  const document = {
    querySelectorAll(selector) {
      if (selector === 'nav [role="tab"]') return tabs;
      if (selector === 'main [role="tabpanel"]') return panels;
      throw new Error('Unexpected selector: ' + selector);
    },
  };
  const sourceStart = html.indexOf('  const navigationTabs =');
  const sourceEnd = html.indexOf('\n\n\n  const svgNamespace', sourceStart);
  assert.notEqual(sourceStart, -1, 'navigation controller must exist');
  assert.notEqual(sourceEnd, -1, 'navigation controller must have a stable end marker');
  const source = html.slice(sourceStart, sourceEnd);

  vm.runInNewContext(source, {
    document,
    loadVault() { vaultLoads += 1; },
    loadInventory() { inventoryLoads += 1; },
  });

  assert.equal(tabs[0].dispatch('keydown', { key: 'ArrowRight' }), true);
  assert.equal(tabs[1].focused, true);
  assert.equal(tabs[0].getAttribute('aria-selected'), 'true', 'arrow navigation must not auto-activate tabs');
  assert.equal(tabs[1].tabIndex, 0);
  assert.equal(tabs[0].tabIndex, -1);

  tabs[1].dispatch('keydown', { key: 'ArrowRight' });
  assert.equal(tabs[2].focused, true);
  tabs[0].dispatch('keydown', { key: 'ArrowLeft' });
  assert.equal(tabs[5].focused, true, 'ArrowLeft wraps to the final tab');

  tabs[3].dispatch('keydown', { key: 'Home' });
  assert.equal(tabs[0].focused, true);
  tabs[3].dispatch('keydown', { key: 'End' });
  assert.equal(tabs[5].focused, true);

  tabs[4].dispatch('click');
  assert.equal(tabs.filter(tab => tab.getAttribute('aria-selected') === 'true').length, 1);
  assert.equal(tabs[4].getAttribute('aria-selected'), 'true');
  assert.equal(panels.filter(panel => panel.classes.has('active')).length, 1);
  assert.equal(panels[4].classes.has('active'), true);
  assert.equal(vaultLoads, 1);
  assert.equal(inventoryLoads, 0);

  tabs[5].dispatch('click');
  assert.equal(tabs[4].getAttribute('aria-selected'), 'false');
  assert.equal(panels[4].classes.has('active'), false);
  assert.equal(panels[5].classes.has('active'), true);
  assert.equal(inventoryLoads, 1);
});

from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
HELM_HTML = REPOSITORY_ROOT / "tools" / "helm.html"
VIEWPORT_WIDTHS = (360, 390, 559, 560, 620, 760, 1024, 1200, 1280, 1600)

BROWSER_SCRIPT = r"""
(() => {
  /* INVENTORY_COMBOBOX_SOURCE */
  window.__helmNavigationLoads = {vault: 0, inventory: 0};
  function loadVault() {window.__helmNavigationLoads.vault += 1;}
  function loadInventory() {window.__helmNavigationLoads.inventory += 1;}
  /* HELM_NAVIGATION_SOURCE */
  const fixture = document.createElement("div");
  fixture.id = "touch-target-test-fixture";
  fixture.style.cssText = "width:calc(100% - 28px);max-width:1136px;margin:20px auto";
  fixture.innerHTML = [
    '<div class="opportunity-price-chips">',
    '<button type="button" class="price-chip">BUY 12 GP</button>',
    '<button type="button" class="price-chip">SELL 18 GP</button>',
    '<button type="button" class="price-chip">PROFIT 6 GP</button>',
    '<button type="button" class="price-chip">AVERAGE 15 GP</button>',
    '<button type="button" class="price-chip">LIMIT 20 GP</button>',
    '</div>',
    '<div class="quantity-stepper">',
    '<button type="button" aria-label="Decrease">−</button>',
    '<input type="number" value="1" aria-label="Quantity">',
    '<button type="button" aria-label="Increase">+</button>',
    '</div>',
    '<div class="opportunity-actions">',
    '<button type="button" class="primary">Action one</button>',
    '<button type="button" class="secondary">Action two</button>',
    '<button type="button" class="secondary">Action three</button>',
    '<button type="button" class="secondary">Action four</button>',
    '</div>',
    '<div class="inventory-actions">',
    '<button type="button" class="secondary">Copy name</button>',
    '<button type="button" class="secondary">Copy batch</button>',
    '<button type="button" class="primary">Sell</button>',
    '<button type="button" class="secondary">More</button>',
    '</div>',
    '<article class="card inventory-card inventory-card-fixture">',
    '<div class="inventory-copy">',
    '<div class="inventory-card-title-row"><h2 class="inventory-item-name">Legendary Ancient Dragonbone Longblade of the Forgotten Kingdom</h2><span class="inventory-recommendation inventory-recommendation--none">⚪ BRAK REKOMENDACJI</span></div>',
    '<div class="inventory-state-row"><span>Stan: <strong>10 000 szt.</strong></span><span>Pokrycie BID: <strong>100%</strong></span></div>',
    '<p class="inventory-reason">Brak wystarczających danych rynkowych do rekomendacji.</p>',
    '<div class="inventory-metrics">',
    '<div class="inventory-metric"><span class="inventory-metric-label">BID netto / szt.</span><strong>891 GP</strong></div>',
    '<div class="inventory-metric"><span class="inventory-metric-label">Wartość netto wg BID</span><strong>8 910 000 GP</strong></div>',
    '<div class="inventory-metric"><span class="inventory-metric-label">ASK konkurencji</span><strong>n/d</strong></div>',
    '<div class="inventory-metric"><span class="inventory-metric-label">Średnia cena z historii</span><strong>946,61 GP</strong></div>',
    '</div>',
    '<div class="inventory-trend-row">Trend niedostępny</div>',
    '<div class="inventory-book-status">Brak księgi BID</div>',
    '<details class="inventory-details"><summary>Szczegóły danych rynkowych</summary><div class="inventory-details-grid"><div class="inventory-detail"><span>Profil</span><strong>Zrównoważony</strong></div></div></details>',
    '</div>',
    '<div class="inventory-actions"><div class="inventory-copy-actions"><button type="button" class="secondary">⧉ nazwa</button><button type="button" class="secondary">⧉ pokryta partia</button></div><div class="inventory-manual-actions"><button type="button" class="primary">✓ sprzedaj</button></div></div>',
    '</article>',
    '<button type="button" class="account-slot-status">Available slots</button>',
    '<button type="button" class="copy-action">Copy action</button>',
    '<button type="button" class="primary copy-plan">Copy plan</button>',
    '<div class="cycle-accordion">',
    '<button type="button" class="secondary accordion-toggle">Expand cycle</button>',
    '</div>',
    '<div class="tab-meta"><details><summary>Information</summary></details></div>',
    '<details class="details"><summary>Details</summary></details>',
    '<details class="ledger-note"><summary>Ledger note</summary></details>',
    '<details class="cycle-details"><summary>Cycle details</summary></details>',
    '<details class="closed-cycles"><summary>Closed cycles</summary></details>',
    '<details class="opportunity-shopping-list"><summary>Shopping list</summary></details>',
    '<div class="toast visible interactive">',
    '<button type="button" class="toast-undo">Undo</button>',
    '<button type="button" class="secondary">Close</button>',
    '</div>'
  ].join("");
  document.body.append(fixture);
  const opportunityLayout = document.createElement("div");
  opportunityLayout.id = "opportunity-layout-fixture";
  opportunityLayout.className = "grid";
  opportunityLayout.style.cssText = "width:calc(100% - 28px);max-width:1136px;margin:20px auto";
  opportunityLayout.innerHTML = [
    '<article class="card opportunity-card"><div class="opportunity-summary">',
    '<div class="opportunity-metric opportunity-metric--profit"><span class="small">Zysk netto</span><strong>859 248.00 GP</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '<div class="opportunity-metric opportunity-metric--capital"><span class="small">Kapitał</span><strong>46,13M GP</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '<div class="opportunity-metric opportunity-metric--volume"><span class="small">★ Wolumen · Konto 1 · główne</span><strong>1 craftów</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '</div></article>',
    '<article class="card opportunity-card"><div class="opportunity-summary">',
    '<div class="opportunity-metric opportunity-metric--profit"><span class="small">Zysk netto</span><strong>11,26M GP</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '<div class="opportunity-metric opportunity-metric--capital"><span class="small">Kapitał</span><strong>31,35M GP</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '<div class="opportunity-metric opportunity-metric--volume"><span class="small">★ Wolumen · Konto 1 · główne</span><strong>4 148 craftów</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '</div></article>',
    '<article class="card opportunity-card"><div class="opportunity-summary">',
    '<div class="opportunity-metric opportunity-metric--profit"><span class="small">Zysk netto</span><strong>4,28M GP</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '<div class="opportunity-metric opportunity-metric--capital"><span class="small">Kapitał</span><strong>14,48M GP</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '<div class="opportunity-metric opportunity-metric--volume"><span class="small">★ Wolumen · Konto 1 · główne</span><strong>3 609 craftów</strong><button class="tap-to-copy copy-action" type="button">⧉</button></div>',
    '</div></article>'
  ].join("");
  document.body.append(opportunityLayout);
  // Keep the transient toast in normal flow so it cannot cover unrelated controls.
  fixture.querySelector(".toast").style.setProperty("position", "static", "important");
  fixture.querySelector(".toast").style.setProperty("inset", "auto", "important");
  fixture.querySelector(".toast").style.setProperty("transform", "none", "important");

  const fleet = document.querySelector("#fleetBar");
  if (fleet) {
    fleet.replaceChildren(
      ...["Account one", "Account two", "Account three", "Account four"].map((label) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "fleet-pill";
        button.textContent = label;
        return button;
      })
    );
  }

  const filters = document.querySelector("#opportunityFilters");
  if (filters) {
    filters.replaceChildren(
      ...["All", "Crafting", "Flipper", "Other"].map((label) => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = label;
        return button;
      })
    );
  }

  const selectors = [
    "#skippyModeBtn",
    "#dataFreshness",
    "nav button",
    ".fleet-pill",
    ".accordion-toggle",
    ".account-slot-status",
    ".copy-action",
    ".copy-plan",
    ".price-chip",
    ".vault-filter-row button",
    ".toast.interactive button",
    ".tab-meta summary",
    ".details > summary",
    ".ledger-note summary",
    ".cycle-details summary",
    ".closed-cycles > summary",
    ".opportunity-shopping-list summary",
    "button",
    "summary",
    'input:not([type="checkbox"]):not([type="hidden"])',
  ];

  const rankingFixture = document.createElement('div');
  rankingFixture.className = 'vault-table-wrap';
  rankingFixture.style.cssText = 'width:calc(100% - 28px);max-width:1136px;margin:20px auto';
  rankingFixture.innerHTML = '<table class="vault-table"><thead><tr><th>Item</th><th>Cycles</th><th>Uncosted</th><th>Qty</th><th>Proceeds</th><th>Uncosted proceeds</th><th>Profit</th><th>ROI</th><th>GP/hour</th></tr></thead><tbody><tr><td data-label="Item">Mahogany plank</td><td data-label="Cycles">16</td><td data-label="Uncosted">2</td><td data-label="Qty">171 828</td><td data-label="Proceeds">72,61M GP</td><td data-label="Uncosted proceeds">3,95M GP</td><td data-label="Profit">102 677,08 GP</td><td data-label="ROI">130,47%</td><td data-label="GP/hour">1 234,56</td></tr></tbody></table>';
  document.body.append(rankingFixture);
  const rankingTableDisplay = getComputedStyle(rankingFixture.querySelector('.vault-table')).display;
  const rankingFieldCount = rankingFixture.querySelectorAll('.vault-table tbody td').length;

  const measurements = [];
  const missing = [];
  for (const selector of selectors) {
    const elements = [...document.querySelectorAll(selector)].filter(
      (element) => element.getClientRects().length > 0
    );
    if (elements.length === 0) {
      missing.push(selector);
      continue;
    }
    for (const element of elements) {
      element.scrollIntoView({block: "center", inline: "nearest"});
      const rect = element.getBoundingClientRect();
      const centerX = rect.left + rect.width / 2;
      const centerY = rect.top + rect.height / 2;
      const hit = document.elementFromPoint(centerX, centerY);
      measurements.push({
        selector,
        label: (element.getAttribute("aria-label") || element.textContent || "")
          .trim()
          .slice(0, 48),
        width: rect.width,
        height: rect.height,
        hitTest: Boolean(hit && (hit === element || element.contains(hit)))
      });
    }
  }

  const groupSpecs = [
    ["fleet-bar", "#fleetBar", ".fleet-pill"],
    ["opportunity-price-chips", "#touch-target-test-fixture .opportunity-price-chips", ".price-chip"],
    ["quantity-stepper", "#touch-target-test-fixture .quantity-stepper", ":scope > *"],
    ["opportunity-actions", "#touch-target-test-fixture .opportunity-actions", "button"],
    ["inventory-actions", "#touch-target-test-fixture .inventory-actions", "button"],
    ["vault-filter-row", "#opportunityFilters", "button"],
    ["toast-actions", "#touch-target-test-fixture .toast.interactive", "button"]
  ];
  const groups = [];
  const collisions = [];
  for (const [name, containerSelector, childSelector] of groupSpecs) {
    const container = document.querySelector(containerSelector);
    const elements = container ? [...container.querySelectorAll(childSelector)] : [];
    if (!container || elements.length < 2) {
      groups.push({name, gaps: [], missing: true});
      continue;
    }
    container.scrollIntoView({block: "center", inline: "nearest"});
    const rects = elements.map((element) => element.getBoundingClientRect());
    const gaps = [];
    for (let index = 0; index < rects.length - 1; index += 1) {
      const current = rects[index];
      const next = rects[index + 1];
      const sameRow = Math.abs(current.top - next.top) < 1;
      gaps.push(sameRow ? next.left - current.right : next.top - current.bottom);
    }
    for (let left = 0; left < rects.length; left += 1) {
      for (let right = left + 1; right < rects.length; right += 1) {
        const a = rects[left];
        const b = rects[right];
        if (
          Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
          Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5
        ) {
          collisions.push({group: name, left, right});
        }
      }
    }
    groups.push({name, gaps, missing: false});
  }

  document.documentElement.setAttribute(
    "data-touch-results",
    encodeURIComponent(JSON.stringify({
      viewportWidth: window.innerWidth,
      clientWidth: document.documentElement.clientWidth,
      rankingTableDisplay,
      rankingFieldCount,
      inventoryCard: (() => {
        const card = fixture.querySelector(".inventory-card-fixture");
        const bounds = card.getBoundingClientRect();
        const children = [...card.querySelectorAll(".inventory-card-title-row,.inventory-state-row,.inventory-reason,.inventory-metrics,.inventory-trend-row,.inventory-book-status,.inventory-details,.inventory-actions")];
        const overflowingChildren = children.filter(element => {
          const rect = element.getBoundingClientRect();
          return rect.left < bounds.left - 0.5 || rect.right > bounds.right + 0.5;
        }).map(element => element.className || element.tagName);
        return {
          clientWidth: card.clientWidth,
          scrollWidth: card.scrollWidth,
          metricCount: card.querySelectorAll(".inventory-metric").length,
          overflowingChildren
        };
      })(),
      measurements,
      missing,
      groups,
      collisions,
      opportunityMetrics: [...opportunityLayout.querySelectorAll(".opportunity-metric")].map(metric => {
        const metricRect = metric.getBoundingClientRect();
        const valueRect = metric.querySelector("strong").getBoundingClientRect();
        const buttonRect = metric.querySelector("button").getBoundingClientRect();
        return {
          width: metricRect.width, height: metricRect.height,
          value: {left: valueRect.left, right: valueRect.right, top: valueRect.top, bottom: valueRect.bottom},
          button: {left: buttonRect.left, right: buttonRect.right, top: buttonRect.top, bottom: buttonRect.bottom,
            width: buttonRect.width, height: buttonRect.height},
          bounds: {left: metricRect.left, right: metricRect.right, top: metricRect.top, bottom: metricRect.bottom}
        };
      })
    }))
  );
  const inventoryInput = document.querySelector("#inventoryItem");
  const inventoryListbox = document.querySelector("#inventorySuggestions");
  const inventoryStatus = document.querySelector("#inventorySuggestionStatus");
  const inventoryItemId = document.querySelector("#inventoryItemId");
  const inventorySelection = {item: null};
  const inventoryCatalog = [
    {item_id: 123, item_name: "Bronze Sword", tradeable: 1},
    {item_id: 456, item_name: "Iron Sword", tradeable: 1},
    {item_id: 789, item_name: "Swordfish", tradeable: null}
  ];
  initializeInventoryCombobox({
    input: inventoryInput,
    listbox: inventoryListbox,
    status: inventoryStatus,
    itemIdInput: inventoryItemId,
    getCatalog: () => inventoryCatalog,
    onQueryChange: () => {inventorySelection.item = null;},
    onSelect: item => {inventorySelection.item = item;}
  });
  const inventoryKey = key => {
    const event = new KeyboardEvent("keydown", {key, bubbles: true, cancelable: true});
    inventoryInput.dispatchEvent(event);
    return event.defaultPrevented;
  };
  const inventorySearch = value => {
    inventoryInput.value = value;
    inventoryInput.dispatchEvent(new Event("input", {bubbles: true}));
  };
  const inventorySemantics = {
    role: inventoryInput.getAttribute("role"),
    autocomplete: inventoryInput.getAttribute("aria-autocomplete"),
    controlsMatch: inventoryInput.getAttribute("aria-controls") === inventoryListbox.id,
    listboxRole: inventoryListbox.getAttribute("role"),
    expandedInitially: inventoryInput.getAttribute("aria-expanded"),
    hiddenInitially: inventoryListbox.hidden,
    statusRole: inventoryStatus.getAttribute("role"),
    live: inventoryStatus.getAttribute("aria-live")
  };
  inventorySearch("sword");
  const arrowDownPrevented = inventoryKey("ArrowDown");
  const activeOption = inventoryInput.getAttribute("aria-activedescendant");
  const activeOptionSelected = inventoryListbox.querySelector('[aria-selected="true"]')?.id;
  const enterPrevented = inventoryKey("Enter");
  const keyboardSelection = {
    arrowDownPrevented,
    activeOption,
    activeOptionSelected,
    enterPrevented,
    selectedItemId: inventorySelection.item?.item_id ?? null,
    hiddenItemId: inventoryItemId.value,
    expandedAfterEnter: inventoryInput.getAttribute("aria-expanded")
  };
  inventorySearch("sword");
  const unavailableOption = inventoryListbox.children[2];
  const unavailableVisible = unavailableOption.classList.contains("inventory-untradeable");
  unavailableOption.click();
  const pointerSelection = {
    unavailableVisible,
    selectedItemId: inventorySelection.item?.item_id ?? null,
    hiddenItemId: inventoryItemId.value
  };
  inventorySearch("sword");
  inventoryKey("ArrowDown");
  const escapePrevented = inventoryKey("Escape");
  const escapeState = {
    escapePrevented,
    expanded: inventoryInput.getAttribute("aria-expanded"),
    hidden: inventoryListbox.hidden,
    activeDescendant: inventoryInput.getAttribute("aria-activedescendant"),
    selectedItemId: inventorySelection.item?.item_id ?? null,
    query: inventoryInput.value
  };
  inventorySearch("no-such-item");
  const noResultsState = {
    expanded: inventoryInput.getAttribute("aria-expanded"),
    hidden: inventoryListbox.hidden,
    optionCount: inventoryListbox.children.length,
    status: inventoryStatus.textContent
  };
  document.documentElement.setAttribute(
    "data-combobox-results",
    encodeURIComponent(JSON.stringify({
      semantics: inventorySemantics,
      keyboard: keyboardSelection,
      pointer: pointerSelection,
      escape: escapeState,
      noResults: noResultsState
    }))
  );

  const navigationKey = (tab, key) => {
    const event = new KeyboardEvent("keydown", {key, bubbles: true, cancelable: true});
    tab.dispatchEvent(event);
    return event.defaultPrevented;
  };
  const initialNavigation = {
    tabCount: navigationTabs.length,
    panelCount: navigationPanels.length,
    selectedCount: navigationTabs.filter(tab => tab.getAttribute("aria-selected") === "true").length,
    activePanelCount: navigationPanels.filter(panel => panel.classList.contains("active")).length,
    relationsMatch: navigationTabs.every(tab => {
      const panel = document.getElementById(tab.getAttribute("aria-controls"));
      return Boolean(panel && panel.getAttribute("aria-labelledby") === tab.id);
    })
  };
  navigationTabs[0].focus();
  const arrowRightPrevented = navigationKey(navigationTabs[0], "ArrowRight");
  const arrowRight = {
    prevented: arrowRightPrevented,
    focus: document.activeElement.id,
    selected: navigationTabs[0].getAttribute("aria-selected"),
    focusedTabIndex: navigationTabs[1].tabIndex
  };
  const endPrevented = navigationKey(navigationTabs[1], "End");
  const endFocus = {prevented: endPrevented, focus: document.activeElement.id};
  const homePrevented = navigationKey(navigationTabs[5], "Home");
  const homeFocus = {prevented: homePrevented, focus: document.activeElement.id};
  const arrowLeftPrevented = navigationKey(navigationTabs[0], "ArrowLeft");
  const arrowLeftWrap = {prevented: arrowLeftPrevented, focus: document.activeElement.id};

  navigationTabs[4].click();
  const vaultActivation = {
    selected: navigationTabs[4].getAttribute("aria-selected"),
    panelActive: navigationPanels[4].classList.contains("active"),
    selectedCount: navigationTabs.filter(tab => tab.getAttribute("aria-selected") === "true").length,
    activePanelCount: navigationPanels.filter(panel => panel.classList.contains("active")).length,
    loadCount: window.__helmNavigationLoads.vault
  };
  navigationTabs[5].click();
  const inventoryActivation = {
    selected: navigationTabs[5].getAttribute("aria-selected"),
    panelActive: navigationPanels[5].classList.contains("active"),
    selectedCount: navigationTabs.filter(tab => tab.getAttribute("aria-selected") === "true").length,
    activePanelCount: navigationPanels.filter(panel => panel.classList.contains("active")).length,
    loadCount: window.__helmNavigationLoads.inventory
  };
  document.documentElement.setAttribute(
    "data-navigation-results",
    encodeURIComponent(JSON.stringify({
      initial: initialNavigation,
      arrowRight,
      endFocus,
      homeFocus,
      arrowLeftWrap,
      vaultActivation,
      inventoryActivation
    }))
  );

  (() => {
    const ledgerRoot = document.createElement("div");
    ledgerRoot.id = "ledger-focus-test-fixture";
    document.body.append(ledgerRoot);
    const cycleAccordionState = new Map([["cycle-a", "close"]]);
    const cycleCloseDrafts = new Map([
      ["cycle-a", {actual_received_net_gp: "123.45", partial_quantity: "2"}],
      ["cycle-b", {partial_quantity: "4"}]
    ]);
    const cycleEditDrafts = new Map();
    const cycleBuyPlanDrafts = new Map();
    let latestCyclesData = [
      {cycle_id: "cycle-a", key: "close", label: "Close cycle"},
      {cycle_id: "cycle-b", key: "partial", label: "Partial buy"}
    ];
    function add(parent, tag, className, value) {
      const element = document.createElement(tag);
      element.className = className || "";
      if (value !== undefined) element.textContent = value;
      parent.append(element);
      return element;
    }
    function clearCycleDraftFields(cycleId, fields) {
      const draft = cycleCloseDrafts.get(cycleId) || {};
      for (const field of fields) delete draft[field];
      if (Object.keys(draft).length) cycleCloseDrafts.set(cycleId, draft);
      else cycleCloseDrafts.delete(cycleId);
    }
    /* CYCLE_ACCORDION_SOURCE */
    function renderCycles(cycles, {force = false} = {}) {
      const editing = document.activeElement;
      if (!force && editing && ledgerRoot.contains(editing) &&
          ["INPUT", "SELECT", "TEXTAREA", "BUTTON"].includes(editing.tagName)) return;
      ledgerRoot.replaceChildren();
      for (const cycle of cycles) {
        const card = add(ledgerRoot, "article", "card");
        cycleAccordion(card, cycle.cycle_id, cycle.key, cycle.label);
      }
    }
    function getToggle(cycleId, key) {
      return Array.from(ledgerRoot.querySelectorAll(".cycle-accordion .accordion-toggle"))
        .find(button => button.dataset.cycleId === cycleId && button.dataset.accordionKey === key);
    }
    window.__ledgerFocusFixture = {
      focus(cycleId, key) {
        const button = getToggle(cycleId, key);
        if (!button) return false;
        button.focus();
        return document.activeElement === button;
      },
      snapshot(cycleId, key) {
        const button = getToggle(cycleId, key);
        const panel = button?.parentElement.querySelector(".cycle-accordion-content");
        return {
          focused: document.activeElement === button,
          activeElement: document.activeElement?.tagName || null,
          expanded: button?.getAttribute("aria-expanded") || null,
          panelHidden: panel?.hidden ?? null,
          draft: {...(cycleCloseDrafts.get(cycleId) || {})}
        };
      },
      poll() {
        const previousCard = ledgerRoot.firstElementChild;
        const previousFocus = document.activeElement;
        renderCycles(latestCyclesData, {force: false});
        return {
          sameCard: ledgerRoot.firstElementChild === previousCard,
          focusPreserved: document.activeElement === previousFocus
        };
      }
    };
    renderCycles(latestCyclesData, {force: true});
  })();

})();
"""


class HelmTouchTargetBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        configured_browser = os.environ.get("CHROME_BIN")
        candidates = (
            [configured_browser] if configured_browser else []
        ) + [
            "chromium",
            "chromium-browser",
            "google-chrome",
            "google-chrome-stable",
        ]
        cls.browser = next(
            (candidate for candidate in candidates if candidate and (
                pathlib.Path(candidate).is_file() if os.path.isabs(candidate)
                else shutil.which(candidate)
            )),
            None,
        )
        if cls.browser is None:
            raise RuntimeError(
                "A Chromium-compatible browser is required for HELM geometry tests."
            )

        source = HELM_HTML.read_text(encoding="utf-8")
        script_match = re.search(
            r"<script\b[^>]*>(.*?)</script\s*>",
            source,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if script_match is None:
            raise AssertionError("HELM page must contain its inline script.")
        app_script = script_match.group(1)
        function_start = app_script.index("  function initializeInventoryCombobox({")
        function_end = app_script.index(
            "\n  let inventoryLoadInFlight=false;", function_start
        )
        combobox_source = app_script[function_start:function_end]
        navigation_start = app_script.index("  const navigationTabs =")
        navigation_end = app_script.index(
            "\n\n\n  const svgNamespace", navigation_start
        )
        navigation_source = app_script[navigation_start:navigation_end]
        accordion_start = app_script.index("  function cycleAccordion(card,cycleId,key,label) {")
        accordion_end = app_script.index("\n  function kvWithCopy(", accordion_start)
        accordion_source = app_script[accordion_start:accordion_end]
        browser_script = BROWSER_SCRIPT.replace(
            "/* INVENTORY_COMBOBOX_SOURCE */", combobox_source, 1
        ).replace(
            "/* HELM_NAVIGATION_SOURCE */", navigation_source, 1
        ).replace(
            "/* CYCLE_ACCORDION_SOURCE */", accordion_source, 1
        )
        if (
            "/* INVENTORY_COMBOBOX_SOURCE */" in browser_script
            or "/* HELM_NAVIGATION_SOURCE */" in browser_script
        ):
            raise AssertionError("HELM browser fixtures were not initialized.")
        source = re.sub(
            r"<script\b[^>]*>.*?</script\s*>",
            "",
            source,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if source.count("</body>") != 1:
            raise AssertionError("HELM fixture must contain one closing body tag.")

        cls._temporary_directory = tempfile.TemporaryDirectory()
        cls.fixture_path = pathlib.Path(cls._temporary_directory.name) / "helm-touch-targets.html"
        cls.fixture_path.write_text(
            source.replace("</body>", f"<script>{browser_script}</script></body>", 1),
            encoding="utf-8",
        )
        cls._measurements_by_width: dict[int, dict[str, object]] = {}

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temporary_directory.cleanup()

    @staticmethod
    def _read_exact(connection: socket.socket, size: int) -> bytes:
        chunks = bytearray()
        while len(chunks) < size:
            chunk = connection.recv(size - len(chunks))
            if not chunk:
                raise AssertionError("Chromium DevTools WebSocket closed unexpectedly.")
            chunks.extend(chunk)
        return bytes(chunks)

    @classmethod
    def _send_websocket_frame(
        cls, connection: socket.socket, opcode: int, payload: bytes
    ) -> None:
        mask = os.urandom(4)
        length = len(payload)
        if length < 126:
            header = bytes((0x80 | opcode, 0x80 | length))
        elif length <= 65535:
            header = bytes((0x80 | opcode, 0x80 | 126)) + struct.pack("!H", length)
        else:
            header = bytes((0x80 | opcode, 0x80 | 127)) + struct.pack("!Q", length)
        masked = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        connection.sendall(header + mask + masked)

    @classmethod
    def _receive_devtools_message(cls, connection: socket.socket) -> dict[str, object]:
        while True:
            first, second = cls._read_exact(connection, 2)
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack("!H", cls._read_exact(connection, 2))[0]
            elif length == 127:
                length = struct.unpack("!Q", cls._read_exact(connection, 8))[0]
            mask = cls._read_exact(connection, 4) if second & 0x80 else b""
            payload = cls._read_exact(connection, length)
            if mask:
                payload = bytes(
                    value ^ mask[index % 4] for index, value in enumerate(payload)
                )
            if opcode == 0x8:
                raise AssertionError("Chromium DevTools WebSocket closed.")
            if opcode == 0x9:
                cls._send_websocket_frame(connection, 0xA, payload)
                continue
            if opcode == 0x1:
                return json.loads(payload.decode("utf-8"))
            if opcode not in (0x0, 0xA):
                raise AssertionError(f"Unexpected DevTools WebSocket opcode: {opcode}")

    @classmethod
    def _connect_devtools(cls, websocket_url: str) -> socket.socket:
        parsed = urllib.parse.urlsplit(websocket_url)
        connection = socket.create_connection((parsed.hostname, parsed.port), timeout=10)
        connection.settimeout(30)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request_target = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        request = (
            f"GET {request_target} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "Origin: http://localhost\r\n\r\n"
        )
        connection.sendall(request.encode("ascii"))
        response = bytearray()
        while b"\r\n\r\n" not in response:
            chunk = connection.recv(4096)
            if not chunk:
                connection.close()
                raise AssertionError("Chromium rejected the DevTools WebSocket handshake.")
            response.extend(chunk)
        expected_accept = base64.b64encode(
            hashlib.sha1(
                (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")
            ).digest()
        )
        if b" 101 " not in response or expected_accept not in response:
            connection.close()
            raise AssertionError(
                f"Chromium DevTools WebSocket handshake failed: {response[:500]!r}"
            )
        return connection

    @classmethod
    def _send_devtools_command(
        cls,
        connection: socket.socket,
        command_id: int,
        method: str,
        params: dict[str, object] | None = None,
    ) -> dict[str, object]:
        message = {"id": command_id, "method": method, "params": params or {}}
        cls._send_websocket_frame(
            connection, 0x1, json.dumps(message).encode("utf-8")
        )
        while True:
            response = cls._receive_devtools_message(connection)
            if response.get("id") != command_id:
                continue
            if "error" in response:
                raise AssertionError(f"DevTools {method} failed: {response['error']}")
            return response

    @classmethod
    def measure_viewport(cls, width: int) -> dict[str, object]:
        cached = cls._measurements_by_width.get(width)
        if cached is not None:
            return cached

        profile = pathlib.Path(cls._temporary_directory.name) / f"chrome-{width}"
        command = [
            cls.browser,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--disable-background-networking",
            "--disable-extensions",
            "--no-first-run",
            "--no-default-browser-check",
            "--remote-allow-origins=*",
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "about:blank",
        ]
        process = subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        connection: socket.socket | None = None
        try:
            active_port = profile / "DevToolsActivePort"
            startup_deadline = time.monotonic() + 20
            last_startup_error: Exception | None = None
            targets: list[dict[str, object]] | None = None
            while time.monotonic() < startup_deadline:
                if process.poll() is not None:
                    raise AssertionError(
                        f"Chromium exited before DevTools started at {width}px."
                    )
                try:
                    port_lines = active_port.read_text(encoding="utf-8").splitlines()
                    if not port_lines:
                        raise ValueError("DevToolsActivePort was created but empty.")
                    port = int(port_lines[0])
                    if not 1 <= port <= 65535:
                        raise ValueError(f"Invalid Chromium DevTools port: {port}.")
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/json/list", timeout=2
                    ) as response:
                        payload = json.load(response)
                    if not isinstance(payload, list):
                        raise ValueError("Chromium DevTools target list is not an array.")
                    targets = payload
                    break
                except (OSError, ValueError, urllib.error.URLError) as exc:
                    last_startup_error = exc
                    time.sleep(0.1)

            if targets is None:
                raise AssertionError(
                    "Chromium DevTools endpoint did not become ready "
                    f"at {width}px: {last_startup_error!r}"
                ) from last_startup_error

            page = next(
                (target for target in targets if target.get("type") == "page"),
                None,
            )
            if page is None:
                raise AssertionError("Chromium did not expose a page target.")

            websocket_url = page.get("webSocketDebuggerUrl")
            if not isinstance(websocket_url, str):
                raise AssertionError("Chromium page target has no DevTools WebSocket URL.")
            websocket_deadline = time.monotonic() + 5
            while True:
                try:
                    connection = cls._connect_devtools(websocket_url)
                    break
                except OSError as exc:
                    if process.poll() is not None or time.monotonic() >= websocket_deadline:
                        raise AssertionError(
                            f"Chromium DevTools WebSocket was not ready at {width}px: {exc!r}"
                        ) from exc
                    time.sleep(0.1)
            cls._send_devtools_command(connection, 1, "Page.enable")
            cls._send_devtools_command(
                connection,
                2,
                "Emulation.setDeviceMetricsOverride",
                {
                    "width": width,
                    "height": 1000,
                    "deviceScaleFactor": 1,
                    "mobile": True,
                },
            )
            cls._send_devtools_command(
                connection,
                3,
                "Page.navigate",
                {"url": cls.fixture_path.as_uri()},
            )

            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                event = cls._receive_devtools_message(connection)
                if event.get("method") == "Page.loadEventFired":
                    break
            else:
                raise AssertionError(
                    f"Timed out loading HELM fixture at viewport {width}px."
                )

            evaluation = cls._send_devtools_command(
                connection,
                4,
                "Runtime.evaluate",
                {
                    "expression": (
                        "document.documentElement.getAttribute('data-touch-results')"
                    ),
                    "returnByValue": True,
                },
            )
            value = (
                evaluation.get("result", {})
                .get("result", {})
                .get("value")
            )
            if not isinstance(value, str):
                raise AssertionError(
                    f"Chromium did not return geometry data at viewport {width}px."
                )

            measurements = json.loads(urllib.parse.unquote(value))
            combobox_evaluation = cls._send_devtools_command(
                connection,
                5,
                "Runtime.evaluate",
                {
                    "expression": (
                        "document.documentElement.getAttribute('data-combobox-results')"
                    ),
                    "returnByValue": True,
                },
            )
            combobox_value = (
                combobox_evaluation.get("result", {})
                .get("result", {})
                .get("value")
            )
            if not isinstance(combobox_value, str):
                raise AssertionError(
                    f"Chromium did not return combobox state at viewport {width}px."
                )
            measurements["combobox"] = json.loads(
                urllib.parse.unquote(combobox_value)
            )
            navigation_evaluation = cls._send_devtools_command(
                connection,
                6,
                "Runtime.evaluate",
                {
                    "expression": (
                        "document.documentElement.getAttribute('data-navigation-results')"
                    ),
                    "returnByValue": True,
                },
            )
            navigation_value = (
                navigation_evaluation.get("result", {})
                .get("result", {})
                .get("value")
            )
            if not isinstance(navigation_value, str):
                raise AssertionError(
                    f"Chromium did not return navigation state at viewport {width}px."
                )
            measurements["navigation"] = json.loads(
                urllib.parse.unquote(navigation_value)
            )
            if width == 390:
                def evaluate(command_id: int, expression: str):
                    response = cls._send_devtools_command(
                        connection,
                        command_id,
                        "Runtime.evaluate",
                        {"expression": expression, "returnByValue": True},
                    )
                    value = response.get("result", {}).get("result", {}).get("value")
                    if value is None:
                        raise AssertionError(f"Chromium did not return Ledger focus data: {response}")
                    return value

                def press_enter(command_id: int) -> None:
                    events = (
                        {
                            "type": "rawKeyDown",
                            "key": "Enter",
                            "code": "Enter",
                            "windowsVirtualKeyCode": 13,
                            "nativeVirtualKeyCode": 13,
                        },
                        {
                            "type": "char",
                            "key": "Enter",
                            "code": "Enter",
                            "text": "\r",
                            "unmodifiedText": "\r",
                            "windowsVirtualKeyCode": 13,
                            "nativeVirtualKeyCode": 13,
                        },
                        {
                            "type": "keyUp",
                            "key": "Enter",
                            "code": "Enter",
                            "windowsVirtualKeyCode": 13,
                            "nativeVirtualKeyCode": 13,
                        },
                    )
                    for offset, params in enumerate(events):
                        cls._send_devtools_command(
                            connection,
                            command_id + offset,
                            "Input.dispatchKeyEvent",
                            params,
                        )

                initial_focus = evaluate(
                    7, "window.__ledgerFocusFixture.focus('cycle-a', 'close')"
                )
                press_enter(8)
                collapsed = evaluate(
                    11, "window.__ledgerFocusFixture.snapshot('cycle-a', 'close')"
                )
                evaluate(12, "window.__ledgerFocusFixture.focus('cycle-a', 'close')")
                press_enter(13)
                expanded = evaluate(
                    16, "window.__ledgerFocusFixture.snapshot('cycle-a', 'close')"
                )
                evaluate(17, "window.__ledgerFocusFixture.focus('cycle-b', 'partial')")
                press_enter(18)
                other_cycle_expanded = evaluate(
                    21, "window.__ledgerFocusFixture.snapshot('cycle-b', 'partial')"
                )
                poll = evaluate(22, "window.__ledgerFocusFixture.poll()")
                press_enter(23)
                other_cycle_collapsed = evaluate(
                    26, "window.__ledgerFocusFixture.snapshot('cycle-b', 'partial')"
                )
                measurements["ledgerFocus"] = {
                    "initialFocus": initial_focus,
                    "collapsed": collapsed,
                    "expanded": expanded,
                    "otherCycleExpanded": other_cycle_expanded,
                    "poll": poll,
                    "otherCycleCollapsed": other_cycle_collapsed,
                }

            cls._measurements_by_width[width] = measurements
            return measurements
        finally:
            if connection is not None:
                connection.close()
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)

    def test_vault_ranking_switches_to_cards_at_content_width(self) -> None:
        for width in VIEWPORT_WIDTHS:
            with self.subTest(viewport_width=width):
                result = self.measure_viewport(width)
                self.assertEqual(result["clientWidth"], width)
                self.assertEqual(result["rankingTableDisplay"], "block")
                self.assertEqual(result["rankingFieldCount"], 9)

    def test_interactive_targets_are_at_least_44_by_44_css_pixels(self) -> None:
        for width in VIEWPORT_WIDTHS:
            with self.subTest(viewport_width=width):
                result = self.measure_viewport(width)
                self.assertEqual(result["viewportWidth"], width)
                self.assertEqual(result["clientWidth"], width)
                self.assertEqual(result["missing"], [])

                measurements = result["measurements"]
                undersized = [
                    item for item in measurements
                    if item["width"] < 44 or item["height"] < 44
                ]
                self.assertEqual(
                    undersized,
                    [],
                    f"Undersized targets at {width}px: {undersized}",
                )
                blocked = [item for item in measurements if not item["hitTest"]]
                self.assertEqual(
                    blocked,
                    [],
                    f"Targets obscured at {width}px: {blocked}",
                )

    def test_opportunity_metric_copy_actions_do_not_overlap_values(self) -> None:
        for width in VIEWPORT_WIDTHS:
            with self.subTest(viewport_width=width):
                result = self.measure_viewport(width)
                self.assertEqual(len(result["opportunityMetrics"]), 9)
                for metric in result["opportunityMetrics"]:
                    value = metric["value"]
                    button = metric["button"]
                    bounds = metric["bounds"]
                    self.assertGreaterEqual(button["width"], 44)
                    self.assertGreaterEqual(button["height"], 44)
                    self.assertGreaterEqual(button["left"], bounds["left"])
                    self.assertLessEqual(button["right"], bounds["right"])
                    self.assertGreaterEqual(button["top"], bounds["top"])
                    self.assertLessEqual(button["bottom"], bounds["bottom"])
                    overlaps = (
                        min(value["right"], button["right"]) > max(value["left"], button["left"]) + 0.5
                        and min(value["bottom"], button["bottom"]) > max(value["top"], button["top"]) + 0.5
                    )
                    self.assertFalse(overlaps, f"Metric value overlaps copy action at {width}px: {metric}")

    def test_inventory_combobox_exposes_accessible_keyboard_and_pointer_states(self) -> None:
        result = self.measure_viewport(390)
        combobox = result["combobox"]
        semantics = combobox["semantics"]
        self.assertEqual(semantics["role"], "combobox")
        self.assertEqual(semantics["autocomplete"], "list")
        self.assertTrue(semantics["controlsMatch"])
        self.assertEqual(semantics["listboxRole"], "listbox")
        self.assertEqual(semantics["expandedInitially"], "false")
        self.assertTrue(semantics["hiddenInitially"])
        self.assertEqual(semantics["statusRole"], "status")
        self.assertEqual(semantics["live"], "polite")

        keyboard = combobox["keyboard"]
        self.assertTrue(keyboard["arrowDownPrevented"])
        self.assertEqual(keyboard["activeOption"], keyboard["activeOptionSelected"])
        self.assertTrue(keyboard["enterPrevented"])
        self.assertEqual(keyboard["selectedItemId"], 123)
        self.assertEqual(keyboard["hiddenItemId"], "123")
        self.assertEqual(keyboard["expandedAfterEnter"], "false")

        pointer = combobox["pointer"]
        self.assertTrue(pointer["unavailableVisible"])
        self.assertEqual(pointer["selectedItemId"], 789)
        self.assertEqual(pointer["hiddenItemId"], "789")

        escape = combobox["escape"]
        self.assertTrue(escape["escapePrevented"])
        self.assertEqual(escape["expanded"], "false")
        self.assertTrue(escape["hidden"])
        self.assertIsNone(escape["activeDescendant"])
        self.assertIsNone(escape["selectedItemId"])
        self.assertEqual(escape["query"], "sword")

        no_results = combobox["noResults"]
        self.assertEqual(no_results["expanded"], "false")
        self.assertTrue(no_results["hidden"])
        self.assertEqual(no_results["optionCount"], 0)
        self.assertEqual(no_results["status"], "Brak pasujących przedmiotów.")

    def test_navigation_exposes_accessible_tabs_and_real_chromium_keyboard_behavior(self) -> None:
        navigation = self.measure_viewport(390)["navigation"]
        initial = navigation["initial"]
        self.assertEqual(initial["tabCount"], 6)
        self.assertEqual(initial["panelCount"], 6)
        self.assertEqual(initial["selectedCount"], 1)
        self.assertEqual(initial["activePanelCount"], 1)
        self.assertTrue(initial["relationsMatch"])

        arrow_right = navigation["arrowRight"]
        self.assertTrue(arrow_right["prevented"])
        self.assertEqual(arrow_right["focus"], "tab-ledger")
        self.assertEqual(arrow_right["selected"], "true")
        self.assertEqual(arrow_right["focusedTabIndex"], 0)

        self.assertTrue(navigation["endFocus"]["prevented"])
        self.assertEqual(navigation["endFocus"]["focus"], "tab-inventory")
        self.assertTrue(navigation["homeFocus"]["prevented"])
        self.assertEqual(navigation["homeFocus"]["focus"], "tab-opportunities")
        self.assertTrue(navigation["arrowLeftWrap"]["prevented"])
        self.assertEqual(navigation["arrowLeftWrap"]["focus"], "tab-inventory")

        vault = navigation["vaultActivation"]
        self.assertEqual(vault["selected"], "true")
        self.assertTrue(vault["panelActive"])
        self.assertEqual(vault["selectedCount"], 1)
        self.assertEqual(vault["activePanelCount"], 1)
        self.assertEqual(vault["loadCount"], 1)

        inventory = navigation["inventoryActivation"]
        self.assertEqual(inventory["selected"], "true")
        self.assertTrue(inventory["panelActive"])
        self.assertEqual(inventory["selectedCount"], 1)
        self.assertEqual(inventory["activePanelCount"], 1)
        self.assertEqual(inventory["loadCount"], 1)

    def test_interactive_groups_keep_eight_pixel_gaps_without_overlap(self) -> None:
        for width in VIEWPORT_WIDTHS:
            with self.subTest(viewport_width=width):
                result = self.measure_viewport(width)
                missing_groups = [
                    group["name"] for group in result["groups"] if group["missing"]
                ]
                self.assertEqual(missing_groups, [])
                underspaced = [
                    {
                        "group": group["name"],
                        "gaps": [
                            round(gap, 2) for gap in group["gaps"] if gap < 8
                        ],
                    }
                    for group in result["groups"]
                    if any(gap < 8 for gap in group["gaps"])
                ]
                self.assertEqual(
                    underspaced,
                    [],
                    f"Touch target spacing below 8px at {width}px: {underspaced}",
                )
                self.assertEqual(
                    result["collisions"],
                    [],
                    f"Overlapping touch targets at {width}px: {result['collisions']}",
                )


    
    def test_inventory_cards_reflow_without_horizontal_overflow(self) -> None:
        for width in VIEWPORT_WIDTHS:
            with self.subTest(viewport_width=width):
                result = self.measure_viewport(width)
                card = result["inventoryCard"]
                self.assertEqual(card["metricCount"], 4)
                self.assertLessEqual(
                    card["scrollWidth"],
                    card["clientWidth"] + 1,
                    f"Inventory card overflows horizontally at {width}px: {card}",
                )
                self.assertEqual(
                    card["overflowingChildren"],
                    [],
                    f"Inventory card content escaped its bounds at {width}px: {card}",
                )

    def test_ledger_accordion_preserves_keyboard_focus_across_dom_replacements(self) -> None:
        result = self.measure_viewport(390)["ledgerFocus"]
        self.assertTrue(result["initialFocus"])

        collapsed = result["collapsed"]
        self.assertTrue(collapsed["focused"])
        self.assertEqual(collapsed["activeElement"], "BUTTON")
        self.assertEqual(collapsed["expanded"], "false")
        self.assertTrue(collapsed["panelHidden"])
        self.assertNotIn("actual_received_net_gp", collapsed["draft"])
        self.assertEqual(collapsed["draft"]["partial_quantity"], "2")

        expanded = result["expanded"]
        self.assertTrue(expanded["focused"])
        self.assertEqual(expanded["expanded"], "true")
        self.assertFalse(expanded["panelHidden"])

        other_cycle = result["otherCycleExpanded"]
        self.assertTrue(other_cycle["focused"])
        self.assertEqual(other_cycle["expanded"], "true")
        self.assertFalse(other_cycle["panelHidden"])

        self.assertTrue(result["poll"]["sameCard"])
        self.assertTrue(result["poll"]["focusPreserved"])

        other_cycle_collapsed = result["otherCycleCollapsed"]
        self.assertTrue(other_cycle_collapsed["focused"])
        self.assertEqual(other_cycle_collapsed["expanded"], "false")
        self.assertTrue(other_cycle_collapsed["panelHidden"])


if __name__ == "__main__":
    unittest.main()

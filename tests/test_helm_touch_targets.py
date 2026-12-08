from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
HELM_HTML = REPOSITORY_ROOT / "tools" / "helm.html"
VIEWPORT_WIDTHS = (360, 390, 559, 760, 1280)

BROWSER_SCRIPT = r"""
(() => {
  const fixture = document.createElement("div");
  fixture.id = "touch-target-test-fixture";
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
  // Keep the transient toast in normal flow so it cannot cover unrelated controls.
  fixture.querySelector(".toast").style.setProperty("position", "static", "important");
  fixture.querySelector(".toast").style.setProperty("inset", "auto", "important");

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
      measurements,
      missing,
      groups,
      collisions
    }))
  );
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
            source.replace("</body>", f"<script>{BROWSER_SCRIPT}</script></body>", 1),
            encoding="utf-8",
        )
        cls._measurements_by_width: dict[int, dict[str, object]] = {}

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temporary_directory.cleanup()

    @classmethod
    def measure_viewport(cls, width: int) -> dict[str, object]:
        cached = cls._measurements_by_width.get(width)
        if cached is not None:
            return cached

        command = [
            cls.browser,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--disable-background-networking",
            "--disable-extensions",
            "--hide-scrollbars",
            # Headless Chromium enforces a 500px minimum physical window width.
            # A 2x device scale factor maps the physical window back to CSS pixels.
            "--force-device-scale-factor=2",
            f"--window-size={width * 2},{2000}",
            "--virtual-time-budget=2000",
            "--dump-dom",
            cls.fixture_path.as_uri(),
        ]
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=45,
        )
        if result.returncode != 0:
            raise AssertionError(
                f"Chromium failed at viewport {width}px: {result.stderr[-2000:]}"
            )

        match = re.search(
            r'data-touch-results="([^"]+)"',
            result.stdout,
        )
        if match is None:
            raise AssertionError(
                f"Chromium did not return geometry data at viewport {width}px."
            )

        measurements = json.loads(urllib.parse.unquote(match.group(1)))
        cls._measurements_by_width[width] = measurements
        return measurements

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


if __name__ == "__main__":
    unittest.main()

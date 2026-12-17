from __future__ import annotations

import json
import pathlib
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Browser, Page, sync_playwright

REPOSITORY_ROOT = pathlib.Path(__file__).resolve().parents[1]
HELM_HTML = REPOSITORY_ROOT / "tools" / "helm.html"
ARTIFACT_DIRECTORY = REPOSITORY_ROOT / "artifacts" / "helm-browser"
BROWSER_ENGINES = ("chromium", "firefox", "webkit")
VIEWPORT_WIDTHS = (360, 390, 559, 560, 620, 760, 1024, 1280, 1600)
RESPONSIVE_VIEW_IDS = ("opportunities", "ledger", "status", "accounts", "vault", "inventory")

CYCLE_FIXTURE = {
    "cycle_id": "cycle-a",
    "item_name": "Bronze Sword",
    "opportunity_id": "flipper:123",
    "scanner": "flipper",
    "account_id": "main",
    "status": "ACTIVE",
    "phase": "BUY",
    "quantity": 10,
    "filled_quantity": 0,
    "actual_cost_gp": None,
    "buy_unit_price_gp": None,
    "break_even_sell_unit_gp": None,
    "started_at": "2026-12-08T10:00:00+00:00",
    "reserved_slots": 1,
}

DASHBOARD_FIXTURE = {
    "accounts": [
        {
            "account_id": "main", "label": "Konto główne", "max_slots": 6,
            "budget_gp": "10000000", "occupied_slots": 2, "available_slots": 4,
            "free_slots": 4, "free_budget_gp": "9500000", "free_budget_label": "9.5M",
        },
        {
            "account_id": "alt1", "label": "Konto dodatkowe 1", "max_slots": 3,
            "budget_gp": "5000000", "occupied_slots": 1, "available_slots": 2,
            "free_slots": 2, "free_budget_gp": "4750000", "free_budget_label": "4.75M",
        },
        {
            "account_id": "alt2", "label": "Konto dodatkowe 2", "max_slots": 3,
            "budget_gp": "2000000", "occupied_slots": 0, "available_slots": 3,
            "free_slots": 3, "free_budget_gp": "2000000", "free_budget_label": "2M",
        },
    ],
    "opportunities": [
        {
            "opportunity_id": "flipper:8",
            "item_id": 8,
            "name": "Redwood plank",
            "scanner": "flipper",
            "captured_at": "2026-12-17T17:00:00+00:00",
            "sell_tax_percentage": "5",
            "visible_ask_levels": [{"price": "10.5", "quantity": "50"}],
            "visible_bid_levels": [{"price": "12", "quantity": "50"}],
            "sizing": {
                "main": {
                    "max_qty": 50, "optimal_qty": 50, "free_slots": 4,
                    "profitable": True, "sizable": True, "quantity_kind": "items",
                    "optimal_net_profit_gp": "13.575", "optimal_invested_gp": "42",
                    "optimal_net_revenue_gp": "55.575",
                    "buy_unit_price_gp": "8.4", "sell_unit_price_gp": "11.7",
                },
                "alt1": {
                    "max_qty": 25, "optimal_qty": 25, "free_slots": 2,
                    "profitable": True, "sizable": True, "quantity_kind": "items",
                    "optimal_net_profit_gp": "6.7875", "optimal_invested_gp": "21",
                    "optimal_net_revenue_gp": "27.7875",
                    "buy_unit_price_gp": "8.4", "sell_unit_price_gp": "11.7",
                },
                "alt2": {
                    "max_qty": 10, "optimal_qty": 10, "free_slots": 3,
                    "profitable": True, "sizable": True, "quantity_kind": "items",
                    "optimal_net_profit_gp": "2.715", "optimal_invested_gp": "8.4",
                    "optimal_net_revenue_gp": "11.115",
                    "buy_unit_price_gp": "8.4", "sell_unit_price_gp": "11.7",
                },
            },
        },
    ],
    "cycles": [CYCLE_FIXTURE],
    "scan_runs": [
        {
            "scanner": "flipper",
            "captured_at": "2026-12-17T17:00:00+00:00",
            "metrics": {
                "wall_time_s": "1.25", "http_requests_made": 14, "cache_hits": 12,
                "funnel_kept": 5, "funnel_rejected": 2, "http_429_count": 0,
                "batch_diagnostics": [],
            },
        }
    ],
    "last_scan_at": "2026-12-17T17:00:00+00:00",
    "cache": {"requests_in_window": 4, "cached_books": 12, "active_leases": 0},
    "market_history": {
        "status": "ok", "price_history_rows": 1532,
        "last_price_at": "2026-12-17T16:59:00+00:00", "market_depth_rows": 248,
    },
    "services": [
        {
            "unit": "idleclans-market-scanner.service", "type": "oneshot",
            "active_state": "inactive", "sub_state": "dead",
            "timer_active_state": "active", "timer_sub_state": "waiting",
            "last_run_at": "2026-12-17T16:00:00+00:00",
            "last_run_finished_at": "2026-12-17T16:00:02+00:00",
            "timer_next_elapse": "2026-12-17T17:00:00+00:00",
            "timer_last_trigger": "2026-12-17T16:00:00+00:00",
            "result": "success", "exec_main_status": "0",
        }
    ],
    "refresh": {
        "state": "idle", "retry_after_seconds": 0,
        "started_at": 1797523200, "finished_at": 1797523202, "message": "Skan zakończony",
    },
    "process_rss_mb": 42.5,
    "process_rss_target_mb": 60,
}

INVENTORY_FIXTURE = {
    "items": [
        {
            "item_id": 123, "item_name": "Bronze Sword", "quantity": 25,
            "tradeable": True, "catalog_known": True, "profile": "BALANCED",
            "data_status": "OK", "history_status": "OK", "trend_status": "UP",
            "trend_change_pct": "3.5", "history_coverage_days": "7",
            "recent_bucket_mean_gross_gp": "120", "prior_bucket_mean_gross_gp": "110",
            "bid_unit_net_gp": "95", "listing_quote_gross_gp": "130",
            "coverage_ratio": "0.6", "recommended_action": "SELL_NOW",
            "decision_quality": "HIGH",
            "reason_codes": ["BID_COVERAGE_AND_NET_PRICE_ACCEPTABLE"],
            "covered_quantity": 15, "uncovered_quantity": 10,
            "quick_liquidation_covered_net_gp": "1400", "net_now_gp": "1400",
            "historical_bucket_mean_gross_gp": "120",
            "historical_bucket_mean_net_gp": "114",
            "estimated_patient_net_gp": "2500", "trade_volume_1d": "100",
            "observed_competitive_ask_gp": "125", "book_status": "fresh",
            "book_age_seconds": 45, "q_sellable": 15, "samples": 30,
        }
    ],
    "catalog": [
        {"item_id": 123, "item_name": "Bronze Sword", "tradeable": 1, "discontinued": 0},
        {"item_id": 456, "item_name": "Iron Sword", "tradeable": 1, "discontinued": 0},
        {"item_id": 789, "item_name": "Swordfish", "tradeable": None, "discontinued": 0},
    ],
    "tax_rate": "0.05",
    "tax_source": "api",
    "tax_fetched_at": "2026-12-17T17:00:00+00:00",
    "quick_liquidation_covered_net_gp": "1400",
    "estimated_patient_net_gp": "2500",
    "net_sales_receipts_gp": "250",
    "net_now_gp": "1400",
    "potential_p75_gp": "2500",
    "realized_gp": "250",
    "covered_quantity": 15,
    "stock_quantity": 25,
    "leader": {"item_name": "Bronze Sword"},
    "slots": {
        "slots_unavailable": False,
        "accounts": [
            {"free": 4, "max": 6}, {"free": 2, "max": 3}, {"free": 3, "max": 3}
        ],
    },
    "book_ttl_seconds": 900,
}

ANALYTICS_FIXTURE = {
    "kpi": {"total_closed_count": 3, "total_net_profit_gp": "102677.08"},
    "operational_counts": {},
    "by_source": {},
    "by_account": [],
    "top_items": [
        {
            "item_id": 26, "item_name": "Mahogany plank",
            "cycles_count": 16, "uncosted_cycles_count": 2, "total_qty": 171828,
            "total_net_proceeds_gp": "72610000", "uncosted_net_proceeds_gp": "3950000",
            "net_profit_gp": "102677.08", "weighted_roi_pct": "130.47",
            "avg_gp_per_slot_hour": "102677.08", "slot_hours_missing_cycles_count": 0,
        },
        {
            "item_id": 25, "item_name": "Teak plank",
            "cycles_count": 14, "uncosted_cycles_count": 4, "total_qty": 106000,
            "total_net_proceeds_gp": "40410000", "uncosted_net_proceeds_gp": "8290000",
            "net_profit_gp": "53760.37", "weighted_roi_pct": "306.19",
            "avg_gp_per_slot_hour": "53760.37", "slot_hours_missing_cycles_count": 1,
        },
        {
            "item_id": 156, "item_name": "Cooked anglerfish",
            "cycles_count": 5, "uncosted_cycles_count": 0, "total_qty": 20208,
            "total_net_proceeds_gp": "14350000", "uncosted_net_proceeds_gp": "0",
            "net_profit_gp": "85493.36", "weighted_roi_pct": "154.72",
            "avg_gp_per_slot_hour": "85493.36", "slot_hours_missing_cycles_count": 0,
        },
    ],
    "daily_series": [],
}


class HelmFixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/helm":
            self.send_error(404)
            return

        content = HELM_HTML.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, _format: str, *_args: object) -> None:
        return


def _route_fixture_api(
    route: Any,
    local_host: str,
    api_requests: list[str],
    external_requests: list[str],
) -> None:
    request = route.request
    parsed = urlsplit(request.url)
    if parsed.netloc != local_host:
        external_requests.append(request.url)
        route.abort()
        return

    if not parsed.path.startswith("/api/"):
        route.continue_()
        return

    api_requests.append(f"{request.method} {parsed.path}")
    if request.method == "GET" and parsed.path == "/api/dashboard":
        route.fulfill(json=DASHBOARD_FIXTURE)
    elif request.method == "GET" and parsed.path == "/api/inventory":
        route.fulfill(json=INVENTORY_FIXTURE)
    elif request.method == "GET" and parsed.path == "/api/analytics":
        route.fulfill(json=ANALYTICS_FIXTURE)
    elif request.method == "GET" and parsed.path == "/api/refresh":
        route.fulfill(json={"state": "idle", "retry_after_seconds": 0})
    else:
        route.fulfill(
            status=404,
            json={"detail": f"Unexpected fixture request: {request.method} {parsed.path}"},
        )


def _capture_failure(
    browser_name: str,
    page: Page,
    context: Any,
    api_requests: list[str],
    external_requests: list[str],
    error: Exception,
) -> None:
    ARTIFACT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    screenshot_path = ARTIFACT_DIRECTORY / f"{browser_name}-failure.png"
    trace_path = ARTIFACT_DIRECTORY / f"{browser_name}-trace.zip"
    report_path = ARTIFACT_DIRECTORY / f"{browser_name}-report.json"

    try:
        page.screenshot(path=str(screenshot_path), full_page=True)
    except Exception:
        screenshot_path = pathlib.Path("")

    try:
        context.tracing.stop(path=str(trace_path))
    except Exception:
        trace_path = pathlib.Path("")

    report = {
        "browser": browser_name,
        "test": "test_helm_real_browser_contract",
        "error": repr(error),
        "url": page.url,
        "viewport": page.evaluate(
            "() => ({width: window.innerWidth, height: window.innerHeight})"
        ),
        "api_requests": api_requests,
        "blocked_external_requests": external_requests,
        "screenshot": screenshot_path.name if screenshot_path.name else None,
        "trace": trace_path.name if trace_path.name else None,
    }
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")


@pytest.mark.parametrize("browser_name", BROWSER_ENGINES)
def test_helm_real_browser_contract(browser_name: str) -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), HelmFixtureHandler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    local_host = f"127.0.0.1:{server.server_port}"
    fixture_url = f"http://{local_host}/helm"
    api_requests: list[str] = []
    external_requests: list[str] = []
    browser: Browser | None = None

    try:
        with sync_playwright() as playwright:
            browser_type = getattr(playwright, browser_name)
            browser = browser_type.launch(headless=True)
            context = browser.new_context(
                viewport={"width": 390, "height": 844},
                reduced_motion="reduce",
            )
            context.tracing.start(screenshots=True, snapshots=True, sources=True)
            page = context.new_page()
            page.clock.install()
            page.route(
                "**/*",
                lambda route: _route_fixture_api(
                    route, local_host, api_requests, external_requests
                ),
            )

            try:
                with page.expect_response(
                    lambda response: urlsplit(response.url).path == "/api/inventory"
                ) as initial_inventory_response:
                    page.goto(fixture_url, wait_until="domcontentloaded")
                assert initial_inventory_response.value.status == 200
                page.locator(
                    '#cycleList .accordion-toggle[data-accordion-key="edit-buy-plan"]'
                ).wait_for(state="attached")

                opportunities_tab = page.locator("#tab-opportunities")
                opportunities_tab.focus()
                page.keyboard.press("ArrowRight")
                assert page.evaluate("document.activeElement.id") == "tab-ledger"

                page.get_by_role("tab", name="Ledger cykli").click()
                accordion = page.get_by_role("button", name="Korekta planu BUY")
                accordion.focus()
                page.keyboard.press("Enter")
                accordion = page.get_by_role("button", name="Korekta planu BUY")
                assert accordion.get_attribute("aria-expanded") == "true"
                assert page.locator(
                    "#cycleList .accordion-toggle[data-accordion-key='edit-buy-plan']"
                ).evaluate("(element) => document.activeElement === element")

                quantity_input = page.locator("#buy-plan-qty-cycle-a")
                quantity_input.fill("17")
                with page.expect_response(
                    lambda response: urlsplit(response.url).path == "/api/dashboard"
                ) as first_poll_response:
                    page.clock.fast_forward(15_000)
                assert first_poll_response.value.status == 200
                page.clock.run_for(1)
                assert "wstrzymuję sweep" in page.locator("#cycleList").get_attribute("title")
                assert quantity_input.input_value() == "17"
                assert quantity_input.evaluate("(element) => document.activeElement === element")

                page.locator("#tab-status").focus()
                with page.expect_response(
                    lambda response: urlsplit(response.url).path == "/api/dashboard"
                ) as second_poll_response:
                    page.clock.fast_forward(15_000)
                assert second_poll_response.value.status == 200
                page.clock.run_for(1)
                assert page.locator("#buy-plan-qty-cycle-a").input_value() == "17"
                assert page.locator(
                    '#cycleList .accordion-toggle[data-accordion-key="edit-buy-plan"]'
                ).get_attribute("aria-expanded") == "true"

                with page.expect_response(
                    lambda response: urlsplit(response.url).path == "/api/inventory"
                ) as inventory_refresh_response:
                    page.get_by_role("tab", name="Ładownia").click()
                assert inventory_refresh_response.value.status == 200
                page.locator("#inventoryTax").filter(has_text="API").wait_for(state="visible")
                inventory_input = page.locator("#inventoryItem")
                inventory_input.fill("sword")
                page.locator("#inventorySuggestions:not([hidden])").wait_for()
                page.keyboard.press("ArrowDown")
                active_option = inventory_input.get_attribute("aria-activedescendant")
                assert active_option == page.locator(
                    '#inventorySuggestions [aria-selected="true"]'
                ).get_attribute("id")
                page.keyboard.press("Enter")
                assert inventory_input.input_value() == "Bronze Sword"
                assert page.locator("#inventoryItemId").input_value() == "123"
                assert page.locator("#inventorySuggestions").evaluate(
                    "(element) => element.hidden"
                )

                with page.expect_response(
                    lambda response: urlsplit(response.url).path == "/api/analytics"
                ) as analytics_response:
                    page.get_by_role("tab", name="Skarbiec Skippy'ego").click()
                assert analytics_response.value.status == 200
                page.locator(".vault-table tbody tr").first.wait_for()
                assert page.locator(".vault-table tbody tr").count() == 3

                for view_id in RESPONSIVE_VIEW_IDS:
                    tab = page.locator(f"#tab-{view_id}")
                    if view_id == "vault":
                        with page.expect_response(
                            lambda response: urlsplit(response.url).path == "/api/analytics"
                        ) as view_response:
                            tab.click()
                        assert view_response.value.status == 200
                    elif view_id == "inventory":
                        with page.expect_response(
                            lambda response: urlsplit(response.url).path == "/api/inventory"
                        ) as view_response:
                            tab.click()
                        assert view_response.value.status == 200
                    else:
                        tab.click()

                    panel = page.locator(f"#{view_id}")
                    panel.wait_for(state="visible")
                    assert tab.get_attribute("aria-selected") == "true"
                    for width in VIEWPORT_WIDTHS:
                        page.set_viewport_size({"width": width, "height": 844})
                        geometry = page.evaluate(
                            """() => {
                              const panel = document.querySelector("main [role='tabpanel'].active");
                              const panelRect = panel.getBoundingClientRect();
                              const controls = Array.from(document.querySelectorAll(
                                'button, summary, input:not([type="checkbox"]):not([type="hidden"]), select'
                              )).filter(element => {
                                const collapsedDetails = element.closest("details:not([open])");
                                const isVisibleSummary = collapsedDetails &&
                                  element.tagName === "SUMMARY" &&
                                  collapsedDetails.querySelector(":scope > summary") === element;
                                return (!collapsedDetails || isVisibleSummary) &&
                                  element.getClientRects().length > 0 &&
                                  getComputedStyle(element).visibility !== "hidden";
                              });
                              const measurements = controls.map(element => {
                                element.scrollIntoView({block: "center", inline: "nearest"});
                                const rect = element.getBoundingClientRect();
                                const hit = document.elementFromPoint(
                                  rect.left + rect.width / 2,
                                  rect.top + rect.height / 2
                                );
                                return {
                                  selector: element.id || element.getAttribute("aria-label") || element.tagName,
                                  width: rect.width,
                                  height: rect.height,
                                  hitTest: Boolean(hit && (hit === element || element.contains(hit)))
                                };
                              });
                              const rects = elements => Array.from(elements).map(element =>
                                element.getBoundingClientRect()
                              );
                              const overlaps = bounds => {
                                const collisions = [];
                                for (let left = 0; left < bounds.length; left += 1) {
                                  for (let right = left + 1; right < bounds.length; right += 1) {
                                    const a = bounds[left];
                                    const b = bounds[right];
                                    if (
                                      Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
                                      Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5
                                    ) collisions.push([left, right]);
                                  }
                                }
                                return collisions;
                              };
                              const navCollisions = overlaps(rects(
                                document.querySelectorAll("nav [role='tab']")
                              ));
                              const headChildren = rects(
                                document.querySelectorAll("header .head > div")
                              );
                              const form = panel.querySelector("#inventoryForm");
                              const ranking = panel.querySelector(".vault-table");
                              const rankingWrap = panel.querySelector(".vault-table-wrap");
                              const rankingCells = Array.from(
                                ranking?.querySelectorAll("tbody td") || []
                              );
                              const rankingLabels = rankingCells.map(cell =>
                                getComputedStyle(cell, "::before").content
                              );
                              const rankingOverflow = rankingCells.filter(cell =>
                                cell.scrollWidth > cell.clientWidth + 1
                              ).map(cell => ({
                                label: cell.getAttribute("data-label"),
                                scrollWidth: cell.scrollWidth,
                                clientWidth: cell.clientWidth
                              }));
                              return {
                                viewportWidth: window.innerWidth,
                                clientWidth: document.documentElement.clientWidth,
                                documentWidth: document.documentElement.scrollWidth,
                                panelId: panel.id,
                                panelLeft: panelRect.left,
                                panelRight: panelRect.right,
                                panelWidth: panel.clientWidth,
                                panelScrollWidth: panel.scrollWidth,
                                navCollisions,
                                headerCollisions: overlaps(headChildren),
                                headerScrollWidth: document.querySelector("header").scrollWidth,
                                headerClientWidth: document.querySelector("header").clientWidth,
                                measurements,
                                formWithinViewport: !form || (
                                  form.getBoundingClientRect().left >= 0 &&
                                  form.getBoundingClientRect().right <= document.documentElement.clientWidth + 0.5
                                ),
                                rankingWidth: ranking?.getBoundingClientRect().width ?? null,
                                rankingWrapWidth: rankingWrap?.clientWidth ?? null,
                                rankingBodyDisplay: ranking
                                  ? getComputedStyle(ranking.tBodies[0]).display : null,
                                rankingFieldCount: rankingCells.length,
                                rankingEmptyCells: rankingCells.filter(cell =>
                                  !cell.textContent.trim()
                                ).length,
                                rankingMissingLabels: rankingCells.filter((cell, index) =>
                                  !cell.getAttribute("data-label") ||
                                  ["none", "normal", '""'].includes(rankingLabels[index])
                                ).length,
                                rankingOverflow,
                                rankingLabels
                              };
                            }"""
                        )
                        assert geometry["viewportWidth"] == width
                        assert geometry["clientWidth"] == width
                        assert geometry["panelId"] == view_id
                        assert geometry["documentWidth"] <= width, (
                            f"{browser_name} {view_id} horizontal overflow at {width}px: {geometry}"
                        )
                        assert geometry["panelLeft"] >= -0.5 and geometry["panelRight"] <= width + 0.5, (
                            f"{browser_name} {view_id} panel exceeds viewport at {width}px: {geometry}"
                        )
                        assert geometry["panelScrollWidth"] <= geometry["panelWidth"] + 1, (
                            f"{browser_name} {view_id} content exceeds panel at {width}px: {geometry}"
                        )
                        assert geometry["headerScrollWidth"] <= geometry["headerClientWidth"] + 1, (
                            f"{browser_name} {view_id} header overflows at {width}px: {geometry}"
                        )
                        assert not geometry["headerCollisions"], (
                            f"{browser_name} {view_id} header overlap at {width}px: "
                            f"{geometry['headerCollisions']}"
                        )
                        assert not geometry["navCollisions"], (
                            f"{browser_name} {view_id} navigation overlap at {width}px: "
                            f"{geometry['navCollisions']}"
                        )
                        undersized = [
                            item for item in geometry["measurements"]
                            if item["width"] < 44 or item["height"] < 44
                        ]
                        assert not undersized, (
                            f"{browser_name} {view_id} undersized controls at {width}px: {undersized}"
                        )
                        blocked = [
                            item for item in geometry["measurements"] if not item["hitTest"]
                        ]
                        assert not blocked, (
                            f"{browser_name} {view_id} controls fail hit testing at {width}px: {blocked}"
                        )
                        assert geometry["formWithinViewport"], (
                            f"{browser_name} inventory form exceeds viewport at {width}px"
                        )
                        if view_id == "vault":
                            assert geometry["rankingWidth"] <= geometry["rankingWrapWidth"] + 1, (
                                f"{browser_name} vault ranking exceeds its card at {width}px: {geometry}"
                            )
                            assert geometry["rankingBodyDisplay"] == "grid", (
                                f"{browser_name} vault ranking did not reflow into labeled rows at {width}px"
                            )
                            assert geometry["rankingFieldCount"] == 27, (
                                f"{browser_name} vault ranking fixture must expose 9 fields for 3 items: {geometry}"
                            )
                            assert geometry["rankingEmptyCells"] == 0, (
                                f"{browser_name} vault ranking contains an empty value at {width}px"
                            )
                            assert geometry["rankingMissingLabels"] == 0, (
                                f"{browser_name} vault ranking contains an unlabeled field at {width}px"
                            )
                            assert not geometry["rankingOverflow"], (
                                f"{browser_name} vault ranking cells overflow at {width}px: "
                                f"{geometry['rankingOverflow']}"
                            )
                assert not external_requests, (
                    f"{browser_name} attempted external requests: {external_requests}"
                )
                assert api_requests.count("GET /api/dashboard") >= 2
                assert api_requests.count("GET /api/inventory") >= 2
                assert any(request == "GET /api/analytics" for request in api_requests)
            except Exception as error:
                _capture_failure(
                    browser_name,
                    page,
                    context,
                    api_requests,
                    external_requests,
                    error,
                )
                raise
            else:
                context.tracing.stop()
            finally:
                context.close()
                browser.close()
                browser = None
    finally:
        if browser is not None:
            browser.close()
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=5)

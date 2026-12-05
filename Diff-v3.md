> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-22  
> Artefakt porównawczy historycznego diffu; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md).

# Diff-v3

<!-- GitHub Compare: e304bd718ddbebe1ae449d87359e04e9db705ba6...bd3a976b7b0a9a2ce37ca59c00379ecbd276dc62 | 17 commits | 5 files -->

## idleclans_market_flipper/journal.py

```diff
@@ -60,7 +60,6 @@ def _connect(db_path: str | Path) -> sqlite3.Connection:
     path.parent.mkdir(parents=True, exist_ok=True)
     connection = connect_sqlite(path)
     connection.row_factory = sqlite3.Row
-    connection.execute("PRAGMA busy_timeout = 30000")
     connection.execute("PRAGMA foreign_keys = ON")
     return connection
 
@@ -569,6 +568,7 @@ def init_helm_ledger(db_path: str | Path = DEFAULT_DB_PATH) -> Path:
                 actual_received_net_gp TEXT,
                 sold_quantity INTEGER NOT NULL DEFAULT 0,
                 actual_cost_gp TEXT,
+                cogs_gp TEXT,
                 realized_profit_gp TEXT,
                 realized_roi_pct TEXT,
                 slot_hours TEXT,
@@ -587,6 +587,7 @@ def init_helm_ledger(db_path: str | Path = DEFAULT_DB_PATH) -> Path:
         }
         migrations = {
             "actual_cost_gp": "TEXT",
+            "cogs_gp": "TEXT",
             "filled_quantity": "INTEGER NOT NULL DEFAULT 0",
             "phase": "TEXT NOT NULL DEFAULT 'BUY'",
             "phase_changed_at": "TEXT",
@@ -692,6 +693,8 @@ def create_helm_cycle(
         reserved_slots=reserved_slots,
         sell_units_per_cycle=sell_units_per_cycle,
     )
+    if scanner == "flipper" and sell_units_per_cycle != 1:
+        raise ValueError("Flipper cycles must use sell_units_per_cycle=1.")
     cost, profit, tax_percentage, predicted_sell_price = _helm_cycle_financial_values(
         predicted_cost_gp=predicted_cost_gp,
         predicted_profit_gp=predicted_profit_gp,
@@ -791,6 +794,8 @@ def advance_helm_cycle_to_sell(
             raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
         if row["status"] != "ACTIVE":
             raise ValueError("Only an ACTIVE cycle can move to SELL.")
+        if row["scanner"] == "flipper" and int(row["sell_units_per_cycle"] or 1) != 1:
+            raise ValueError("Flipper cycles must use sell_units_per_cycle=1.")
         if str(row["phase"] or "BUY") != "BUY":
             raise ValueError("Cycle is already in the SELL phase.")
         filled_quantity = int(row["filled_quantity"] or 0)
@@ -833,14 +838,17 @@ def _close_helm_cycle_in_transaction(
     row: sqlite3.Row | dict[str, Any],
     *,
     actual_received: Decimal,
-    cost: Decimal,
+    actual_cost: Decimal,
+    cogs: Decimal | None,
     timestamp: str,
     status: str,
     sold_quantity: int,
+    expected_sold_quantity: int | None,
 ) -> None:
     """Persist final accounting fields with a compare-and-swap guard."""
-    realized_profit = actual_received - cost
-    roi = realized_profit / cost * Decimal("100") if cost > 0 else None
+    accounting_cost = cogs if cogs is not None else actual_cost
+    realized_profit = actual_received - accounting_cost
+    roi = realized_profit / accounting_cost * Decimal("100") if accounting_cost > 0 else None
     slot_hours = _elapsed_hours(str(row["started_at"]), timestamp) * int(
         row["reserved_slots"]
     )
@@ -852,21 +860,19 @@ def _close_helm_cycle_in_transaction(
         if predicted_profit != 0
         else None
     )
-    expected_filled_quantity = int(row["filled_quantity"] or 0)
-    expected_sold_quantity = int(row["sold_quantity"] or 0)
-    expected_phase = str(row["phase"] or "BUY")
     cursor = conn.execute(
         """UPDATE helm_cycles SET
-            status=?,closed_at=?,actual_received_net_gp=?,actual_cost_gp=?,realized_profit_gp=?,
-            realized_roi_pct=?,slot_hours=?,realized_gp_per_hour=?,
+            status=?,closed_at=?,actual_received_net_gp=?,actual_cost_gp=?,cogs_gp=?,
+            realized_profit_gp=?,realized_roi_pct=?,slot_hours=?,realized_gp_per_hour=?,
             forecast_deviation_gp=?,forecast_deviation_pct=?,sold_quantity=?
-           WHERE cycle_id=? AND status='ACTIVE' AND filled_quantity=? AND sold_quantity=?
-             AND phase=? AND sell_quantity IS ?""",
+           WHERE cycle_id=? AND status='ACTIVE' AND filled_quantity IS ?
+             AND sold_quantity IS ? AND phase IS ? AND sell_quantity IS ?""",
         (
             "CLOSED_FULL" if status == "FULL" else "CLOSED_PARTIAL",
             timestamp,
             str(actual_received),
-            str(cost),
+            str(actual_cost),
+            str(cogs) if cogs is not None else None,
             str(realized_profit),
             str(roi) if roi is not None else None,
             str(slot_hours),
@@ -875,9 +881,9 @@ def _close_helm_cycle_in_transaction(
             str(deviation_pct) if deviation_pct is not None else None,
             sold_quantity,
             str(row["cycle_id"]),
-            expected_filled_quantity,
+            row["filled_quantity"],
             expected_sold_quantity,
-            expected_phase,
+            row["phase"],
             row["sell_quantity"],
         ),
     )
@@ -886,19 +892,17 @@ def _close_helm_cycle_in_transaction(
 
 
 def _partial_sell_quantities(
-    row: sqlite3.Row | None,
+    row: sqlite3.Row,
     cycle_id: str,
-) -> tuple[sqlite3.Row, int, int]:
+) -> tuple[int, int]:
     """Validate an active SELL-phase row and return its target and progress."""
-    if row is None:
-        raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
     if row["status"] != "ACTIVE":
         raise ValueError("Partial sells are allowed only for ACTIVE cycles.")
     if str(row["phase"] or "BUY") != "SELL":
         raise ValueError("Partial sells are allowed only during the SELL phase.")
     if row["sell_quantity"] is None:
         raise ValueError("SELL quantity must be set before recording a partial sell.")
-    return row, int(row["sell_quantity"]), int(row["sold_quantity"] or 0)
+    return int(row["sell_quantity"]), int(row["sold_quantity"] or 0)
 
 
 def _record_partial_sell_tranche(
@@ -961,22 +965,21 @@ def _auto_close_partial_sell(
     if target_quantity > max_sell_quantity:
         raise ValueError("SELL quantity cannot exceed the actual BUY output quantity.")
     partial_output = target_quantity < max_sell_quantity
-    cost = (
+    cogs = (
         actual_cost * Decimal(target_quantity) / Decimal(max_sell_quantity)
         if partial_output
         else actual_cost
     )
-    completed_row = dict(row)
-    completed_row["sold_quantity"] = new_sold_quantity
-    completed_row["actual_received_net_gp"] = str(actual_received)
     _close_helm_cycle_in_transaction(
         conn,
-        completed_row,
+        row,
         actual_received=actual_received,
-        cost=cost,
+        actual_cost=actual_cost,
+        cogs=cogs,
         timestamp=timestamp,
         status="PARTIAL" if partial_output else "FULL",
         sold_quantity=new_sold_quantity,
+        expected_sold_quantity=new_sold_quantity,
     )
 
 
@@ -1002,7 +1005,9 @@ def add_helm_cycle_partial_sell(
         row = conn.execute(
             "SELECT * FROM helm_cycles WHERE cycle_id=?", (cycle_id,)
         ).fetchone()
-        row, target_quantity, sold_quantity = _partial_sell_quantities(row, cycle_id)
+        if row is None:
+            raise ValueError(f"Unknown HELM cycle: {cycle_id}.")
+        target_quantity, sold_quantity = _partial_sell_quantities(row, cycle_id)
         new_sold_quantity, actual_received = _record_partial_sell_tranche(
             conn,
             row,
@@ -1024,11 +1029,79 @@ def add_helm_cycle_partial_sell(
     return get_helm_cycle(cycle_id, db_path=db_path)
 
 
+def _manual_close_final_sold_quantity(
+    row: sqlite3.Row,
+    *,
+    status: str,
+    sold_quantity: int | None,
+    sell_target: int,
+) -> int:
+    """Resolve and validate the operator-supplied final sold quantity."""
+    if status == "FULL":
+        if sold_quantity is not None and (
+            isinstance(sold_quantity, bool)
+            or not isinstance(sold_quantity, int)
+            or sold_quantity != sell_target
+        ):
+            raise ValueError("sold_quantity must match the full-close target.")
+        return sell_target
+
+    final_sold_quantity = (
+        int(row["sold_quantity"] or 0)
+        if sold_quantity is None
+        else sold_quantity
+    )
+    if (
+        isinstance(final_sold_quantity, bool)
+        or not isinstance(final_sold_quantity, int)
+        or final_sold_quantity < 0
+    ):
+        raise ValueError("sold_quantity must be a non-negative integer.")
+    if final_sold_quantity > sell_target:
+        raise ValueError("sold_quantity cannot exceed target_quantity.")
+    return final_sold_quantity
+
+
+def _manual_close_effective_status(
+    row: sqlite3.Row,
+    *,
+    status: str,
+    sell_target: int,
+    max_output_quantity: int,
+) -> str:
+    """Preserve partial status when the configured SELL target is below output."""
+    if (
+        status == "FULL"
+        and str(row["phase"] or "BUY") == "SELL"
+        and row["sell_quantity"] is not None
+        and sell_target < max_output_quantity
+    ):
+        return "PARTIAL"
+    return status
+
+
+def _validate_manual_close_proceeds(
+    *,
+    status: str,
+    effective_status: str,
+    sold_quantity: int,
+    actual_received: Decimal,
+) -> None:
+    """Reject proceeds that cannot be attributed to a positive sold quantity."""
+    if (
+        (effective_status == "PARTIAL" or status == "PARTIAL")
+        and sold_quantity == 0
+        and actual_received > 0
+    ):
+        raise ValueError("sold_quantity must be positive when proceeds were received.")
+
+
 def _manual_close_quantity_state(
     row: sqlite3.Row,
     *,
     status: str,
     sold_quantity: int | None,
+    actual_received: Decimal,
 ) -> tuple[int, str, int]:
     """Resolve the operator's sold quantity and prevent a false full close."""
     filled_quantity = int(row["filled_quantity"] or 0)
@@ -1038,32 +1111,26 @@ def _manual_close_quantity_state(
         if row["sell_quantity"] is not None
         else filled_quantity
     )
-    if status == "FULL":
-        final_sold_quantity = sell_target
-        effective_status = "FULL"
-        if (
-            str(row["phase"] or "BUY") == "SELL"
-            and row["sell_quantity"] is not None
-            and sell_target < max_output_quantity
-        ):
-            effective_status = "PARTIAL"
-    else:
-        final_sold_quantity = (
-            int(row["sold_quantity"] or 0)
-            if sold_quantity is None
-            else sold_quantity
-        )
-        if (
-            isinstance(final_sold_quantity, bool)
-            or not isinstance(final_sold_quantity, int)
-            or final_sold_quantity < 0
-        ):
-            raise ValueError("sold_quantity must be a non-negative integer.")
-        if final_sold_quantity > sell_target:
-            raise ValueError("sold_quantity cannot exceed target_quantity.")
-        effective_status = "PARTIAL"
+    final_sold_quantity = _manual_close_final_sold_quantity(
+        row,
+        status=status,
+        sold_quantity=sold_quantity,
+        sell_target=sell_target,
+    )
+    effective_status = _manual_close_effective_status(
+        row,
+        status=status,
+        sell_target=sell_target,
+        max_output_quantity=max_output_quantity,
+    )
     if final_sold_quantity > max_output_quantity:
         raise ValueError("sold_quantity cannot exceed the actual BUY output quantity.")
+    _validate_manual_close_proceeds(
+        status=status,
+        effective_status=effective_status,
+        sold_quantity=final_sold_quantity,
+        actual_received=actual_received,
+    )
     return final_sold_quantity, effective_status, max_output_quantity
 
 
@@ -1125,9 +1192,14 @@ def close_helm_cycle(
             nonnegative=True,
         )
         final_sold_quantity, effective_status, max_output_quantity = (
-            _manual_close_quantity_state(row, status=status, sold_quantity=sold_quantity)
+            _manual_close_quantity_state(
+                row,
+                status=status,
+                sold_quantity=sold_quantity,
+                actual_received=actual_received,
+            )
         )
-        cost = _allocate_helm_close_cost(
+        cogs = _allocate_helm_close_cost(
             row,
             cost,
             sold_quantity=final_sold_quantity,
@@ -1137,10 +1209,12 @@ def close_helm_cycle(
             conn,
             row,
             actual_received=actual_received,
-            cost=cost,
+            actual_cost=cost,
+            cogs=cogs,
             timestamp=timestamp,
             status=effective_status,
             sold_quantity=final_sold_quantity,
+            expected_sold_quantity=row["sold_quantity"],
         )
     return get_helm_cycle(cycle_id, db_path=db_path)
 
```

## tests/helm_ledger_polling.test.mjs

```diff
@@ -107,39 +107,47 @@ const byClass = (node, className) => {
 };
 
 test('active cycle close form preserves edited values across background polling rerenders', async () => {
-  render([cycle]);
+  const closeCycle = { ...cycle, filled_quantity: 2, sell_quantity: 2, sold_quantity: 0 };
+  render([closeCycle]);
   const accordions = [];
   const collectAccordions = node => {
     if (node.className === 'cycle-accordion') accordions.push(node);
     for (const child of node.children) collectAccordions(child);
   };
   collectAccordions(root);
-  assert.equal(accordions.length, 2, 'BUY cycle has Partial fill and close accordions');
+  assert.equal(accordions.length, 3, 'filled BUY cycle has Partial fill, quick SELL and close accordions');
   assert.ok(accordions.every(node => node.children[1].hidden), 'ledger accordions start collapsed');
   let controls = inputs();
   const cost = controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42');
   const received = controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42');
   const status = controls.find(node => node.tagName === 'SELECT');
-  assert.ok(cost && received && status);
+  const soldQuantity = controls.find(node => node.id === 'sold-quantity-active-cycle-42');
+  assert.ok(cost && received && status && soldQuantity);
+  assert.equal(soldQuantity.disabled, true, 'FULL close disables sold quantity');
   cost.value = '9876,50';
   cost.dispatchEvent('input');
   received.value = '11223,75';
   received.dispatchEvent('input');
   status.value = 'PARTIAL';
   status.dispatchEvent('change');
+  assert.equal(soldQuantity.disabled, false, 'PARTIAL close enables sold quantity');
+  assert.equal(soldQuantity.value, '1', 'PARTIAL close defaults to at least one sold item');
 
   // Simulate the 15-second polling cycle replacing the Ledger DOM.
-  render([cycle]);
+  render([closeCycle]);
   controls = inputs();
   assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '9876,50');
   assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42').value, '11223,75');
   assert.equal(controls.find(node => node.tagName === 'SELECT').value, 'PARTIAL');
+  const rerenderedSoldQuantity = controls.find(node => node.id === 'sold-quantity-active-cycle-42');
+  assert.equal(rerenderedSoldQuantity.disabled, false);
+  assert.equal(rerenderedSoldQuantity.value, '1');
 
   // A failed POST must retain the draft for the next render.
   shouldFailClose = true;
   const closeButton = controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl');
   await closeButton.dispatchEvent('click');
-  render([cycle]);
+  render([closeCycle]);
   controls = inputs();
   assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '9876,50');
 
@@ -148,13 +156,52 @@ test('active cycle close form preserves edited values across background polling
   await inputs().find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
   assert.equal(loadCalls, 1);
   assert.equal(requests.length, 2);
-  render([cycle]);
+  assert.equal(JSON.parse(requests.at(-1).options.body).sold_quantity, 1);
+  render([closeCycle]);
   controls = inputs();
   assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'cost-active-cycle-42').value, '1234');
   assert.equal(controls.find(node => node.tagName === 'INPUT' && node.id === 'actual-active-cycle-42').value, '');
   assert.equal(controls.find(node => node.tagName === 'SELECT').value, 'FULL');
 });
 
+test('FULL close sends null sold quantity and PARTIAL blocks zero proceeds and pool overflow', async () => {
+  const closeCycle = {
+    ...cycle,
+    cycle_id: 'zero-proceeds-cycle',
+    filled_quantity: 2,
+    sell_quantity: 2,
+    actual_received_net_gp: '50',
+  };
+  render([closeCycle]);
+  let controls = inputs();
+  const sold = controls.find(node => node.id === 'sold-quantity-zero-proceeds-cycle');
+  const status = controls.find(node => node.tagName === 'SELECT');
+  assert.ok(sold && status);
+  assert.equal(sold.disabled, true);
+  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
+  assert.equal(JSON.parse(requests.at(-1).options.body).sold_quantity, null);
+
+  render([closeCycle]);
+  controls = inputs();
+  const partialStatus = controls.find(node => node.tagName === 'SELECT');
+  const partialSold = controls.find(node => node.id === 'sold-quantity-zero-proceeds-cycle');
+  partialStatus.value = 'PARTIAL';
+  partialStatus.dispatchEvent('change');
+  assert.equal(partialSold.value, '1');
+  partialSold.value = '0';
+  partialSold.dispatchEvent('input');
+  const requestCount = requests.length;
+  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
+  assert.equal(requests.length, requestCount);
+  assert.match(toasts.at(-1).message, /sold_quantity must be positive/);
+
+  partialSold.value = '3';
+  partialSold.dispatchEvent('input');
+  await controls.find(node => node.tagName === 'BUTTON' && node.textContent === 'Zamknij cykl').dispatchEvent('click');
+  assert.equal(requests.length, requestCount);
+  assert.match(toasts.at(-1).message, /docelowej puli/);
+});
+
 test('SELL phase exposes partial sell fields and preserves the tranche draft', async () => {
   const sellingCycle = {
     ...cycle,
```

## tests/test_helm_dashboard.py

```diff
@@ -9,6 +9,7 @@
 import tempfile
 import time
 import unittest
+from contextlib import contextmanager
 from datetime import UTC, datetime, timedelta
 from decimal import Decimal
 from pathlib import Path
@@ -480,6 +481,8 @@ def test_additive_ledger_migration_preserves_existing_active_cycle(self) -> None
                     reserved_slots INTEGER NOT NULL DEFAULT 1,
                     started_at TEXT NOT NULL,
                     status TEXT NOT NULL,
+                    filled_quantity INTEGER,
+                    phase TEXT,
                     closed_at TEXT,
                     actual_received_net_gp TEXT,
                     realized_profit_gp TEXT,
@@ -542,14 +545,22 @@ def test_additive_ledger_migration_preserves_existing_active_cycle(self) -> None
         init_helm_ledger(self.database)
         legacy = get_helm_cycle("legacy-cycle", db_path=self.database)
         self.assertEqual(legacy["item_name"], "Legacy item")
-        self.assertEqual(legacy["filled_quantity"], 0)
-        self.assertEqual(legacy["phase"], "BUY")
+        self.assertIsNone(legacy["filled_quantity"])
+        self.assertIsNone(legacy["phase"])
         self.assertIsNone(legacy["phase_changed_at"])
         self.assertIsNone(legacy["actual_cost_gp"])
         self.assertIsNone(legacy["sell_price_gp"])
         self.assertEqual(legacy["sell_units_per_cycle"], 1)
         self.assertIsNone(legacy["sell_quantity"])
         self.assertEqual(legacy["sold_quantity"], 0)
+        closed_legacy_active = close_helm_cycle(
+            db_path=self.database,
+            cycle_id="legacy-cycle",
+            actual_received_net_gp="0",
+            status="FULL",
+        )
+        self.assertEqual(closed_legacy_active["status"], "CLOSED_FULL")
+        self.assertIsNone(closed_legacy_active["filled_quantity"])
         legacy_closed = get_helm_cycle("legacy-closed-cycle", db_path=self.database)
         self.assertEqual(legacy_closed["status"], "CLOSED_FULL")
         self.assertEqual(legacy_closed["closed_at"], "2026-11-19T12:00:00Z")
@@ -732,13 +743,214 @@ def mutate_before_close(
                     )
                 self.assertEqual(get_helm_cycle(cycle_id, db_path=self.database)["status"], "ACTIVE")
 
+    def test_partial_manual_close_quantity_contract(self) -> None:
+        def make_cycle(cycle_id: str, sell_target: int) -> None:
+            create_helm_cycle(
+                db_path=self.database,
+                cycle_id=cycle_id,
+                account_id="main",
+                opportunity_id=f"crafting:{cycle_id}",
+                scanner="crafting",
+                item_id=42,
+                item_name="Manual partial close",
+                quantity=2,
+                predicted_cost_gp="200",
+                predicted_profit_gp="20",
+                sell_tax_percentage="5",
+                sell_units_per_cycle=1,
+            )
+            add_helm_cycle_partial_fill(
+                db_path=self.database,
+                cycle_id=cycle_id,
+                quantity=2,
+                total_cost_gp="200",
+            )
+            advance_helm_cycle_to_sell(
+                db_path=self.database,
+                cycle_id=cycle_id,
+                sell_price_gp="120",
+                quantity=sell_target,
+            )
+
+        make_cycle("manual-partial-happy", 1)
+        closed = close_helm_cycle(
+            db_path=self.database,
+            cycle_id="manual-partial-happy",
+            actual_received_net_gp="120",
+            status="PARTIAL",
+            sold_quantity=1,
+        )
+        self.assertEqual(closed["status"], "CLOSED_PARTIAL")
+        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("200"))
+        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("100"))
+        self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("20"))
+        self.assertEqual(Decimal(closed["realized_roi_pct"]), Decimal("20"))
+
+        make_cycle("manual-partial-over-target", 1)
+        with self.assertRaisesRegex(ValueError, "target_quantity"):
+            close_helm_cycle(
+                db_path=self.database,
+                cycle_id="manual-partial-over-target",
+                actual_received_net_gp="120",
+                status="PARTIAL",
+                sold_quantity=2,
+            )
+
+        make_cycle("manual-partial-over-output", 2)
+        with sqlite3.connect(self.database) as connection:
+            connection.execute(
+                "UPDATE helm_cycles SET sell_quantity=5 WHERE cycle_id=?",
+                ("manual-partial-over-output",),
+            )
+        with self.assertRaisesRegex(ValueError, "actual BUY output quantity"):
+            close_helm_cycle(
+                db_path=self.database,
+                cycle_id="manual-partial-over-output",
+                actual_received_net_gp="120",
+                status="PARTIAL",
+                sold_quantity=3,
+            )
+
+        make_cycle("manual-partial-zero", 2)
+        with self.assertRaisesRegex(ValueError, "sold_quantity must be positive"):
+            close_helm_cycle(
+                db_path=self.database,
+                cycle_id="manual-partial-zero",
+                actual_received_net_gp="120",
+                status="PARTIAL",
+                sold_quantity=0,
+            )
+
+        make_cycle("manual-partial-bool", 2)
+        with self.assertRaisesRegex(ValueError, "non-negative integer"):
+            close_helm_cycle(
+                db_path=self.database,
+                cycle_id="manual-partial-bool",
+                actual_received_net_gp="120",
+                status="PARTIAL",
+                sold_quantity=True,
+            )
+
+        make_cycle("manual-full-mismatch", 2)
+        with self.assertRaisesRegex(ValueError, "full-close target"):
+            close_helm_cycle(
+                db_path=self.database,
+                cycle_id="manual-full-mismatch",
+                actual_received_net_gp="0",
+                status="FULL",
+                sold_quantity=1,
+            )
+
+    def test_flipper_sell_units_per_cycle_must_be_one(self) -> None:
+        with self.assertRaisesRegex(ValueError, "Flipper cycles must use"):
+            create_helm_cycle(
+                db_path=self.database,
+                cycle_id="flipper-multi-output",
+                account_id="main",
+                opportunity_id="flipper:multi-output",
+                scanner="flipper",
+                item_id=42,
+                item_name="Invalid Flipper output",
+                quantity=1,
+                predicted_cost_gp="100",
+                predicted_profit_gp="10",
+                sell_tax_percentage="5",
+                sell_units_per_cycle=2,
+            )
+        create_helm_cycle(
+            db_path=self.database,
+            cycle_id="flipper-corrupt-output",
+            account_id="main",
+            opportunity_id="flipper:corrupt-output",
+            scanner="flipper",
+            item_id=42,
+            item_name="Legacy Flipper output",
+            quantity=1,
+            predicted_cost_gp="100",
+            predicted_profit_gp="10",
+            sell_tax_percentage="5",
+        )
+        add_helm_cycle_partial_fill(
+            db_path=self.database,
+            cycle_id="flipper-corrupt-output",
+            quantity=1,
+            total_cost_gp="100",
+        )
+        with sqlite3.connect(self.database) as connection:
+            connection.execute(
+                "UPDATE helm_cycles SET sell_units_per_cycle=2 WHERE cycle_id=?",
+                ("flipper-corrupt-output",),
+            )
+        with self.assertRaisesRegex(ValueError, "Flipper cycles must use"):
+            advance_helm_cycle_to_sell(
+                db_path=self.database,
+                cycle_id="flipper-corrupt-output",
+                sell_price_gp="120",
+            )
+
+    def test_partial_tranche_compare_and_swap_conflicts_are_rejected(self) -> None:
+        create_helm_cycle(
+            db_path=self.database,
+            cycle_id="cas-partial-buy",
+            account_id="main",
+            opportunity_id="flipper:cas-partial-buy",
+            scanner="flipper",
+            item_id=42,
+            item_name="CAS partial BUY",
+            quantity=2,
+            predicted_cost_gp="200",
+            predicted_profit_gp="20",
+            sell_tax_percentage="5",
+        )
+        original_connection = journal_module._connection
+
+        @contextmanager
+        def conflict_connection(db_path: str | Path):
+            with original_connection(db_path) as connection:
+                class ConnectionProxy:
+                    def execute(self, sql: str, parameters: Any = ()) -> Any:
+                        if sql.lstrip().startswith("UPDATE helm_cycles"):
+                            return SimpleNamespace(rowcount=0)
+                        return connection.execute(sql, parameters)
+
+                    def __getattr__(self, name: str) -> Any:
+                        return getattr(connection, name)
+
+                yield ConnectionProxy()
+
+        with (
+            patch.object(journal_module, "_connection", side_effect=conflict_connection),
+            self.assertRaisesRegex(ValueError, "Cycle changed while recording the partial BUY"),
+        ):
+            add_helm_cycle_partial_fill(
+                db_path=self.database,
+                cycle_id="cas-partial-buy",
+                quantity=1,
+                total_cost_gp="100",
+            )
+
+        fake_connection = SimpleNamespace(
+            execute=lambda *_args, **_kwargs: SimpleNamespace(rowcount=0)
+        )
+        fake_row = {"actual_received_net_gp": None}
+        with self.assertRaisesRegex(ValueError, "Cycle changed while recording the partial SELL"):
+            journal_module._record_partial_sell_tranche(
+                fake_connection,
+                fake_row,
+                cycle_id="cas-partial-sell",
+                quantity=1,
+                total_revenue=Decimal("100"),
+                target_quantity=2,
+                sold_quantity=0,
+            )
+
     def test_partial_sell_auto_close_allocates_cost_for_partial_output(self) -> None:
         create_helm_cycle(
             db_path=self.database,
             cycle_id="partial-output-cycle",
             account_id="main",
-            opportunity_id="flipper:partial-output",
-            scanner="flipper",
+            opportunity_id="crafting:partial-output",
+            scanner="crafting",
             item_id=44,
             item_name="Partial output item",
             quantity=3,
@@ -775,8 +987,16 @@ def test_partial_sell_auto_close_allocates_cost_for_partial_output(self) -> None
         )
         self.assertEqual(closed["status"], "CLOSED_PARTIAL")
         self.assertEqual(closed["sold_quantity"], 2)
-        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("100"))
+        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("300"))
+        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("100"))
         self.assertEqual(Decimal(closed["realized_profit_gp"]), Decimal("250"))
+        self.assertEqual(Decimal(closed["realized_roi_pct"]), Decimal("250"))
+        payload = helm_dashboard_module._cycle_payload(closed)
+        self.assertEqual(Decimal(payload["buy_unit_price_gp"]), Decimal("100"))
+        self.assertEqual(
+            Decimal(payload["break_even_sell_unit_gp"]),
+            Decimal("300") / Decimal("6") * Decimal("100") / Decimal("95"),
+        )
 
     def test_partial_sell_auto_close_requires_actual_buy_cost(self) -> None:
         create_helm_cycle(
@@ -829,8 +1049,8 @@ def test_partial_fill_weighted_average_and_sell_phase_are_persisted(self) -> Non
             db_path=self.database,
             cycle_id="partial-fill-cycle",
             account_id="main",
-            opportunity_id="flipper:partial-fill",
-            scanner="flipper",
+            opportunity_id="crafting:partial-fill",
+            scanner="crafting",
             item_id=42,
             item_name="Partial fill item",
             quantity=5,
@@ -913,13 +1133,12 @@ def test_partial_fill_weighted_average_and_sell_phase_are_persisted(self) -> Non
         )
         self.assertEqual(closed["status"], "CLOSED_PARTIAL")
         self.assertEqual(closed["sold_quantity"], 2)
-        self.assertEqual(
-            Decimal(closed["actual_cost_gp"]),
-            Decimal("301.25") * Decimal("2") / Decimal("6"),
-        )
+        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("301.25"))
+        allocated_cost = Decimal("301.25") * Decimal("2") / Decimal("6")
+        self.assertEqual(Decimal(closed["cogs_gp"]), allocated_cost)
         self.assertEqual(
             Decimal(closed["realized_profit_gp"]),
-            Decimal("400") - Decimal("301.25") * Decimal("2") / Decimal("6"),
+            Decimal("400") - allocated_cost,
         )
 
     def test_partial_sell_accumulates_revenue_unlocks_budget_and_auto_closes(self) -> None:
@@ -1144,14 +1363,15 @@ def test_ledger_partial_close_zero_elapsed_and_zero_forecast(self) -> None:
         closed = close_helm_cycle(
             db_path=self.database,
             cycle_id="partial-zero",
-            actual_received_net_gp="10",
+            actual_received_net_gp="0",
             actual_cost_gp="0",
             status="PARTIAL",
             closed_at="2026-11-20T10:00:00+00:00",
         )
         self.assertEqual(closed["status"], "CLOSED_PARTIAL")
         self.assertEqual(closed["actual_cost_gp"], "0")
-        self.assertEqual(closed["realized_profit_gp"], "10")
+        self.assertEqual(closed["cogs_gp"], "0")
+        self.assertEqual(closed["realized_profit_gp"], "0")
         self.assertIsNone(closed["realized_roi_pct"])
         self.assertIsNone(closed["realized_gp_per_hour"])
         self.assertIsNone(closed["forecast_deviation_pct"])
@@ -1425,20 +1645,156 @@ def test_partial_sell_auto_close_missing_actual_cost_returns_http_422(self) -> N
         self.assertIsNone(unchanged["actual_received_net_gp"])
 
     def test_partial_buy_and_sell_api_reject_non_decimal_gp_formats(self) -> None:
+        create_helm_cycle(
+            db_path=self.journal_db,
+            cycle_id="invalid-decimal-buy",
+            account_id="main",
+            opportunity_id="flipper:invalid-decimal-buy",
+            scanner="flipper",
+            item_id=42,
+            item_name="Invalid decimal BUY",
+            quantity=1,
+            predicted_cost_gp="100",
+            predicted_profit_gp="10",
+            sell_tax_percentage="5",
+        )
+        create_helm_cycle(
+            db_path=self.journal_db,
+            cycle_id="invalid-decimal-sell",
+            account_id="main",
+            opportunity_id="flipper:invalid-decimal-sell",
+            scanner="flipper",
+            item_id=43,
+            item_name="Invalid decimal SELL",
+            quantity=1,
+            predicted_cost_gp="100",
+            predicted_profit_gp="10",
+            sell_tax_percentage="5",
+        )
+        add_helm_cycle_partial_fill(
+            db_path=self.journal_db,
+            cycle_id="invalid-decimal-sell",
+            quantity=1,
+            total_cost_gp="100",
+        )
+        advance_helm_cycle_to_sell(
+            db_path=self.journal_db,
+            cycle_id="invalid-decimal-sell",
+            sell_price_gp="120",
+        )
         invalid_amounts = ("1e5", "1E5", "1_0", "1 000")
         for amount in invalid_amounts:
             with self.subTest(endpoint="partial-fill", amount=amount):
                 response = self.client.post(
-                    "/api/cycles/nonexistent/partial-fill",
+                    "/api/cycles/invalid-decimal-buy/partial-fill",
                     json={"quantity": 1, "total_cost_gp": amount},
                 )
                 self.assertEqual(response.status_code, 422, response.text)
+                self.assertEqual(
+                    response.json()["detail"][0]["type"],
+                    "string_pattern_mismatch",
+                )
             with self.subTest(endpoint="partial-sell", amount=amount):
                 response = self.client.post(
-                    "/api/cycles/nonexistent/partial-sell",
+                    "/api/cycles/invalid-decimal-sell/partial-sell",
                     json={"quantity": 1, "total_revenue_gp": amount},
                 )
                 self.assertEqual(response.status_code, 422, response.text)
+                self.assertEqual(
+                    response.json()["detail"][0]["type"],
+                    "string_pattern_mismatch",
+                )
+
+    def test_partial_close_rejects_zero_sold_quantity_with_positive_proceeds(self) -> None:
+        create_helm_cycle(
+            db_path=self.journal_db,
+            cycle_id="api-zero-sold-proceeds",
+            account_id="main",
+            opportunity_id="flipper:api-zero-sold-proceeds",
+            scanner="flipper",
+            item_id=42,
+            item_name="Zero sold proceeds",
+            quantity=2,
+            predicted_cost_gp="200",
+            predicted_profit_gp="20",
+            sell_tax_percentage="5",
+        )
+        add_helm_cycle_partial_fill(
+            db_path=self.journal_db,
+            cycle_id="api-zero-sold-proceeds",
+            quantity=2,
+            total_cost_gp="200",
+        )
+        advance_helm_cycle_to_sell(
+            db_path=self.journal_db,
+            cycle_id="api-zero-sold-proceeds",
+            sell_price_gp="120",
+        )
+        response = self.client.post(
+            "/api/cycles/api-zero-sold-proceeds/close",
+            json={
+                "actual_received_net_gp": "50",
+                "status": "PARTIAL",
+                "sold_quantity": 0,
+            },
+        )
+        self.assertEqual(response.status_code, 422, response.text)
+        self.assertEqual(
+            response.json()["detail"],
+            "sold_quantity must be positive when proceeds were received.",
+        )
+        unchanged = get_helm_cycle(
+            "api-zero-sold-proceeds",
+            db_path=self.journal_db,
+        )
+        self.assertEqual(unchanged["status"], "ACTIVE")
+        self.assertEqual(unchanged["sold_quantity"], 0)
+
+    def test_partial_close_analytics_uses_allocated_cogs_and_legacy_fallback(self) -> None:
+        create_helm_cycle(
+            db_path=self.journal_db,
+            cycle_id="analytics-partial-cogs",
+            account_id="main",
+            opportunity_id="crafting:analytics-partial-cogs",
+            scanner="crafting",
+            item_id=44,
+            item_name="Analytics partial COGS",
+            quantity=2,
+            predicted_cost_gp="300",
+            predicted_profit_gp="50",
+            sell_tax_percentage="5",
+            sell_units_per_cycle=2,
+        )
+        add_helm_cycle_partial_fill(
+            db_path=self.journal_db,
+            cycle_id="analytics-partial-cogs",
+            quantity=2,
+            total_cost_gp="300",
+        )
+        advance_helm_cycle_to_sell(
+            db_path=self.journal_db,
+            cycle_id="analytics-partial-cogs",
+            sell_price_gp="130",
+            quantity=2,
+        )
+        closed = add_helm_cycle_partial_sell(
+            db_path=self.journal_db,
+            cycle_id="analytics-partial-cogs",
+            quantity=2,
+            total_revenue_gp="250",
+        )
+        self.assertEqual(Decimal(closed["actual_cost_gp"]), Decimal("300"))
+        self.assertEqual(Decimal(closed["cogs_gp"]), Decimal("150"))
+        response = self.client.get("/api/analytics?period=all")
+        self.assertEqual(response.status_code, 200, response.text)
+        self.assertEqual(
+            Decimal(response.json()["kpi"]["total_cost_gp"]),
+            Decimal("150"),
+        )
+        self.assertEqual(
+            Decimal(response.json()["kpi"]["weighted_roi_pct"]),
+            Decimal("66.67"),
+        )
 
     def test_cycle_create_and_close_api_round_trip(self) -> None:
         dashboard = self.client.get("/api/dashboard").json()
```

## tools/helm.html

```diff
@@ -1334,13 +1334,16 @@ <h1 class="vault-title"><svg class="skippy-can-icon vault-can" viewBox="0 0 24 2
         const soldQuantityInput=add(soldQuantityLabel,"input");
         soldQuantityInput.type="number";soldQuantityInput.min="0";soldQuantityInput.step="1";
         soldQuantityInput.id="sold-quantity-"+cycle.cycle_id;
-        soldQuantityInput.value=draft.sold_quantity??String(cycle.sold_quantity||0);
+        soldQuantityInput.value=draft.sold_quantity??String(status.value==="PARTIAL"?Math.max(1,cycle.sold_quantity||0):(cycle.sold_quantity||0));
         soldQuantityInput.disabled=status.value!=="PARTIAL";
         soldQuantityLabel.htmlFor=soldQuantityInput.id;
         soldQuantityInput.addEventListener("input",()=>rememberCycleCloseDraft(cycle.cycle_id,"sold_quantity",soldQuantityInput.value));
         status.addEventListener("change",()=>{
           rememberCycleCloseDraft(cycle.cycle_id,"status",status.value);
           soldQuantityInput.disabled=status.value!=="PARTIAL";
+          if(status.value==="PARTIAL"&&draft.sold_quantity===undefined){
+            soldQuantityInput.value=String(Math.max(1,cycle.sold_quantity||0));
+          }
         });
         const close=add(closeForm,"button","gold","Zamknij cykl");
         close.disabled=cycleActionsInFlight.has(cycle.cycle_id);
@@ -1352,6 +1355,10 @@ <h1 class="vault-title"><svg class="skippy-can-icon vault-can" viewBox="0 0 24 2
           if(status.value==="PARTIAL"&&(!Number.isSafeInteger(soldQuantity)||soldQuantity<0||soldQuantity>maxSoldQuantity)){
             showToast("Ilość sprzedana musi mieścić się w docelowej puli.","warning");return;
           }
+          const actualReceived=Number(String(received.value??"").trim().replace(/\s/g,"").replace(",","."));
+          if(status.value==="PARTIAL"&&soldQuantity===0&&Number.isFinite(actualReceived)&&actualReceived>0){
+            showToast("sold_quantity must be positive when proceeds were received.","warning");return;
+          }
           cycleActionsInFlight.add(cycle.cycle_id);close.disabled=true;
           try{
             await api("/api/cycles/"+encodeURIComponent(cycle.cycle_id)+"/close",{
```

## tools/helm_dashboard.py

```diff
@@ -16,7 +16,7 @@
 from decimal import Decimal, InvalidOperation
 from functools import lru_cache
 from pathlib import Path
-from typing import Any, cast
+from typing import Any, Literal, cast
 from uuid import uuid4
 
 from fastapi import FastAPI, HTTPException, Request
@@ -655,7 +655,7 @@ class CycleClose(BaseModel):
     model_config = ConfigDict(extra="forbid")
     actual_received_net_gp: str = Field(pattern=r"^\d+(?:\.\d+)?$")
     actual_cost_gp: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
-    status: str
+    status: Literal["FULL", "PARTIAL"]
     sold_quantity: int | None = Field(default=None, ge=0, strict=True)
 
 
@@ -950,8 +950,12 @@ def in_window(value: object) -> bool:
         if row["actual_received_net_gp"] is None:
             continue
 
+        row_keys = row.keys()
+        cogs_value = row["cogs_gp"] if "cogs_gp" in row_keys else None
         cost_value = (
-            row["actual_cost_gp"]
+            cogs_value
+            if cogs_value is not None
+            else row["actual_cost_gp"]
             if row["actual_cost_gp"] is not None
             else row["predicted_cost_gp"]
         )
@@ -1342,7 +1346,7 @@ async def analytics(period: str = "30d", account_id: str = "all") -> dict[str, A
     query = (
         "SELECT account_id,scanner,item_id,item_name,quantity,predicted_cost_gp,"
         "predicted_profit_gp,started_at,status,closed_at,actual_received_net_gp,"
-        "actual_cost_gp,realized_profit_gp,slot_hours FROM helm_cycles"
+        "actual_cost_gp,cogs_gp,realized_profit_gp,slot_hours FROM helm_cycles"
     )
     try:
         database_uri = f"file:{Path(journal_db).expanduser().as_posix()}?mode=ro"
```

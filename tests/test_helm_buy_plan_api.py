from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError

from idleclans_market_flipper.journal import (
    add_helm_cycle_partial_fill,
    create_helm_cycle,
)
from tools import helm_dashboard


class CycleBuyPlanApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary.name) / "journal.sqlite"
        create_helm_cycle(
            db_path=self.database,
            cycle_id="api-cycle",
            account_id="main",
            opportunity_id="flipper:item-1",
            scanner="flipper",
            item_id=1,
            item_name="Item",
            quantity=10,
            predicted_cost_gp="100",
            predicted_profit_gp="50",
            sell_tax_percentage="0.05",
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_route_accepts_a_strict_quantity_and_returns_updated_cycle(self) -> None:
        payload = helm_dashboard.CycleBuyPlanEdit(expected_quantity=10, quantity=5)
        with patch.object(
            helm_dashboard,
            "_paths",
            return_value=(str(self.database), str(self.database), str(self.database), str(self.database)),
        ):
            result = asyncio.run(helm_dashboard.edit_buy_plan("api-cycle", payload))

        self.assertEqual(result["quantity"], 5)
        self.assertEqual(result["reserved_slots"], 1)

    def test_route_maps_stale_state_to_conflict_and_invalid_reduction_to_unprocessable(self) -> None:
        with patch.object(
            helm_dashboard,
            "_paths",
            return_value=(str(self.database), str(self.database), str(self.database), str(self.database)),
        ):
            with self.assertRaises(HTTPException) as stale:
                asyncio.run(
                    helm_dashboard.edit_buy_plan(
                        "api-cycle",
                        helm_dashboard.CycleBuyPlanEdit(expected_quantity=9, quantity=5),
                    )
                )
            self.assertEqual(stale.exception.status_code, 409)

            add_helm_cycle_partial_fill(
                db_path=self.database,
                cycle_id="api-cycle",
                quantity=3,
                total_cost_gp="25.00",
            )
            with self.assertRaises(HTTPException) as invalid:
                asyncio.run(
                    helm_dashboard.edit_buy_plan(
                        "api-cycle",
                        helm_dashboard.CycleBuyPlanEdit(expected_quantity=10, quantity=2),
                    )
                )
            self.assertEqual(invalid.exception.status_code, 422)

    def test_request_model_rejects_boolean_and_extra_fields(self) -> None:
        with self.assertRaises(ValidationError):
            helm_dashboard.CycleBuyPlanEdit(expected_quantity=10, quantity=True)
        with self.assertRaises(ValidationError):
            helm_dashboard.CycleBuyPlanEdit.model_validate(
                {"expected_quantity": 10, "quantity": 5, "reserved_slots": 9}
            )


if __name__ == "__main__":
    unittest.main()

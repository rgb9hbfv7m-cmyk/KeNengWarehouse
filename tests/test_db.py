import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from db import WarehouseDB


class WarehouseDBTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = WarehouseDB(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_inbound_then_outbound(self):
        self.db.record_movement("A001", "入库", 10, "A-01", "2026-11-23 10:00:00", description="测试物料")
        self.db.record_movement("A001", "出库", 3, "A-01", "2026-11-23 11:00:00")
        self.assertEqual(self.db.get_balance("A001", "A-01"), 7)

    def test_prevent_negative_stock(self):
        self.db.record_movement("A001", "入库", 2, "A-01", "2026-11-23 10:00:00", description="测试物料")
        with self.assertRaises(ValueError):
            self.db.record_movement("A001", "出库", 3, "A-01", "2026-11-23 11:00:00")
        self.assertEqual(self.db.get_balance("A001", "A-01"), 2)

    def test_separate_locations(self):
        self.db.record_movement("A001", "入库", 5, "A-01", "2026-11-23 10:00:00", description="测试物料")
        self.db.record_movement("A001", "入库", 8, "B-01", "2026-11-23 10:00:00")
        self.assertEqual(self.db.get_balance("A001", "A-01"), 5)
        self.assertEqual(self.db.get_balance("A001", "B-01"), 8)

    def test_snapshot_import_is_adjustment_logged(self):
        self.db.set_snapshot_balance("A001", "测试物料", "A-01", 9)
        self.db.set_snapshot_balance("A001", "测试物料", "A-01", 6)
        rows = self.db.list_movements(sku="A001")
        self.assertEqual(self.db.get_balance("A001", "A-01"), 6)
        self.assertEqual(rows[0]["movement_type"], "导入调整")
        self.assertEqual(rows[0]["delta_qty"], -3)


    def test_mobile_zero_quantity_location_adjustment_moves_all_stock_without_changing_total(self):
        self.db.record_movement("A001", "入库", 5, "A-01", "2026-12-14 10:00:00", description="测试物料")
        self.db.record_movement("A001", "入库", 8, "B-01", "2026-12-14 10:01:00")

        before, after = self.db.adjust_material_location(
            "A001", "C-03", "2026-12-14 10:02:00", operator="手机端", note="货架调整"
        )

        self.assertEqual((before, after), (13, 13))
        self.assertEqual(self.db.list_locations("A001"), ["C-03"])
        self.assertEqual(self.db.get_balance("A001", "C-03"), 13)
        self.assertEqual(self.db.get_balance("A001", "A-01"), 0)
        self.assertEqual(self.db.get_balance("A001", "B-01"), 0)

        rows = self.db.list_movements(sku="A001")
        self.assertEqual(rows[0]["movement_type"], "库位调整")
        self.assertEqual(rows[0]["location"], "C-03")
        self.assertEqual(rows[0]["delta_qty"], 13)
        adjustment_rows = [row for row in rows if row["movement_type"] == "库位调整"]
        self.assertEqual(sum(row["delta_qty"] for row in adjustment_rows), 0)
        self.assertEqual(sum(row["quantity"] for row in adjustment_rows), 26)

    def test_mobile_zero_quantity_same_location_still_creates_adjustment_log(self):
        self.db.record_movement("A002", "入库", 7, "A-02", "2026-12-14 10:00:00", description="测试物料")

        before, after = self.db.adjust_material_location(
            "A002", "A-02", "2026-12-14 10:01:00", operator="手机端"
        )

        self.assertEqual((before, after), (7, 7))
        rows = self.db.list_movements(sku="A002")
        self.assertEqual(rows[0]["movement_type"], "库位调整")
        self.assertEqual(rows[0]["quantity"], 0)
        self.assertEqual(rows[0]["delta_qty"], 0)

    def test_mobile_zero_quantity_cannot_create_a_new_material(self):
        with self.assertRaisesRegex(ValueError, "只能调整已有物料"):
            self.db.adjust_material_location("NEW-001", "A-01", "2026-12-14 10:00:00")

    def test_mobile_zero_quantity_adjustment_merges_into_an_existing_destination(self):
        self.db.record_movement("A003", "入库", 5, "A-03", "2026-12-14 10:00:00", description="测试物料")
        self.db.record_movement("A003", "入库", 3, "B-03", "2026-12-14 10:01:00")

        before, after = self.db.adjust_material_location(
            "A003", "B-03", "2026-12-14 10:02:00", operator="手机端"
        )

        self.assertEqual((before, after), (8, 8))
        self.assertEqual(self.db.list_locations("A003"), ["B-03"])
        self.assertEqual(self.db.get_balance("A003", "B-03"), 8)
        latest = self.db.list_movements(sku="A003")[0]
        self.assertEqual(latest["movement_type"], "库位调整")
        self.assertEqual(latest["balance_before"], 3)
        self.assertEqual(latest["balance_after"], 8)
        self.assertEqual(latest["delta_qty"], 5)


    def test_full_outbound_removes_active_location_but_keeps_movement_history(self):
        from mobile_lookup import lookup_material_payload

        self.db.record_movement("A004", "入库", 2, "OLD-LOC", "2026-12-14 12:00:00", description="耗尽库存测试")
        self.db.record_movement("A004", "出库", 2, "OLD-LOC", "2026-12-14 12:01:00")

        self.assertEqual(self.db.list_locations("A004"), [])
        self.assertEqual([r for r in self.db.list_inventory() if r["sku"] == "A004"], [])
        payload = lookup_material_payload(self.db, "A004")
        self.assertEqual(payload["locations"], [])
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["preferred_location"], "OLD-LOC")
        self.assertEqual(self.db.list_movements(sku="A004")[0]["balance_after"], 0)

    def test_zero_stock_location_adjustment_records_hint_without_balance_row(self):
        from mobile_lookup import lookup_material_payload

        self.db.save_material("A005", "无库存库位测试")
        self.db.adjust_material_location("A005", "NEW-LOC", "2026-12-14 12:10:00")
        self.assertEqual(self.db.list_locations("A005"), [])
        self.assertEqual([r for r in self.db.list_inventory() if r["sku"] == "A005"], [])
        payload = lookup_material_payload(self.db, "A005")
        self.assertEqual(payload["locations"], [])
        self.assertEqual(payload["preferred_location"], "NEW-LOC")

    def test_zero_stock_rows_are_not_returned_even_if_legacy_rows_reappear(self):
        from mobile_lookup import lookup_material_payload

        self.db.record_movement("A007", "入库", 3, "A-01", "2026-12-14 12:20:00", description="旧零行过滤")
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                ("A007", "OLD-ZERO", 0, "2026-12-14 12:21:00"),
            )

        self.assertEqual(self.db.list_locations("A007"), ["A-01"])
        self.assertEqual(
            [(r["location"], r["quantity"]) for r in self.db.list_inventory() if r["sku"] == "A007"],
            [("A-01", 3.0)],
        )
        payload = lookup_material_payload(self.db, "A007")
        self.assertEqual(payload["locations"], [{"location": "A-01", "quantity": 3.0}])
        self.assertEqual(payload["total"], 3.0)

        # Reopening a database at the current schema version must also remove
        # zero rows left behind if an older executable was run afterward.
        reopened = WarehouseDB(self.db.db_path)
        with reopened.connect() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM stock_balances WHERE sku=? AND quantity <= 0",
                ("A007",),
            ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_importing_zero_for_current_location_does_not_keep_zero_balance_row(self):
        self.db.save_material("A006", "零数量导入测试")
        self.db.import_stock_additions([("A006", "零数量导入测试", "NEW-LOC", 0)])
        self.assertEqual(self.db.list_locations("A006"), [])
        self.assertEqual([r for r in self.db.list_inventory() if r["sku"] == "A006"], [])
        self.assertEqual(self.db.list_movements(sku="A006")[0]["movement_type"], "库位调整")

if __name__ == "__main__":
    unittest.main()

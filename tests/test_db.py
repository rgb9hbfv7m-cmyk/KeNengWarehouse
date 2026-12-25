import sqlite3
import tempfile
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from db import WarehouseDB
from mobile_lookup import lookup_material_payload


class WarehouseDBTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.db = WarehouseDB(self.db_path)

    def tearDown(self):
        self.tmp.cleanup()

    def _rows_for_sku(self, sku):
        with self.db.connect() as conn:
            return [dict(row) for row in conn.execute(
                "SELECT sku, location, quantity FROM stock_balances WHERE sku=? ORDER BY location",
                (sku,),
            )]

    def test_inbound_then_outbound(self):
        self.db.record_movement("A001", "入库", 10, "A-01", "2026-11-23 10:00:00", description="测试物料")
        self.db.record_movement("A001", "出库", 3, "A-01", "2026-11-23 11:00:00")
        self.assertEqual(self.db.get_balance("A001", "A-01"), 7)
        self.assertEqual(self.db.list_locations("A001", only_positive=False), ["A-01"])

    def test_prevent_negative_stock(self):
        self.db.record_movement("A001", "入库", 2, "A-01", "2026-11-23 10:00:00", description="测试物料")
        with self.assertRaises(ValueError):
            self.db.record_movement("A001", "出库", 3, "A-01", "2026-11-23 11:00:00")
        self.assertEqual(self.db.get_balance("A001", "A-01"), 2)

    def test_inbound_to_another_location_transfers_stock_and_keeps_one_location(self):
        self.db.record_movement("A001", "入库", 5, "A-01", "2026-11-23 10:00:00", description="测试物料")
        self.db.record_movement("A001", "入库", 8, "B-01", "2026-11-23 11:00:00")

        self.assertEqual(self.db.get_balance("A001", "A-01"), 0)
        self.assertEqual(self.db.get_balance("A001", "B-01"), 13)
        self.assertEqual(self.db.list_locations("A001"), ["B-01"])
        self.assertEqual(self.db.list_locations("A001", only_positive=False), ["B-01"])
        self.assertEqual(len(self._rows_for_sku("A001")), 1)
        inventory = [row for row in self.db.list_inventory() if row["sku"] == "A001"]
        self.assertEqual(len(inventory), 1)
        self.assertEqual(inventory[0]["location"], "B-01")
        self.assertEqual(inventory[0]["quantity"], 13)

        adjustment_rows = [
            row for row in self.db.list_movements("A001")
            if row["movement_type"] == "库位调整"
        ]
        self.assertEqual(sum(row["delta_qty"] for row in adjustment_rows), 0)

    def test_full_outbound_retains_zero_balance_and_reuses_original_location(self):
        self.db.record_movement("A004", "入库", 2, "OLD-LOC", "2026-12-14 12:00:00", description="耗尽库存测试")
        self.db.record_movement("A004", "出库", 2, "OLD-LOC", "2026-12-14 12:01:00")

        self.assertEqual(self.db.get_balance("A004", "OLD-LOC"), 0)
        self.assertEqual(self.db.get_preferred_location("A004"), "OLD-LOC")
        self.assertEqual(self.db.list_locations("A004"), [])
        self.assertEqual(self.db.list_locations("A004", only_positive=False), ["OLD-LOC"])
        inventory = [row for row in self.db.list_inventory() if row["sku"] == "A004"]
        self.assertEqual([(row["location"], row["quantity"]) for row in inventory], [("OLD-LOC", 0.0)])

        payload = lookup_material_payload(self.db, "A004")
        self.assertEqual(payload["locations"], [])
        self.assertEqual(payload["total"], 0)
        self.assertEqual(payload["preferred_location"], "OLD-LOC")

        self.db.record_movement("A004", "入库", 3, "OLD-LOC", "2026-12-14 12:02:00")
        self.assertEqual(self.db.get_balance("A004", "OLD-LOC"), 3)
        self.assertEqual(len(self._rows_for_sku("A004")), 1)

    def test_mobile_zero_quantity_location_adjustment_persists_zero_balance_row(self):
        self.db.save_material("A005", "无库存库位测试")
        self.db.adjust_material_location("A005", "NEW-LOC", "2026-12-14 12:10:00")

        self.assertEqual(self.db.list_locations("A005"), [])
        self.assertEqual(self.db.list_locations("A005", only_positive=False), ["NEW-LOC"])
        self.assertEqual(self.db.get_preferred_location("A005"), "NEW-LOC")
        inventory = [row for row in self.db.list_inventory() if row["sku"] == "A005"]
        self.assertEqual([(row["location"], row["quantity"]) for row in inventory], [("NEW-LOC", 0.0)])
        self.assertEqual(self.db.list_movements("A005")[0]["movement_type"], "库位调整")

    def test_mobile_location_adjustment_moves_all_stock_without_changing_total(self):
        self.db.record_movement("A003", "入库", 5, "A-03", "2026-12-14 10:00:00", description="测试物料")
        self.db.record_movement("A003", "入库", 8, "B-03", "2026-12-14 10:01:00")

        before, after = self.db.adjust_material_location(
            "A003", "C-03", "2026-12-14 10:02:00", operator="手机端", note="货架调整"
        )
        self.assertEqual((before, after), (13, 13))
        self.assertEqual(self.db.list_locations("A003", only_positive=False), ["C-03"])
        self.assertEqual(self.db.get_balance("A003", "C-03"), 13)
        self.assertEqual(len(self._rows_for_sku("A003")), 1)

    def test_mobile_zero_quantity_cannot_create_a_new_material(self):
        with self.assertRaisesRegex(ValueError, "只能调整已有物料"):
            self.db.adjust_material_location("NEW-001", "A-01", "2026-12-14 10:00:00")

    def test_snapshot_import_is_adjustment_logged_and_zero_is_retained(self):
        self.db.set_snapshot_balance("A010", "测试物料", "A-10", 9)
        self.db.set_snapshot_balance("A010", "测试物料", "A-10", 0)
        rows = self.db.list_movements(sku="A010")
        self.assertEqual(self.db.get_balance("A010", "A-10"), 0)
        self.assertEqual(self.db.get_preferred_location("A010"), "A-10")
        self.assertEqual(rows[0]["movement_type"], "导入调整")
        self.assertEqual(rows[0]["delta_qty"], -9)
        self.assertEqual(len(self._rows_for_sku("A010")), 1)

    def test_import_addition_zero_keeps_material_and_updates_current_location(self):
        self.db.save_material("A006", "零数量导入测试")
        self.db.import_stock_additions([("A006", "零数量导入测试", "NEW-LOC", 0)])
        self.assertEqual(self.db.list_locations("A006", only_positive=False), ["NEW-LOC"])
        self.assertEqual(self.db.get_preferred_location("A006"), "NEW-LOC")
        self.assertEqual(self.db.list_inventory()[0]["quantity"], 0)
        self.assertEqual(self.db.list_movements("A006")[0]["movement_type"], "库位调整")

    def test_import_addition_moves_existing_stock_to_new_single_location(self):
        self.db.record_movement("A011", "入库", 10, "OLD", "2026-12-15 10:00:00", description="导入移动测试")
        self.db.import_stock_additions([("A011", "导入移动测试", "NEW", 0.25)])
        self.assertEqual(self.db.list_locations("A011", only_positive=False), ["NEW"])
        self.assertEqual(self.db.get_balance("A011", "OLD"), 0)
        self.assertEqual(self.db.get_balance("A011", "NEW"), 10.25)
        self.assertEqual(len(self._rows_for_sku("A011")), 1)

    def test_import_rejects_multiple_locations_for_one_material(self):
        with self.assertRaisesRegex(ValueError, "只能设置一个当前库位"):
            self.db.set_snapshot_balances([
                ("A012", "重复库位测试", "LOC-A", 1),
                ("A012", "重复库位测试", "LOC-B", 2),
            ])
        self.assertIsNone(self.db.get_material("A012"))

    def test_v321_deleted_zero_location_is_restored_from_movement_history(self):
        self.db.record_movement("A008", "入库", 2, "OLD-LOC", "2026-12-14 12:00:00", description="恢复位置测试")
        self.db.record_movement("A008", "出库", 2, "OLD-LOC", "2026-12-14 12:01:00")
        with self.db.connect() as conn:
            conn.execute("DELETE FROM stock_balances WHERE sku=?", ("A008",))
            conn.execute("PRAGMA user_version=2")

        reopened = WarehouseDB(self.db_path)
        self.assertEqual(reopened.get_preferred_location("A008"), "OLD-LOC")
        self.assertEqual(reopened.get_balance("A008", "OLD-LOC"), 0)
        self.assertEqual(reopened.list_locations("A008", only_positive=False), ["OLD-LOC"])

    def test_legacy_duplicate_location_rows_are_collapsed_without_losing_quantity(self):
        self.db.record_movement("A007", "入库", 3, "A-01", "2026-12-14 12:20:00", description="旧库位迁移")
        with self.db.connect() as conn:
            conn.execute("DROP INDEX idx_stock_balances_one_location")
            conn.execute(
                "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                ("A007", "OLD-ZERO", 0, "2026-12-14 12:21:00"),
            )
            conn.execute(
                "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                ("A007", "OLD-STOCK", 2, "2026-12-14 12:22:00"),
            )
            conn.execute("PRAGMA user_version=2")

        reopened = WarehouseDB(self.db_path)
        rows = self._rows_for_sku("A007")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["location"], "A-01")
        self.assertEqual(rows[0]["quantity"], 5)
        with self.assertRaises(sqlite3.IntegrityError):
            with reopened.connect() as conn:
                conn.execute(
                    "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                    ("A007", "SECOND-LOCATION", 1, "2026-12-14 12:23:00"),
                )

    def test_legacy_case_duplicate_material_records_are_merged(self):
        self.db.save_material("A009", "原物料")
        with self.db.connect() as conn:
            conn.execute("DROP INDEX idx_materials_sku_nocase")
            conn.execute(
                "INSERT INTO materials(sku, description, specification, created_at, updated_at) VALUES(?,?,?,?,?)",
                ("a009", "重复物料", "SPEC-2", "2026-12-01", "2026-12-02"),
            )
            conn.execute(
                "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                ("A009", "LOC-A", 3, "2026-12-01"),
            )
            conn.execute(
                "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                ("a009", "LOC-B", 2, "2026-12-02"),
            )
            # Make the duplicate material the newest record and give it a
            # matching latest movement so migration can select its location.
            conn.execute("UPDATE materials SET updated_at=? WHERE sku=?", ("9999-12-02", "a009"))
            conn.execute(
                "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, "
                "delta_qty, balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("a009", "重复物料", "SPEC-2", "库位调整", 0, 0, 0, 0,
                 "LOC-B", "2026-12-02 10:00:00", "测试", "迁移位置测试", "2026-12-02 10:00:00"),
            )
            conn.execute("PRAGMA user_version=2")

        reopened = WarehouseDB(self.db_path)
        self.assertEqual(len(reopened.list_materials()), 1)
        self.assertEqual(len(reopened.list_inventory()), 1)
        row = reopened.list_inventory()[0]
        self.assertEqual(row["quantity"], 5)
        self.assertEqual(reopened.get_preferred_location("A009"), "LOC-B")
        self.assertEqual(reopened.get_material("A009")["description"], "重复物料")


    def test_reverse_inbound_updates_stock_in_place_without_new_movement(self):
        self.db.record_movement("REV-IN", "入库", 5, "R-01", "2026-12-24 09:00:00", description="撤销入库测试")
        original = self.db.list_movements(sku="REV-IN")[0]
        before_count = len(self.db.list_movements(sku="REV-IN"))

        result = self.db.reverse_movements([original["id"]], operator="电脑端", reason="误入库")

        self.assertEqual(result["selected_count"], 1)
        self.assertEqual(result["reversed_count"], 1)
        self.assertEqual(self.db.get_balance("REV-IN", "R-01"), 0)
        rows = self.db.list_movements(sku="REV-IN")
        self.assertEqual(len(rows), before_count)
        self.assertEqual([row["movement_type"] for row in rows], ["入库"])
        source = next(row for row in rows if row["id"] == original["id"])
        self.assertTrue(source["reversed_at"])
        self.assertEqual(source["reversed_by"], "电脑端")
        self.assertEqual(source["reversal_reason"], "误入库")
        with self.assertRaisesRegex(ValueError, "已经撤销"):
            self.db.reverse_movements([original["id"]], reason="重复撤销")

    def test_reverse_outbound_adds_quantity_back_to_current_stock(self):
        self.db.record_movement("REV-OUT", "入库", 10, "R-02", "2026-12-24 10:00:00", description="撤销出库测试")
        self.db.record_movement("REV-OUT", "出库", 3, "R-02", "2026-12-24 10:01:00")
        outbound = next(row for row in self.db.list_movements(sku="REV-OUT") if row["movement_type"] == "出库")

        self.db.reverse_movements([outbound["id"]], reason="误出库")

        self.assertEqual(self.db.get_balance("REV-OUT", "R-02"), 10)
        source = next(row for row in self.db.list_movements(sku="REV-OUT") if row["id"] == outbound["id"])
        self.assertTrue(source["reversed_at"])
        self.assertEqual(source["reversal_reason"], "误出库")
        self.assertEqual(len(self.db.list_movements(sku="REV-OUT")), 2)

    def test_can_reverse_older_inbound_after_later_movements_and_keep_current_location(self):
        self.db.record_movement("REV-OLD-IN", "入库", 10, "OLD-LOC", "2026-12-24 11:00:00", description="较早入库")
        older = next(row for row in self.db.list_movements(sku="REV-OLD-IN") if row["movement_type"] == "入库")
        self.db.record_movement("REV-OLD-IN", "入库", 5, "NEW-LOC", "2026-12-24 11:01:00")
        self.db.record_movement("REV-OLD-IN", "出库", 3, "NEW-LOC", "2026-12-24 11:02:00")
        before_count = len(self.db.list_movements(sku="REV-OLD-IN"))

        self.db.reverse_movements([older["id"]], reason="较早入库录入错误")

        self.assertEqual(self.db.get_balance("REV-OLD-IN", "NEW-LOC"), 2)
        self.assertEqual(self.db.get_preferred_location("REV-OLD-IN"), "NEW-LOC")
        self.assertEqual(len(self.db.list_movements(sku="REV-OLD-IN")), before_count)
        source = next(row for row in self.db.list_movements(sku="REV-OLD-IN") if row["id"] == older["id"])
        self.assertTrue(source["reversed_at"])

    def test_can_reverse_older_outbound_after_later_movements(self):
        self.db.record_movement("REV-OLD-OUT", "入库", 10, "R-04", "2026-12-24 12:00:00", description="较早出库测试")
        self.db.record_movement("REV-OLD-OUT", "出库", 3, "R-04", "2026-12-24 12:01:00")
        older_outbound = next(row for row in self.db.list_movements(sku="REV-OLD-OUT") if row["movement_type"] == "出库")
        self.db.record_movement("REV-OLD-OUT", "出库", 2, "R-04", "2026-12-24 12:02:00")

        self.db.reverse_movements([older_outbound["id"]], reason="较早出库录入错误")

        self.assertEqual(self.db.get_balance("REV-OLD-OUT", "R-04"), 8)
        self.assertTrue(next(
            row for row in self.db.list_movements(sku="REV-OLD-OUT")
            if row["id"] == older_outbound["id"]
        )["reversed_at"])

    def test_batch_reverse_aggregates_selected_rows_without_adding_rows(self):
        self.db.record_movement("REV-BATCH", "入库", 10, "R-03", "2026-12-24 13:00:00", description="批量撤销测试")
        self.db.record_movement("REV-BATCH", "出库", 4, "R-03", "2026-12-24 13:01:00")
        rows = self.db.list_movements(sku="REV-BATCH")
        selected_ids = [row["id"] for row in rows if row["movement_type"] in ("入库", "出库")]
        before_count = len(rows)

        result = self.db.reverse_movements(selected_ids, reason="连续误操作批量撤销")

        self.assertEqual(result["selected_count"], 2)
        self.assertEqual(result["reversed_count"], 2)
        self.assertEqual(self.db.get_balance("REV-BATCH", "R-03"), 0)
        self.assertEqual(len(self.db.list_movements(sku="REV-BATCH")), before_count)
        self.assertEqual(
            len([row for row in self.db.list_movements(sku="REV-BATCH") if row["movement_type"] == "撤销"]),
            0,
        )
        self.assertTrue(all(
            row["reversed_at"] for row in self.db.list_movements(sku="REV-BATCH")
        ))

    def test_reversing_old_inbound_is_rejected_only_when_it_would_make_stock_negative(self):
        self.db.record_movement("REV-LOW", "入库", 10, "R-05", "2026-12-24 14:00:00", description="库存不足撤销测试")
        inbound = next(row for row in self.db.list_movements(sku="REV-LOW") if row["movement_type"] == "入库")
        self.db.record_movement("REV-LOW", "出库", 9, "R-05", "2026-12-24 14:01:00")
        before_count = len(self.db.list_movements(sku="REV-LOW"))

        with self.assertRaisesRegex(ValueError, "不足以撤销"):
            self.db.reverse_movements([inbound["id"]], reason="错误入库但库存已用掉")

        self.assertEqual(self.db.get_balance("REV-LOW", "R-05"), 1)
        self.assertEqual(len(self.db.list_movements(sku="REV-LOW")), before_count)
        source = next(row for row in self.db.list_movements(sku="REV-LOW") if row["id"] == inbound["id"])
        self.assertFalse(source["reversed_at"])

    def test_batch_reversal_is_atomic_when_one_sku_would_become_negative(self):
        self.db.record_movement("REV-ATOMIC-A", "入库", 5, "R-A", "2026-12-24 15:00:00", description="原子性测试A")
        inbound_a = next(row for row in self.db.list_movements(sku="REV-ATOMIC-A") if row["movement_type"] == "入库")
        self.db.record_movement("REV-ATOMIC-A", "出库", 4, "R-A", "2026-12-24 15:01:00")
        self.db.record_movement("REV-ATOMIC-B", "入库", 8, "R-B", "2026-12-24 15:02:00", description="原子性测试B")
        inbound_b = next(row for row in self.db.list_movements(sku="REV-ATOMIC-B") if row["movement_type"] == "入库")

        with self.assertRaisesRegex(ValueError, "不足以撤销"):
            self.db.reverse_movements([inbound_a["id"], inbound_b["id"]], reason="跨物料批量撤销")

        self.assertEqual(self.db.get_balance("REV-ATOMIC-A", "R-A"), 1)
        self.assertEqual(self.db.get_balance("REV-ATOMIC-B", "R-B"), 8)
        a_source = next(row for row in self.db.list_movements(sku="REV-ATOMIC-A") if row["id"] == inbound_a["id"])
        b_source = next(row for row in self.db.list_movements(sku="REV-ATOMIC-B") if row["id"] == inbound_b["id"])
        self.assertFalse(a_source["reversed_at"])
        self.assertFalse(b_source["reversed_at"])
        self.assertEqual(len([row for row in self.db.list_movements(sku="REV-ATOMIC-B") if row["movement_type"] == "撤销"]), 0)


if __name__ == "__main__":
    unittest.main()

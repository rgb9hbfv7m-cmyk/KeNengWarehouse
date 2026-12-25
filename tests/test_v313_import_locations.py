from pathlib import Path
import sys
from openpyxl import Workbook
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from db import WarehouseDB
from excel_io import import_snapshot


def _write_import(path, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(["物料号", "物料名称", "规格型号", "数量", "库位"])
    for row in rows:
        ws.append(row)
    wb.save(path)


def test_zero_import_updates_location_and_preserves_existing_quantity(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("MAT-LOC-01", "库位迁移物料", "SPEC-01")
    db.record_movement("MAT-LOC-01", "入库", 12, "OLD-A-01", "2026-12-04 08:00:00")

    xlsx = tmp_path / "new_location.xlsx"
    _write_import(xlsx, [["MAT-LOC-01", "库位迁移物料", "SPEC-01", 0, "NEW-B-02"]])

    count, _ = import_snapshot(xlsx, db)
    rows = [r for r in db.list_inventory() if r["sku"] == "MAT-LOC-01"]
    assert count == 1
    assert len(rows) == 1
    assert rows[0]["location"] == "NEW-B-02"
    assert rows[0]["quantity"] == 12
    assert db.get_balance("MAT-LOC-01", "OLD-A-01") == 0
    logs = db.list_movements(sku="MAT-LOC-01")
    assert any(r["location"] == "OLD-A-01" and r["movement_type"] == "库位调整" and r["delta_qty"] == -12 for r in logs)
    assert any(r["location"] == "NEW-B-02" and r["movement_type"] == "库位调整" and r["delta_qty"] == 12 for r in logs)
    assert any(r["location"] == "OLD-A-01" and r["movement_type"] == "入库" for r in logs)


def test_import_quantity_is_added_to_existing_balance(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("MAT-1", "入库", 5, "A-01", "2026-12-04 08:00:00", description="物料1")

    xlsx = tmp_path / "add_quantity.xlsx"
    _write_import(xlsx, [["MAT-1", "物料1", "", 3, "A-01"]])
    import_snapshot(xlsx, db)
    assert db.get_balance("MAT-1", "A-01") == 8

    # Importing zero on the same location must not reset or change the balance.
    _write_import(xlsx, [["MAT-1", "物料1", "", 0, "A-01"]])
    import_snapshot(xlsx, db)
    assert db.get_balance("MAT-1", "A-01") == 8


def test_inbound_and_import_enforce_one_current_location_and_preserve_total(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("MAT-1", "入库", 5, "A-01", "2026-12-04 08:00:00", description="物料1")
    db.record_movement("MAT-1", "入库", 4, "A-02", "2026-12-04 08:01:00")
    db.record_movement("MAT-1", "入库", 6, "B-01", "2026-12-04 08:02:00")
    db.record_movement("MAT-2", "入库", 7, "C-01", "2026-12-04 08:03:00", description="物料2")

    xlsx = tmp_path / "single_location.xlsx"
    _write_import(xlsx, [["MAT-1", "物料1", "", 5, "B-02"]])
    import_snapshot(xlsx, db)

    rows = [r for r in db.list_inventory() if r["sku"] == "MAT-1"]
    assert [(r["location"], r["quantity"]) for r in rows] == [("B-02", 20)]
    assert db.get_balance("MAT-1", "A-01") == 0
    assert db.get_balance("MAT-1", "A-02") == 0
    assert db.get_balance("MAT-1", "B-01") == 0
    assert db.get_balance("MAT-2", "C-01") == 7
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM stock_balances WHERE sku=?", ("MAT-1",)).fetchone()[0] == 1


def test_zero_quantity_on_new_material_records_location_hint_and_zero_inventory_row(tmp_path):
    from mobile_lookup import lookup_material_payload

    db = WarehouseDB(tmp_path / "warehouse.db")
    xlsx = tmp_path / "new_zero.xlsx"
    _write_import(xlsx, [["NEW-01", "新物料", "型号X", 0, "R-01"]])
    import_snapshot(xlsx, db)

    rows = [r for r in db.list_inventory() if r["sku"] == "NEW-01"]
    assert [(r["location"], r["quantity"]) for r in rows] == [("R-01", 0.0)]
    assert db.list_locations("NEW-01") == []
    assert db.list_locations("NEW-01", only_positive=False) == ["R-01"]
    payload = lookup_material_payload(db, "NEW-01")
    assert payload["locations"] == []
    assert payload["total"] == 0
    assert payload["preferred_location"] == "R-01"


def test_import_invalid_data_is_atomic(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("MAT-1", "入库", 5, "A-01", "2026-12-04 08:00:00", description="物料1")
    xlsx = tmp_path / "invalid.xlsx"
    _write_import(xlsx, [
        ["MAT-1", "物料1", "", 0, "B-01"],
        ["MAT-1", "物料1", "", -1, "C-01"],
    ])
    with pytest.raises(ValueError):
        import_snapshot(xlsx, db)
    assert db.get_balance("MAT-1", "A-01") == 5
    assert db.get_balance("MAT-1", "B-01") == 0
    assert db.list_locations("MAT-1", only_positive=False) == ["A-01"]


def test_import_overwrites_previous_location_without_creating_duplicate_zero_rows(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("MAT-OVERWRITE", "入库", 10, "OLD-STOCK", "2026-12-04 08:00:00", description="覆盖库位")

    xlsx = tmp_path / "overwrite.xlsx"
    _write_import(xlsx, [["MAT-OVERWRITE", "覆盖库位", "", 0, "NEW-LOCATION"]])
    import_snapshot(xlsx, db)

    rows = [r for r in db.list_inventory() if r["sku"] == "MAT-OVERWRITE"]
    assert [(r["location"], r["quantity"]) for r in rows] == [("NEW-LOCATION", 10)]
    assert db.get_balance("MAT-OVERWRITE", "OLD-STOCK") == 0
    assert db.list_locations("MAT-OVERWRITE") == ["NEW-LOCATION"]
    assert db.list_locations("MAT-OVERWRITE", only_positive=False) == ["NEW-LOCATION"]
    with db.connect() as conn:
        assert conn.execute(
            "SELECT COUNT(*) FROM stock_balances WHERE sku=?", ("MAT-OVERWRITE",)
        ).fetchone()[0] == 1

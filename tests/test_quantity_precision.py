from openpyxl import Workbook, load_workbook
import pytest

from db import WarehouseDB, format_quantity, normalize_quantity
from excel_io import export_workbook, import_snapshot, make_template


def test_quantity_formatter_always_shows_two_decimal_places():
    assert format_quantity(1) == "1.00"
    assert format_quantity(1.5) == "1.50"
    assert format_quantity(0.05) == "0.05"
    assert format_quantity(1234.5) == "1,234.50"
    assert format_quantity(1.236) == "1.24"


def test_quantity_parser_accepts_up_to_two_decimal_places():
    assert normalize_quantity("0.25") == 0.25
    assert normalize_quantity("1.5") == 1.5
    assert normalize_quantity("1.2300") == 1.23
    with pytest.raises(ValueError, match="最多保留两位小数"):
        normalize_quantity("0.001")


def test_desktop_quantity_parser_accepts_fractional_values():
    from app import parse_quantity

    assert parse_quantity("0.25") == 0.25
    assert parse_quantity("1.5") == 1.5
    with pytest.raises(ValueError, match="最多保留两位小数"):
        parse_quantity("1.234")


def test_fractional_inbound_outbound_and_ledger_are_cent_exact(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("QTY-01", "入库", "0.10", "A-01", "2026-12-17 10:00:00", description="小数物料")
    db.record_movement("QTY-01", "入库", "0.20", "A-01", "2026-12-17 10:01:00")
    before, after = db.record_movement("QTY-01", "出库", "0.15", "A-01", "2026-12-17 10:02:00")
    assert before == 0.30
    assert after == 0.15
    assert db.get_balance("QTY-01", "A-01") == 0.15
    ledger = db.list_movements(sku="QTY-01")
    assert ledger[0]["quantity"] == 0.15
    assert ledger[0]["delta_qty"] == -0.15
    assert ledger[0]["balance_before"] == 0.30
    assert ledger[0]["balance_after"] == 0.15
    assert format_quantity(db.dashboard_stats()["total_qty"]) == "0.15"


def test_fractional_outbound_cannot_create_negative_stock(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("QTY-02", "入库", "0.30", "A-01", "2026-12-17 10:00:00", description="小数物料")
    with pytest.raises(ValueError, match="库存不足"):
        db.record_movement("QTY-02", "出库", "0.31", "A-01", "2026-12-17 10:01:00")
    assert db.get_balance("QTY-02", "A-01") == 0.30


def test_movement_rejects_more_than_two_decimal_places(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    with pytest.raises(ValueError, match="最多保留两位小数"):
        db.record_movement("QTY-03", "入库", "0.125", "A-01", "2026-12-17 10:00:00", description="小数物料")
    assert db.get_material("QTY-03") is None


def test_fractional_excel_import_and_export_formats_quantities(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    source = tmp_path / "fractional.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["物料号", "物料名称", "数量", "库位"])
    ws.append(["QTY-04", "Excel小数物料", 0.25, "B-01"])
    wb.save(source)
    import_snapshot(source, db)
    assert db.get_balance("QTY-04", "B-01") == 0.25

    template = tmp_path / "template.xlsx"
    make_template(template)
    template_wb = load_workbook(template)
    assert template_wb.active["D2"].number_format == '#,##0.00;[Red]-#,##0.00'

    output = tmp_path / "export.xlsx"
    export_workbook(output, db)
    exported = load_workbook(output, data_only=False)
    inventory = exported["当前库存"]
    assert inventory["E2"].value == 0.25
    assert inventory["E2"].number_format == '#,##0.00;[Red]-#,##0.00'
    logs = exported["出入库日志"]
    assert logs["G2"].number_format == '#,##0.00;[Red]-#,##0.00'
    assert logs["J2"].number_format == '#,##0.00;[Red]-#,##0.00'


def test_excel_import_rejects_more_than_two_decimal_places(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    source = tmp_path / "too_precise.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["物料号", "物料名称", "数量", "库位"])
    ws.append(["QTY-05", "超精度物料", 0.125, "B-01"])
    wb.save(source)
    with pytest.raises(ValueError, match="最多保留两位小数"):
        import_snapshot(source, db)
    assert db.get_material("QTY-05") is None


def test_legacy_database_quantity_precision_is_migrated_once(tmp_path):
    import sqlite3

    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE materials (sku TEXT PRIMARY KEY, description TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE stock_balances (sku TEXT NOT NULL, location TEXT NOT NULL, quantity REAL NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, PRIMARY KEY (sku, location));
        CREATE TABLE movements (id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL, description_snapshot TEXT NOT NULL, movement_type TEXT NOT NULL, quantity REAL NOT NULL, delta_qty REAL NOT NULL, balance_before REAL NOT NULL, balance_after REAL NOT NULL, location TEXT NOT NULL, occurred_at TEXT NOT NULL, operator TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        INSERT INTO materials VALUES ('QTY-06', '旧数据', '2026-01-01', '2026-01-01');
        INSERT INTO stock_balances VALUES ('QTY-06', 'A-01', 1.236, '2026-01-01');
        INSERT INTO stock_balances VALUES ('QTY-06', 'OLD-ZERO', 0, '2026-01-01');
        INSERT INTO movements (sku, description_snapshot, movement_type, quantity, delta_qty, balance_before, balance_after, location, occurred_at, created_at)
        VALUES ('QTY-06', '旧数据', '入库', 1.236, 1.236, 0, 1.236, 'A-01', '2026-01-01', '2026-01-01');
        PRAGMA user_version = 1;
    """)
    conn.commit()
    conn.close()

    db = WarehouseDB(path)
    assert db.get_balance("QTY-06", "A-01") == 1.24
    assert db.get_balance("QTY-06", "OLD-ZERO") == 0
    assert db.list_locations("QTY-06") == ["A-01"]
    assert [r["location"] for r in db.list_inventory() if r["sku"] == "QTY-06"] == ["A-01"]
    movement = db.list_movements(sku="QTY-06")[0]
    assert movement["quantity"] == 1.24
    assert movement["delta_qty"] == 1.24
    assert movement["balance_after"] == 1.24
    with db.connect() as migrated:
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == 3


def test_mobile_movement_api_accepts_fractional_quantities(tmp_path, monkeypatch):
    import mobile_server

    db = WarehouseDB(tmp_path / "mobile.db")
    monkeypatch.setattr(mobile_server, "db", db)
    client = mobile_server.app.test_client()
    first = client.post("/api/movement", json={
        "sku": "QTY-07", "movement_type": "入库", "quantity": "0.25",
        "location": "A-01", "description": "手机小数物料"
    })
    assert first.status_code == 200
    assert first.get_json()["balance_after"] == 0.25
    second = client.post("/api/movement", json={
        "sku": "QTY-07", "movement_type": "出库", "quantity": "0.10",
        "location": "A-01"
    })
    assert second.status_code == 200
    assert second.get_json()["balance_after"] == 0.15
    rejected = client.post("/api/movement", json={
        "sku": "QTY-07", "movement_type": "出库", "quantity": "0.001",
        "location": "A-01"
    })
    assert rejected.status_code == 400
    assert "最多保留两位小数" in rejected.get_json()["error"]

def test_fractional_location_adjustment_and_excel_additions_keep_cents(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("QTY-08", "入库", "0.10", "A-01", "2026-12-17 11:00:00", description="转库小数")
    db.record_movement("QTY-08", "入库", "0.20", "B-01", "2026-12-17 11:01:00")
    before, after = db.adjust_material_location("QTY-08", "C-01", "2026-12-17 11:02:00")
    assert before == 0.30
    assert after == 0.30
    assert db.get_balance("QTY-08", "C-01") == 0.30
    assert db.dashboard_stats()["total_qty"] == 0.30
    from mobile_lookup import lookup_material_payload
    assert lookup_material_payload(db, "QTY-08")["total"] == 0.30

    db.import_stock_additions([("QTY-08", "转库小数", "C-01", "0.15")])
    assert db.get_balance("QTY-08", "C-01") == 0.45
    assert db.dashboard_stats()["total_qty"] == 0.45


def test_desktop_quantity_input_formats_valid_values_without_hiding_excess_precision():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert 'widget.bind("<FocusOut>", lambda e, w=widget: self._format_quantity_entry(w))' in source
    assert "value = normalize_quantity(raw)" in source
    assert "self._format_quantity_entry" in source
    assert 'widget.insert(0, f"{value:.2f}")' in source


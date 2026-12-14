from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT))

from db import WarehouseDB, normalize_sku
from excel_io import make_template, import_snapshot, export_workbook


def test_sku_normalization_removes_invisible_ios_marks_and_nfkc():
    assert normalize_sku("\ufeffKN.XI.31.01.01.0019\u200b\r\n") == "KN.XI.31.01.01.0019"
    assert normalize_sku("ＫＮ．ＸＩ．３１．０１．０１．００１９") == "KN.XI.31.01.01.0019"


def test_existing_material_is_found_with_ios_invisible_mark(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("KN.XI.31.01.01.0019", "测试物料", "规格-A")
    db.record_movement("KN.XI.31.01.01.0019", "入库", 4, "A-01", "2026-12-03 10:00:00")

    material = db.get_material("\ufeffKN.XI.31.01.01.0019\u200b")
    assert material is not None
    assert material["sku"] == "KN.XI.31.01.01.0019"
    assert material["specification"] == "规格-A"
    assert db.get_balance("\u200bKN.XI.31.01.01.0019", "A-01") == 4


def test_v29_database_migrates_without_losing_material_or_stock(tmp_path):
    path = tmp_path / "old_v29.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE materials (sku TEXT PRIMARY KEY, description TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE stock_balances (sku TEXT NOT NULL, location TEXT NOT NULL, quantity REAL NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, PRIMARY KEY (sku, location));
        CREATE TABLE movements (id INTEGER PRIMARY KEY AUTOINCREMENT, sku TEXT NOT NULL, description_snapshot TEXT NOT NULL, movement_type TEXT NOT NULL, quantity REAL NOT NULL, delta_qty REAL NOT NULL, balance_before REAL NOT NULL, balance_after REAL NOT NULL, location TEXT NOT NULL, occurred_at TEXT NOT NULL, operator TEXT NOT NULL DEFAULT '', note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
        INSERT INTO materials VALUES ('A-100', '旧版物料名称', '2026-01-01', '2026-01-01');
        INSERT INTO stock_balances VALUES ('A-100', 'A-01', 12, '2026-01-01');
    """)
    conn.commit()
    conn.close()

    db = WarehouseDB(path)
    material = db.get_material("A-100")
    assert material["description"] == "旧版物料名称"
    assert material["specification"] == ""
    assert db.get_balance("A-100", "A-01") == 12
    with db.connect() as migrated:
        material_columns = {r[1] for r in migrated.execute("PRAGMA table_info(materials)")}
        movement_columns = {r[1] for r in migrated.execute("PRAGMA table_info(movements)")}
    assert "specification" in material_columns
    assert "specification_snapshot" in movement_columns


def test_old_snapshot_without_spec_column_preserves_existing_spec(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("A-101", "电缆组件", "CAB-10M")
    db.set_snapshot_balance("A-101", "电缆组件", "A-01", 6)
    assert db.get_material("A-101")["specification"] == "CAB-10M"


def test_excel_template_and_export_include_name_and_specification(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    template = tmp_path / "template.xlsx"
    make_template(template)
    wb = load_workbook(template, data_only=True)
    assert list(wb.active.values)[0] == ("物料号", "物料名称", "规格型号", "数量", "库位")
    import_snapshot(template, db)
    assert db.get_material("MAT-001")["specification"] == "型号-A"

    out = tmp_path / "export.xlsx"
    export_workbook(out, db)
    exported = load_workbook(out, data_only=True)
    assert list(exported["当前库存"].values)[0][:3] == ("物料号", "物料名称", "规格型号")
    assert list(exported["物料档案"].values)[0][:3] == ("物料号", "物料名称", "规格型号")


def test_legacy_excel_description_header_is_still_supported(tmp_path):
    from openpyxl import Workbook
    db = WarehouseDB(tmp_path / "warehouse.db")
    legacy = tmp_path / "legacy.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["物料号", "描述", "数量", "库位"])
    ws.append(["OLD-01", "旧版模板物料", 3, "B-02"])
    wb.save(legacy)
    import_snapshot(legacy, db)
    item = db.get_material("OLD-01")
    assert item["description"] == "旧版模板物料"
    assert item["specification"] == ""
    assert db.get_balance("OLD-01", "B-02") == 3



def test_legacy_excel_without_spec_column_does_not_erase_existing_spec(tmp_path):
    from openpyxl import Workbook
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("OLD-02", "原物料名称", "SPEC-KEEP")
    legacy = tmp_path / "legacy_existing.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["物料号", "描述", "数量", "库位"])
    ws.append(["OLD-02", "更新名称", 5, "A-03"])
    wb.save(legacy)
    import_snapshot(legacy, db)
    material = db.get_material("OLD-02")
    assert material["description"] == "更新名称"
    assert material["specification"] == "SPEC-KEEP"
    assert db.get_balance("OLD-02", "A-03") == 5

def test_desktop_and_mobile_import_one_canonical_database_path():
    from app_paths import DB_PATH
    app_source = (ROOT / "app.py").read_text(encoding="utf-8")
    mobile_source = (ROOT / "mobile_server.py").read_text(encoding="utf-8")
    assert "from app_paths import APP_HOME, DB_PATH, ensure_data_dirs" in app_source
    assert "from app_paths import APP_HOME, DB_PATH, ensure_data_dirs" in mobile_source
    assert DB_PATH.name == "warehouse.db"


def test_mobile_lookup_query_route_matches_normalized_sku_and_returns_spec(tmp_path, monkeypatch):
    import mobile_server
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("KN.XI.31.01.01.0019", "测试物料", "MODEL-001")
    db.record_movement("KN.XI.31.01.01.0019", "入库", 9, "A-01", "2026-12-03 10:00:00")
    monkeypatch.setattr(mobile_server, "db", db)
    client = mobile_server.app.test_client()

    response = client.get("/api/lookup", query_string={"sku": "\ufeffKN.XI.31.01.01.0019\u200b"})
    payload = response.get_json()
    assert response.status_code == 200
    assert payload["found"] is True
    assert payload["sku"] == "KN.XI.31.01.01.0019"
    assert payload["total"] == 9
    assert payload["specification"] == "MODEL-001"


def test_mobile_lookup_legacy_path_route_still_works(tmp_path, monkeypatch):
    import mobile_server
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("MAT.002", "路径兼容物料")
    monkeypatch.setattr(mobile_server, "db", db)
    payload = mobile_server.app.test_client().get("/api/lookup/MAT.002").get_json()
    assert payload["found"] is True
    assert payload["description"] == "路径兼容物料"


def test_desktop_has_refresh_and_sku_copy_shortcuts():
    source = (ROOT / "app.py").read_text(encoding="utf-8")
    assert 'text="刷新数据"' in source
    assert 'selectmode="extended"' in source
    assert '"<Control-c>"' in source
    assert '"<Double-1>"' in source
    assert "copy_selected_skus" in source


def test_mobile_lookup_service_returns_existing_material_and_canonical_balance(tmp_path):
    from mobile_lookup import lookup_material_payload

    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("KN.XI.31.01.01.0019", "测试物料", "MODEL-001")
    db.record_movement("KN.XI.31.01.01.0019", "入库", 6, "A-01", "2026-12-03 10:00:00")

    result = lookup_material_payload(db, "\ufeffＫＮ．ＸＩ．３１．０１．０１．００１９\u200b\r\n")
    assert result["found"] is True
    assert result["sku"] == "KN.XI.31.01.01.0019"
    assert result["total"] == 6
    assert result["specification"] == "MODEL-001"
    assert result["preferred_location"] == "A-01"


def test_iphone_style_sku_inbound_updates_existing_item_not_duplicate(tmp_path):
    db = WarehouseDB(tmp_path / "warehouse.db")
    db.save_material("KN.XI.31.01.01.0019", "测试物料", "MODEL-001")
    db.record_movement("KN.XI.31.01.01.0019", "入库", 6, "A-01", "2026-12-03 10:00:00")

    db.record_movement("\ufeffKN.XI.31.01.01.0019\u200b", "入库", 2, "A-01", "2026-12-03 10:05:00")

    assert len(db.list_materials()) == 1
    assert db.get_balance("KN.XI.31.01.01.0019", "A-01") == 8
    assert db.get_material("KN.XI.31.01.01.0019")["specification"] == "MODEL-001"


def test_mobile_lookup_prefers_latest_location_adjustment(tmp_path):
    from mobile_lookup import lookup_material_payload

    db = WarehouseDB(tmp_path / "warehouse.db")
    db.record_movement("MAT-MOVE", "入库", 12, "OLD-01", "2026-12-14 10:00:00", description="位置迁移测试")
    db.adjust_material_location("MAT-MOVE", "NEW-02", "2026-12-14 10:01:00")

    result = lookup_material_payload(db, "MAT-MOVE")
    assert result["preferred_location"] == "NEW-02"
    assert result["locations"] == [{"location": "NEW-02", "quantity": 12.0}]

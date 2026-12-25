"""Excel import/export helpers. Imported quantities are additions; locations are replaced."""
from __future__ import annotations

from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from db import WarehouseDB, normalize_quantity

HEADERS = ["物料号", "物料名称", "规格型号", "数量", "库位"]


def _safe_excel_text(value):
    if value is None:
        return ""
    text = str(value)
    if text.startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def make_template(path: str | Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "库存导入模板"
    ws.append(HEADERS)
    ws.append(["MAT-001", "示例物料", "型号-A", 10, "A-01-01"])
    ws.append(["MAT-002", "示例物料2", "规格-B", 0, "B-01-01"])
    _format_sheet(ws)
    guide = wb.create_sheet("导入说明")
    guide.append(["字段", "说明"])
    guide.append(["物料号", "必填；每个物料号在导入文件中只能出现一次，系统按物料号唯一识别物料。"])
    guide.append(["物料名称", "必填；若物料号已存在，会更新物料名称。旧版模板中的“描述”列也兼容。"])
    guide.append(["规格型号", "选填；用于记录物料规格、型号或订货型号。"])
    guide.append(["数量", "必填；非负数；表示本次导入增加的数量，会与当前库存累加。填写 0 表示数量不变，可只更新库位；库存为 0 的物料及其当前库位仍会保留。"])
    guide.append(["库位", "必填；每个物料号只能设置一个当前库位。导入的新库位会覆盖原当前库位，原有库存整体迁移到新库位；即使数量为 0，也会保存物料和当前库位，便于以后再次入库。"])
    guide.append(["库位更新规则", "仅更新本次 Excel 中出现的物料号；一个物料号只能有一条导入记录和一个当前库位。若库位变化，原有库存会整体迁移到新库位，库存总量不减少。其他物料不受影响，历史出入库流水保留。"])
    guide.append(["注意", "导入数量采用累加模式：导入 5.00 表示增加 5.00，导入 0.00 表示数量不变。库位迁移生成“库位调整”流水，新增数量生成“导入调整”流水。导入前请备份数据库。"] )
    _format_sheet(guide)
    wb.save(path)


def import_snapshot(path: str | Path, db: WarehouseDB) -> tuple[int, int]:
    """Import Excel additions and apply the listed locations as the latest set."""
    wb = load_workbook(path, data_only=True, read_only=True)
    ws = wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    try:
        header = next(rows)
    except StopIteration:
        raise ValueError("Excel 文件为空。")
    normalized = {str(v).strip(): i for i, v in enumerate(header) if v is not None}
    aliases = {
        "物料号": ["物料号", "物料编号", "SKU", "料号"],
        "物料名称": ["物料名称", "描述", "物料描述", "名称", "品名"],
        "规格型号": ["规格型号", "规格", "型号", "物料规格", "型号规格"],
        "数量": ["数量", "库存数量", "库存", "Qty"],
        "库位": ["库位", "库位号", "位置", "Location"],
    }
    indexes = {}
    for key, names in aliases.items():
        for name in names:
            if name in normalized:
                indexes[key] = normalized[name]
                break
        if key not in indexes and key != "规格型号":
            raise ValueError(f"缺少必需列：{key}。当前表头：{', '.join(normalized.keys())}")

    parsed = []
    seen = set()
    locations_by_sku = {}
    for excel_row, row in enumerate(rows, start=2):
        if not row or all(v is None or str(v).strip() == "" for v in row):
            continue
        try:
            sku = str(row[indexes["物料号"]]).strip() if row[indexes["物料号"]] is not None else ""
            name = str(row[indexes["物料名称"]]).strip() if row[indexes["物料名称"]] is not None else ""
            spec_idx = indexes.get("规格型号")
            specification = str(row[spec_idx]).strip() if spec_idx is not None and spec_idx < len(row) and row[spec_idx] is not None else ""
            location = str(row[indexes["库位"]]).strip() if row[indexes["库位"]] is not None else ""
            qty_raw = row[indexes["数量"]] if indexes["数量"] < len(row) else None
            if qty_raw is None or isinstance(qty_raw, bool):
                raise ValueError("数量为空或格式错误")
            qty = normalize_quantity(qty_raw)
            if qty < 0:
                raise ValueError("数量必须为非负数")
            if not sku or not name or not location:
                raise ValueError("物料号、物料名称、库位不能为空")
            normalized_sku = sku.casefold()
            previous_location = locations_by_sku.setdefault(normalized_sku, location)
            if previous_location.casefold() != location.casefold():
                raise ValueError(f"同一物料只能设置一个当前库位：{sku}（{previous_location} / {location}）")
            key = normalized_sku
            if key in seen:
                raise ValueError(f"同一物料在导入文件中只能出现一次：{sku}")
            seen.add(key)
            if spec_idx is None:
                parsed.append((sku, name, location, qty))
            else:
                parsed.append((sku, name, specification, location, qty))
        except Exception as exc:
            raise ValueError(f"第 {excel_row} 行数据错误：{exc}") from exc

    if not parsed:
        raise ValueError("没有可导入的数据行。")
    db.import_stock_additions(parsed)
    return len(parsed), len(parsed)


def export_workbook(path: str | Path, db: WarehouseDB) -> None:
    wb = Workbook()
    inventory = wb.active
    inventory.title = "当前库存"
    inventory.append(["物料号", "物料名称", "规格型号", "库位", "库存数量", "最后更新时间"])
    for row in db.list_inventory():
        inventory.append([
            _safe_excel_text(row["sku"]), _safe_excel_text(row["description"]),
            _safe_excel_text(row.get("specification", "")), _safe_excel_text(row["location"]),
            row["quantity"], row["updated_at"],
        ])
    _format_sheet(inventory)

    materials = wb.create_sheet("物料档案")
    materials.append(["物料号", "物料名称", "规格型号", "建档时间", "更新时间"])
    for row in db.list_materials():
        materials.append([
            _safe_excel_text(row["sku"]), _safe_excel_text(row["description"]),
            _safe_excel_text(row.get("specification", "")), row["created_at"], row["updated_at"],
        ])
    _format_sheet(materials)

    logs = wb.create_sheet("出入库日志")
    logs.append(["记录ID", "业务类型", "物料号", "物料名称", "规格型号", "库位", "数量", "库存变化", "变化前库存", "变化后库存", "业务时间", "操作人", "备注", "是否撤销", "撤销时间", "撤销人", "撤销原因"])
    for row in db.list_movements(limit=100000):
        logs.append([
            row["id"], row["movement_type"], _safe_excel_text(row["sku"]),
            _safe_excel_text(row["description_snapshot"]), _safe_excel_text(row.get("specification_snapshot", "")),
            _safe_excel_text(row["location"]), row["quantity"], row["delta_qty"],
            row["balance_before"], row["balance_after"], row["occurred_at"],
            _safe_excel_text(row["operator"]), _safe_excel_text(row["note"]),
            "是" if str(row.get("reversed_at") or "").strip() else "否",
            _safe_excel_text(row.get("reversed_at", "")), _safe_excel_text(row.get("reversed_by", "")),
            _safe_excel_text(row.get("reversal_reason", "")),
        ])
    _format_sheet(logs)
    wb.save(path)


def _format_sheet(ws) -> None:
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="245B78")
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for column in ws.columns:
        values = [len(str(c.value or "")) for c in column[:300]]
        width = min(max(max(values, default=10) + 3, 12), 36)
        ws.column_dimensions[get_column_letter(column[0].column)].width = width
    quantity_headers = {"数量", "库存数量", "库存变化", "变化前库存", "变化后库存"}
    quantity_columns = [
        cell.column for cell in ws[1]
        if str(cell.value or "").strip() in quantity_headers
    ]
    for row in ws.iter_rows(min_row=2):
        for column_index in quantity_columns:
            row[column_index - 1].number_format = '#,##0.00;[Red]-#,##0.00'
    ws.row_dimensions[1].height = 24

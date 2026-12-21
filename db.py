"""SQLite data layer for the warehouse management system.

V3.1 keeps the V2.9 database compatible and adds specification/model fields.
"""
from __future__ import annotations

import sqlite3
import unicodedata
from pathlib import Path
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable


QUANTITY_CENT = Decimal("0.01")
ZERO_QUANTITY = Decimal("0.00")
QUANTITY_SCHEMA_VERSION = 2


def quantity_decimal(value: Any) -> Decimal:
    """Parse a quantity exactly to cents; reject values needing more than 2 decimals."""
    if isinstance(value, bool):
        raise ValueError("数量必须是数字。")
    try:
        raw = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError, AttributeError) as exc:
        raise ValueError("数量必须是数字。") from exc
    if not raw.is_finite():
        raise ValueError("数量必须为有限数值。")
    try:
        normalized = raw.quantize(QUANTITY_CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError("数量格式无效。") from exc
    if normalized != raw:
        raise ValueError("数量最多保留两位小数。")
    return normalized


def normalize_quantity(value: Any) -> float:
    """Return a validated quantity with a 0.01 precision."""
    return float(quantity_decimal(value))


def sum_quantities(values: Iterable[Any]) -> float:
    """Sum quantities exactly in Decimal and return a cent-precise float."""
    return float(sum((quantity_decimal(value) for value in values), ZERO_QUANTITY))


def _stored_quantity(value: Any) -> Decimal:
    """Convert an already stored SQLite numeric value to a cent-precise Decimal."""
    try:
        return Decimal(str(value)).quantize(QUANTITY_CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("数据库中的库存数量格式无效。") from exc


class _ClosingSQLiteConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS materials (
    sku TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    specification TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_balances (
    sku TEXT NOT NULL,
    location TEXT NOT NULL,
    quantity REAL NOT NULL DEFAULT 0 CHECK(quantity >= 0),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (sku, location),
    FOREIGN KEY (sku) REFERENCES materials(sku)
);
CREATE TABLE IF NOT EXISTS movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sku TEXT NOT NULL,
    description_snapshot TEXT NOT NULL,
    specification_snapshot TEXT NOT NULL DEFAULT '',
    movement_type TEXT NOT NULL,
    quantity REAL NOT NULL CHECK(quantity >= 0),
    delta_qty REAL NOT NULL,
    balance_before REAL NOT NULL,
    balance_after REAL NOT NULL,
    location TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    operator TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (sku) REFERENCES materials(sku)
);
CREATE INDEX IF NOT EXISTS idx_movements_sku_time ON movements(sku, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_movements_time ON movements(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_balances_location ON stock_balances(location);
"""


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def normalize_sku(value: Any) -> str:
    """Normalize QR/manual SKU text without changing ordinary ASCII SKU values.

    Some iOS/browser decoders can include Unicode format marks (for example a
    zero-width no-break space) or full-width characters. These are invisible in
    the scan result but prevent an exact SQLite primary-key match.
    """
    text = unicodedata.normalize("NFKC", str(value or ""))
    # Visually equivalent dot characters occasionally occur in copied QR data.
    text = text.translate(str.maketrans({"。": ".", "．": ".", "｡": "."}))
    text = "".join(
        ch for ch in text
        if unicodedata.category(ch) not in {"Cf", "Cc"} and not ch.isspace()
    )
    return text


def _find_material_row(conn: sqlite3.Connection, normalized_sku: str):
    """Find a material by exact, unique case-insensitive, or normalized legacy SKU."""
    row = conn.execute("SELECT * FROM materials WHERE sku=?", (normalized_sku,)).fetchone()
    if row:
        return row
    candidates = conn.execute(
        "SELECT * FROM materials WHERE sku = ? COLLATE NOCASE", (normalized_sku,)
    ).fetchall()
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        return None
    matches = [item for item in conn.execute("SELECT * FROM materials")
               if normalize_sku(item["sku"]).casefold() == normalized_sku.casefold()]
    return matches[0] if len(matches) == 1 else None


class WarehouseDB:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path).expanduser().resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15, factory=_ClosingSQLiteConnection)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    def initialize(self) -> None:
        """Create new schema and safely migrate databases created by V2.9/V3.0."""
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            material_columns = {row[1] for row in conn.execute("PRAGMA table_info(materials)")}
            if "specification" not in material_columns:
                conn.execute("ALTER TABLE materials ADD COLUMN specification TEXT NOT NULL DEFAULT ''")
            movement_columns = {row[1] for row in conn.execute("PRAGMA table_info(movements)")}
            if "specification_snapshot" not in movement_columns:
                conn.execute("ALTER TABLE movements ADD COLUMN specification_snapshot TEXT NOT NULL DEFAULT ''")

            # Normalize pre-existing stock and ledger quantities once, preserving
            # the database while migrating historical values to hundredths.
            schema_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if schema_version < QUANTITY_SCHEMA_VERSION:
                conn.execute(
                    "UPDATE stock_balances SET quantity=ROUND(quantity, 2) "
                    "WHERE quantity != ROUND(quantity, 2)"
                )
                conn.execute(
                    "UPDATE movements SET quantity=ROUND(quantity, 2), delta_qty=ROUND(delta_qty, 2), "
                    "balance_before=ROUND(balance_before, 2), balance_after=ROUND(balance_after, 2) "
                    "WHERE quantity != ROUND(quantity, 2) OR delta_qty != ROUND(delta_qty, 2) "
                    "OR balance_before != ROUND(balance_before, 2) "
                    "OR balance_after != ROUND(balance_after, 2)"
                )
                # A zero-balance row is not an active stock location. Keep the
                # location in the movement ledger, but remove the empty balance
                # row so old locations do not remain in inventory queries.
                conn.execute("DELETE FROM stock_balances WHERE quantity <= 0")
                conn.execute(f"PRAGMA user_version = {QUANTITY_SCHEMA_VERSION}")

            # Also repeat the zero-row cleanup at startup. This protects against
            # databases that were opened again by an older build after migration.
            conn.execute("DELETE FROM stock_balances WHERE quantity <= 0")

    def get_material(self, sku: str) -> dict[str, Any] | None:
        normalized = normalize_sku(sku)
        if not normalized:
            return None
        with self.connect() as conn:
            row = _find_material_row(conn, normalized)
            return dict(row) if row else None

    def save_material(self, sku: str, description: str, specification: str | None = None) -> None:
        sku = normalize_sku(sku)
        description = str(description or "").strip()
        specification = None if specification is None else str(specification).strip()
        if not sku or not description:
            raise ValueError("物料号和物料名称不能为空。")
        stamp = now_text()
        with self.connect() as conn:
            existing = _find_material_row(conn, sku)
            if existing:
                actual_sku = existing["sku"]
                spec_value = existing["specification"] if specification is None else specification
                conn.execute(
                    "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                    (description, spec_value, stamp, actual_sku),
                )
            else:
                conn.execute(
                    "INSERT INTO materials(sku, description, specification, created_at, updated_at) VALUES(?,?,?,?,?)",
                    (sku, description, specification or "", stamp, stamp),
                )

    def list_materials(self, keyword: str = "") -> list[dict[str, Any]]:
        kw = f"%{str(keyword or '').strip()}%"
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT sku, description, specification, created_at, updated_at FROM materials "
                "WHERE sku LIKE ? OR description LIKE ? OR specification LIKE ? ORDER BY sku",
                (kw, kw, kw),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_locations(self, sku: str | None = None, only_positive: bool = True) -> list[str]:
        sql = "SELECT DISTINCT location FROM stock_balances"
        args: list[Any] = []
        clauses = []
        if sku:
            material = self.get_material(sku)
            clauses.append("sku=?")
            args.append(material["sku"] if material else normalize_sku(sku))
        if only_positive:
            clauses.append("quantity > 0")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY location"
        with self.connect() as conn:
            return [r[0] for r in conn.execute(sql, args).fetchall()]

    def get_balance(self, sku: str, location: str) -> float:
        material = self.get_material(sku)
        actual_sku = material["sku"] if material else normalize_sku(sku)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT quantity FROM stock_balances WHERE sku=? AND location=?",
                (actual_sku, str(location).strip()),
            ).fetchone()
            return normalize_quantity(row[0]) if row else 0.0

    def record_movement(
        self,
        sku: str,
        movement_type: str,
        quantity: float,
        location: str,
        occurred_at: str,
        operator: str = "",
        note: str = "",
        description: str | None = None,
        specification: str | None = None,
    ) -> tuple[float, float]:
        """Record an IN/OUT movement using exact hundredth arithmetic."""
        sku, location = normalize_sku(sku), str(location or "").strip()
        description = str(description or "").strip()
        specification = str(specification or "").strip()
        qty = quantity_decimal(quantity)
        if movement_type not in ("入库", "出库"):
            raise ValueError("普通出入库类型无效。")
        if not sku or not location:
            raise ValueError("物料号和库位不能为空。")
        if qty <= ZERO_QUANTITY:
            raise ValueError("数量必须大于 0。")
        if not str(occurred_at or "").strip():
            raise ValueError("业务时间不能为空。")
        stamp = now_text()
        with self.connect() as conn:
            material = _find_material_row(conn, sku)
            if material is None:
                if movement_type == "出库":
                    raise ValueError(f"物料号 {sku} 不存在，请先建立物料档案。")
                if not description:
                    raise ValueError("新物料必须填写物料名称。")
                conn.execute(
                    "INSERT INTO materials(sku, description, specification, created_at, updated_at) VALUES(?,?,?,?,?)",
                    (sku, description, specification, stamp, stamp),
                )
                actual_sku, desc, spec = sku, description, specification
            else:
                actual_sku = material["sku"]
                desc = description or material["description"]
                spec = specification or material["specification"]
                if desc != material["description"] or spec != material["specification"]:
                    conn.execute(
                        "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                        (desc, spec, stamp, actual_sku),
                    )
            row = conn.execute(
                "SELECT quantity FROM stock_balances WHERE sku=? AND location=?",
                (actual_sku, location),
            ).fetchone()
            before_decimal = _stored_quantity(row[0]) if row else ZERO_QUANTITY
            delta_decimal = qty if movement_type == "入库" else -qty
            after_decimal = before_decimal + delta_decimal
            if after_decimal < ZERO_QUANTITY:
                raise ValueError(
                    f"库位 {location} 库存不足：当前 {format_quantity(before_decimal)}，本次出库 {format_quantity(qty)}。"
                )
            before, delta, after = float(before_decimal), float(delta_decimal), float(after_decimal)
            if after_decimal == ZERO_QUANTITY:
                conn.execute(
                    "DELETE FROM stock_balances WHERE sku=? AND location=?",
                    (actual_sku, location),
                )
            else:
                conn.execute(
                    "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(sku, location) DO UPDATE SET quantity=excluded.quantity, updated_at=excluded.updated_at",
                    (actual_sku, location, after, stamp),
                )
            conn.execute(
                "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (actual_sku, desc, spec, movement_type, float(qty), delta, before, after, location,
                 str(occurred_at).strip(), str(operator or "").strip(), str(note or "").strip(), stamp),
            )
            return before, after

    def adjust_material_location(
        self,
        sku: str,
        location: str,
        occurred_at: str,
        operator: str = "",
        note: str = "",
        description: str | None = None,
        specification: str | None = None,
    ) -> tuple[float, float]:
        """Move all current stock for one material to a single location."""
        sku = normalize_sku(sku)
        location = str(location or "").strip()
        description = str(description or "").strip()
        specification = None if specification is None else str(specification).strip()
        occurred_at = str(occurred_at or "").strip()
        if not sku or not location:
            raise ValueError("物料号和目标库位不能为空。")
        if not occurred_at:
            raise ValueError("业务时间不能为空。")
        stamp = now_text()
        with self.connect() as conn:
            material = _find_material_row(conn, sku)
            if material is None:
                raise ValueError("数量为 0 时只能调整已有物料的库位，请先正常入库建立物料档案。")
            actual_sku = material["sku"]
            desc = description or material["description"]
            spec = material["specification"] if specification is None else specification
            if desc != material["description"] or spec != material["specification"]:
                conn.execute(
                    "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                    (desc, spec, stamp, actual_sku),
                )
            balances = conn.execute(
                "SELECT location, quantity FROM stock_balances WHERE sku=? ORDER BY location",
                (actual_sku,),
            ).fetchall()
            quantities = [_stored_quantity(row["quantity"]) for row in balances]
            total_before_decimal = sum(quantities, ZERO_QUANTITY)
            destination_key = location.casefold()
            destination_index = next(
                (index for index, row in enumerate(balances)
                 if str(row["location"]).casefold() == destination_key),
                None,
            )
            destination_before_decimal = (
                quantities[destination_index] if destination_index is not None else ZERO_QUANTITY
            )
            moved_total_decimal = total_before_decimal - destination_before_decimal
            for row, old_quantity_decimal in zip(balances, quantities):
                old_location = str(row["location"])
                if old_location.casefold() == destination_key:
                    continue
                if old_quantity_decimal == ZERO_QUANTITY:
                    continue
                old_quantity = float(old_quantity_decimal)
                conn.execute(
                    "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                    "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (actual_sku, desc, spec, "库位调整", abs(old_quantity), -old_quantity,
                     old_quantity, 0.0, old_location, occurred_at, str(operator or "").strip(),
                     f"手机端库位调整；原库位库存转移至 {location}。{str(note or '').strip()}".strip(), stamp),
                )
            total_before = float(total_before_decimal)
            destination_before = float(destination_before_decimal)
            moved_total = float(moved_total_decimal)
            conn.execute("DELETE FROM stock_balances WHERE sku=?", (actual_sku,))
            if total_before_decimal > ZERO_QUANTITY:
                conn.execute(
                    "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                    (actual_sku, location, total_before, stamp),
                )
            conn.execute(
                "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (actual_sku, desc, spec, "库位调整", abs(moved_total), moved_total,
                 destination_before, total_before, location, occurred_at, str(operator or "").strip(),
                 f"手机端库位调整；物料当前库位设为 {location}，库存总量保持不变。{str(note or '').strip()}".strip(), stamp),
            )
            return total_before, total_before

    def set_snapshot_balance(
        self, sku: str, description: str, location: str, target_quantity: float,
        operator: str = "Excel导入", note: str = "Excel 库存快照导入",
        specification: str | None = None,
    ) -> tuple[float, float]:
        item = (sku, description, location, target_quantity) if specification is None else (sku, description, specification, location, target_quantity)
        results = self.set_snapshot_balances([item], operator=operator, note=note)
        return results[0]

    def set_snapshot_balances(
        self, items: Iterable[tuple],
        operator: str = "Excel导入", note: str = "Excel 库存快照导入"
    ) -> list[tuple[float, float]]:
        """Apply an authoritative location snapshot for every SKU in ``items``.

        For each SKU represented in the import, the imported location list is
        authoritative: existing balance rows at locations omitted from the file
        are adjusted to zero in the movement ledger and removed from the current
        balance table. Locations explicitly present with quantity 0 are retained
        as the material's current location. Other SKUs not present in the file are
        not modified.

        Accept both legacy 4-tuples (sku, name, location, qty) and new 5-tuples
        (sku, name, specification, location, qty).
        """
        stamp = now_text()
        parsed: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        groups: dict[str, list[dict[str, Any]]] = {}

        # Validate and normalize the whole workbook before writing anything.
        for item in items:
            if len(item) == 4:
                sku, description, location, target_quantity = item
                specification = ""
                specification_provided = False
            elif len(item) == 5:
                sku, description, specification, location, target_quantity = item
                specification_provided = True
            else:
                raise ValueError("库存导入数据格式错误。")

            sku = normalize_sku(sku)
            description = str(description or "").strip()
            specification = str(specification or "").strip()
            location = str(location or "").strip()
            try:
                target_quantity = quantity_decimal(target_quantity)
            except ValueError as exc:
                raise ValueError(f"库存快照数量格式错误：{exc}") from exc
            if not sku or not description or not location:
                raise ValueError("导入数据的物料号、物料名称、库位不能为空。")
            if target_quantity < ZERO_QUANTITY:
                raise ValueError("库存快照数量必须为非负数。")

            # SKU matching is case-insensitive when a unique existing material
            # exists, so use the same key for grouping imported location rows.
            group_key = sku.casefold()
            duplicate_key = (group_key, location.casefold())
            if duplicate_key in seen:
                raise ValueError(f"同一物料号+库位在导入文件中重复：{sku} / {location}")
            seen.add(duplicate_key)
            record = {
                "group_key": group_key,
                "sku": sku,
                "description": description,
                "specification": specification,
                "specification_provided": specification_provided,
                "location": location,
                "target_quantity": float(target_quantity),
            }
            parsed.append(record)
            groups.setdefault(group_key, []).append(record)

        results_by_key: dict[tuple[str, str], tuple[float, float]] = {}
        with self.connect() as conn:
            for group_key, records in groups.items():
                first = records[0]
                row = _find_material_row(conn, first["sku"])
                if row:
                    actual_sku = row["sku"]
                    if any(r["specification_provided"] for r in records):
                        # Prefer the last explicit specification in the file.
                        spec_record = next(r for r in reversed(records) if r["specification_provided"])
                        specification = spec_record["specification"]
                        conn.execute(
                            "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                            (first["description"], specification, stamp, actual_sku),
                        )
                    else:
                        specification = row["specification"]
                        conn.execute(
                            "UPDATE materials SET description=?, updated_at=? WHERE sku=?",
                            (first["description"], stamp, actual_sku),
                        )
                else:
                    actual_sku = first["sku"]
                    specification = first["specification"] if first["specification_provided"] else ""
                    conn.execute(
                        "INSERT INTO materials(sku, description, specification, created_at, updated_at) VALUES(?,?,?,?,?)",
                        (actual_sku, first["description"], specification, stamp, stamp),
                    )

                description = first["description"]
                incoming_locations = {r["location"] for r in records}
                existing_balances = conn.execute(
                    "SELECT location, quantity FROM stock_balances WHERE sku=?",
                    (actual_sku,),
                ).fetchall()

                # A newly imported location replaces old location metadata for
                # this SKU. Retain historical movements, but clear omitted
                # current balance rows (including positive stock, with an audit log).
                for old in existing_balances:
                    old_location = old["location"]
                    if old_location in incoming_locations:
                        continue
                    before_decimal = _stored_quantity(old["quantity"])
                    before = float(before_decimal)
                    if before_decimal != ZERO_QUANTITY:
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, description, specification, "导入调整", abs(before), -before,
                             before, 0.0, old_location, stamp, operator,
                             f"{note}；库位已按本次导入清除", stamp),
                        )
                    conn.execute(
                        "DELETE FROM stock_balances WHERE sku=? AND location=?",
                        (actual_sku, old_location),
                    )

                for record in records:
                    location = record["location"]
                    after_decimal = _stored_quantity(record["target_quantity"])
                    balance_row = conn.execute(
                        "SELECT quantity FROM stock_balances WHERE sku=? AND location=?",
                        (actual_sku, location),
                    ).fetchone()
                    before_decimal = _stored_quantity(balance_row[0]) if balance_row else ZERO_QUANTITY
                    after = float(after_decimal)
                    before = float(before_decimal)
                    delta = float(after_decimal - before_decimal)
                    if after_decimal > ZERO_QUANTITY:
                        conn.execute(
                            "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?) "
                            "ON CONFLICT(sku, location) DO UPDATE SET quantity=excluded.quantity, updated_at=excluded.updated_at",
                            (actual_sku, location, after, stamp),
                        )
                    else:
                        conn.execute(
                            "DELETE FROM stock_balances WHERE sku=? AND location=?",
                            (actual_sku, location),
                        )
                    if delta != 0.0:
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, description, specification, "导入调整", abs(delta), delta, before, after,
                             location, stamp, operator, note, stamp),
                        )
                    if after_decimal == ZERO_QUANTITY:
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, description, specification, "库位调整", 0.0, 0.0, 0.0, 0.0,
                             location, stamp, operator, f"{note}；无库存，仅记录当前推荐库位", stamp),
                        )
                    results_by_key[(group_key, location)] = (before, after)

        return [results_by_key[(r["group_key"], r["location"])] for r in parsed]

    def import_stock_additions(
        self, items: Iterable[tuple],
        operator: str = "Excel导入", note: str = "Excel 导入（数量累加，库位按最新值更新）"
    ) -> list[tuple[float, float]]:
        """Import additive quantities while replacing the current location list.

        Each imported quantity is an increment, not a target balance. A zero
        quantity therefore leaves stock unchanged. For each SKU in the workbook,
        the listed locations become its latest/current location list. Existing
        balances at locations omitted from that list are transferred (not written
        off) to the first listed location for that SKU. Balances at locations
        that remain listed are preserved. Other SKUs are untouched.

        Accept both legacy 4-tuples (sku, name, location, qty) and new 5-tuples
        (sku, name, specification, location, qty).
        """
        stamp = now_text()
        parsed: list[dict[str, Any]] = []
        seen: set[tuple[str, str]] = set()
        groups: dict[str, list[dict[str, Any]]] = {}

        # Validate the entire workbook before opening the write transaction.
        for item in items:
            if len(item) == 4:
                sku, description, location, add_quantity = item
                specification = ""
                specification_provided = False
            elif len(item) == 5:
                sku, description, specification, location, add_quantity = item
                specification_provided = True
            else:
                raise ValueError("库存导入数据格式错误。")

            sku = normalize_sku(sku)
            description = str(description or "").strip()
            specification = str(specification or "").strip()
            location = str(location or "").strip()
            try:
                add_quantity = quantity_decimal(add_quantity)
            except ValueError as exc:
                raise ValueError(f"导入数量格式错误：{exc}") from exc
            if not sku or not description or not location:
                raise ValueError("导入数据的物料号、物料名称、库位不能为空。")
            if add_quantity < ZERO_QUANTITY:
                raise ValueError("导入数量必须为非负数。")

            group_key = sku.casefold()
            duplicate_key = (group_key, location.casefold())
            if duplicate_key in seen:
                raise ValueError(f"同一物料号+库位在导入文件中重复：{sku} / {location}")
            seen.add(duplicate_key)
            record = {
                "group_key": group_key,
                "sku": sku,
                "description": description,
                "specification": specification,
                "specification_provided": specification_provided,
                "location": location,
                "location_key": location.casefold(),
                "add_quantity": float(add_quantity),
            }
            parsed.append(record)
            groups.setdefault(group_key, []).append(record)

        if not parsed:
            raise ValueError("没有可导入的数据行。")

        results_by_key: dict[tuple[str, str], tuple[float, float]] = {}
        with self.connect() as conn:
            for group_key, records in groups.items():
                first = records[0]
                row = _find_material_row(conn, first["sku"])
                if row:
                    actual_sku = row["sku"]
                    if any(r["specification_provided"] for r in records):
                        spec_record = next(r for r in reversed(records) if r["specification_provided"])
                        specification = spec_record["specification"]
                        conn.execute(
                            "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                            (first["description"], specification, stamp, actual_sku),
                        )
                    else:
                        specification = row["specification"]
                        conn.execute(
                            "UPDATE materials SET description=?, updated_at=? WHERE sku=?",
                            (first["description"], stamp, actual_sku),
                        )
                else:
                    actual_sku = first["sku"]
                    specification = first["specification"] if first["specification_provided"] else ""
                    conn.execute(
                        "INSERT INTO materials(sku, description, specification, created_at, updated_at) VALUES(?,?,?,?,?)",
                        (actual_sku, first["description"], specification, stamp, stamp),
                    )

                description = first["description"]
                target_by_key = {r["location_key"]: r for r in records}
                existing = conn.execute(
                    "SELECT location, quantity FROM stock_balances WHERE sku=? ORDER BY location",
                    (actual_sku,),
                ).fetchall()

                # Preserve balances for locations that remain in the new list.
                # A case-only rename updates the displayed/current location name.
                retained_keys: set[str] = set()
                obsolete: list[tuple[str, Decimal]] = []
                for old in existing:
                    old_location = old["location"]
                    old_key = old_location.casefold()
                    target = target_by_key.get(old_key)
                    old_qty = _stored_quantity(old["quantity"])
                    if old_qty == ZERO_QUANTITY:
                        # Empty rows are stale metadata, never active stock locations.
                        conn.execute(
                            "DELETE FROM stock_balances WHERE sku=? AND location=?",
                            (actual_sku, old_location),
                        )
                        continue
                    if target is None:
                        obsolete.append((old_location, old_qty))
                    else:
                        retained_keys.add(old_key)
                        new_location = target["location"]
                        if new_location != old_location:
                            conn.execute(
                                "UPDATE stock_balances SET location=?, updated_at=? WHERE sku=? AND location=?",
                                (new_location, stamp, actual_sku, old_location),
                            )

                # Omitted old locations are a location move, not a stock issue.
                # Move their combined on-hand balance to the first incoming row.
                moved_total_decimal = sum((qty for _, qty in obsolete), ZERO_QUANTITY)
                moved_total = float(moved_total_decimal)
                receiving_location = records[0]["location"]
                for old_location, old_qty in obsolete:
                    conn.execute(
                        "DELETE FROM stock_balances WHERE sku=? AND location=?",
                        (actual_sku, old_location),
                    )
                    if old_qty != ZERO_QUANTITY:
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, description, specification, "库位调整", float(abs(old_qty)), float(-old_qty),
                             float(old_qty), 0.0, old_location, stamp, operator,
                             f"{note}；原库位库存转移至 {receiving_location}", stamp),
                        )

                if moved_total > 1e-9:
                    dest_row = conn.execute(
                        "SELECT quantity FROM stock_balances WHERE sku=? AND location=?",
                        (actual_sku, receiving_location),
                    ).fetchone()
                    before_move_decimal = _stored_quantity(dest_row[0]) if dest_row else ZERO_QUANTITY
                    after_move_decimal = before_move_decimal + moved_total_decimal
                    before_move = float(before_move_decimal)
                    after_move = float(after_move_decimal)
                    conn.execute(
                        "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?) "
                        "ON CONFLICT(sku, location) DO UPDATE SET quantity=excluded.quantity, updated_at=excluded.updated_at",
                        (actual_sku, receiving_location, after_move, stamp),
                    )
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (actual_sku, description, specification, "库位调整", moved_total, moved_total,
                         before_move, after_move, receiving_location, stamp, operator,
                         f"{note}；接收原库位转入库存", stamp),
                    )

                # Imported quantity is additive. A zero quantity only updates the
                # location/material metadata and never resets current stock.
                for record in records:
                    location = record["location"]
                    balance_row = conn.execute(
                        "SELECT quantity FROM stock_balances WHERE sku=? AND location=?",
                        (actual_sku, location),
                    ).fetchone()
                    before_decimal = _stored_quantity(balance_row[0]) if balance_row else ZERO_QUANTITY
                    delta_decimal = quantity_decimal(record["add_quantity"])
                    after_decimal = before_decimal + delta_decimal
                    before = float(before_decimal)
                    delta = float(delta_decimal)
                    after = float(after_decimal)
                    if after_decimal > ZERO_QUANTITY:
                        conn.execute(
                            "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?) "
                            "ON CONFLICT(sku, location) DO UPDATE SET quantity=excluded.quantity, updated_at=excluded.updated_at",
                            (actual_sku, location, after, stamp),
                        )
                    else:
                        conn.execute(
                            "DELETE FROM stock_balances WHERE sku=? AND location=?",
                            (actual_sku, location),
                        )
                    if delta > 0.0:
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, description, specification, "导入调整", delta, delta, before, after,
                             location, stamp, operator, note, stamp),
                        )
                    if after_decimal == ZERO_QUANTITY:
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, description, specification, "库位调整", 0.0, 0.0, 0.0, 0.0,
                             location, stamp, operator, f"{note}；无库存，仅记录当前推荐库位", stamp),
                        )
                    results_by_key[(group_key, record["location_key"])] = (before, after)

        return [results_by_key[(r["group_key"], r["location_key"])] for r in parsed]

    def list_inventory(self, keyword: str = "") -> list[dict[str, Any]]:
        kw = f"%{str(keyword or '').strip()}%"
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT b.sku, m.description, m.specification, b.location, b.quantity, b.updated_at "
                "FROM stock_balances b JOIN materials m ON m.sku=b.sku "
                "WHERE b.quantity > 0 AND (b.sku LIKE ? OR m.description LIKE ? OR m.specification LIKE ? OR b.location LIKE ?) "
                "ORDER BY b.sku, b.location",
                (kw, kw, kw, kw),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_movements(
        self, sku: str = "", movement_type: str = "全部",
        date_from: str = "", date_to: str = "", limit: int = 2000
    ) -> list[dict[str, Any]]:
        clauses = []
        args: list[Any] = []
        if str(sku or "").strip():
            term = f"%{str(sku).strip()}%"
            clauses.append("(v.sku LIKE ? OR v.description_snapshot LIKE ? OR v.specification_snapshot LIKE ?)")
            args.extend([term, term, term])
        if movement_type != "全部":
            clauses.append("v.movement_type=?")
            args.append(movement_type)
        if str(date_from or "").strip():
            clauses.append("substr(v.occurred_at,1,10)>=?")
            args.append(str(date_from).strip())
        if str(date_to or "").strip():
            clauses.append("substr(v.occurred_at,1,10)<=?")
            args.append(str(date_to).strip())
        sql = "SELECT v.* FROM movements v"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY v.occurred_at DESC, v.id DESC LIMIT ?"
        args.append(limit)
        with self.connect() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def dashboard_stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            material_count = conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0]
            total_qty = sum(
                (_stored_quantity(row[0]) for row in conn.execute("SELECT quantity FROM stock_balances")),
                ZERO_QUANTITY,
            )
            location_count = conn.execute(
                "SELECT COUNT(DISTINCT location) FROM stock_balances WHERE quantity > 0"
            ).fetchone()[0]
            movement_count = conn.execute("SELECT COUNT(*) FROM movements").fetchone()[0]
            recent = conn.execute("SELECT * FROM movements ORDER BY id DESC LIMIT 8").fetchall()
            return {
                "material_count": material_count,
                "total_qty": float(total_qty),
                "location_count": location_count,
                "movement_count": movement_count,
                "recent": [dict(r) for r in recent],
            }


def format_quantity(value: Any) -> str:
    """Format all quantities with exactly two decimal places."""
    try:
        amount = Decimal(str(value if value is not None else 0))
        if not amount.is_finite():
            amount = ZERO_QUANTITY
        amount = amount.quantize(QUANTITY_CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        amount = ZERO_QUANTITY
    return f"{amount:,.2f}"

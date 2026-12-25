"""SQLite data layer for the warehouse management system.

V3.1 keeps the V2.9 database compatible and adds specification/model fields.
"""
from __future__ import annotations

import sqlite3
import unicodedata
import uuid
from pathlib import Path
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Iterable


QUANTITY_CENT = Decimal("0.01")
ZERO_QUANTITY = Decimal("0.00")
QUANTITY_SCHEMA_VERSION = 2
STOCK_SCHEMA_VERSION = 3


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
    operation_id TEXT NOT NULL DEFAULT '',
    reversed_at TEXT NOT NULL DEFAULT '',
    reversed_by TEXT NOT NULL DEFAULT '',
    reversal_of_id INTEGER,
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
    if matches:
        # Legacy normalized SKU variants are consolidated during initialization.
        return max(matches, key=lambda item: (item["updated_at"], item["sku"]))
    return None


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
        """Create schema and migrate legacy data without discarding zero-stock locations."""
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            material_columns = {row[1] for row in conn.execute("PRAGMA table_info(materials)")}
            if "specification" not in material_columns:
                conn.execute("ALTER TABLE materials ADD COLUMN specification TEXT NOT NULL DEFAULT ''")
            movement_columns = {row[1] for row in conn.execute("PRAGMA table_info(movements)")}
            if "specification_snapshot" not in movement_columns:
                conn.execute("ALTER TABLE movements ADD COLUMN specification_snapshot TEXT NOT NULL DEFAULT ''")
            if "operation_id" not in movement_columns:
                conn.execute("ALTER TABLE movements ADD COLUMN operation_id TEXT NOT NULL DEFAULT ''")
            if "reversed_at" not in movement_columns:
                conn.execute("ALTER TABLE movements ADD COLUMN reversed_at TEXT NOT NULL DEFAULT ''")
            if "reversed_by" not in movement_columns:
                conn.execute("ALTER TABLE movements ADD COLUMN reversed_by TEXT NOT NULL DEFAULT ''")
            if "reversal_of_id" not in movement_columns:
                conn.execute("ALTER TABLE movements ADD COLUMN reversal_of_id INTEGER")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_movements_operation ON movements(operation_id)")
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_movements_reversal_of "
                "ON movements(reversal_of_id) WHERE reversal_of_id IS NOT NULL"
            )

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
                conn.execute(f"PRAGMA user_version = {QUANTITY_SCHEMA_VERSION}")

            self._migrate_single_location_model(conn)
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_stock_balances_one_location "
                "ON stock_balances(sku)"
            )
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_materials_sku_nocase "
                "ON materials(sku COLLATE NOCASE)"
            )
            conn.execute(f"PRAGMA user_version = {STOCK_SCHEMA_VERSION}")

    def _migrate_single_location_model(self, conn: sqlite3.Connection) -> None:
        """Merge legacy duplicate material/location rows and restore zero-stock location hints.

        The current balance table becomes one row per SKU. Its quantity may be
        zero; the row then records the last known/current location for the next
        inbound transaction. Historical movements are never deleted.
        """
        stamp = now_text()
        all_materials = [dict(row) for row in conn.execute("SELECT * FROM materials ORDER BY sku")]
        material_groups: dict[str, list[dict[str, Any]]] = {}
        for material in all_materials:
            key = normalize_sku(material["sku"]).casefold()
            if key:
                material_groups.setdefault(key, []).append(material)

        # Merge records whose SKU differs only by case or compatibility characters.
        for group in material_groups.values():
            if len(group) < 2:
                continue
            normalized_candidate = normalize_sku(group[0]["sku"])
            keeper = next(
                (row for row in group if row["sku"] == normalized_candidate),
                max(group, key=lambda row: (row["updated_at"], row["sku"])),
            )
            keep_sku = keeper["sku"]
            aliases = [row["sku"] for row in group]
            placeholders = ",".join("?" for _ in aliases)
            balances = [dict(row) for row in conn.execute(
                f"SELECT * FROM stock_balances WHERE sku IN ({placeholders})", aliases
            )]
            total = sum((_stored_quantity(row["quantity"]) for row in balances), ZERO_QUANTITY)
            latest_movement = conn.execute(
                f"SELECT location FROM movements WHERE sku IN ({placeholders}) ORDER BY id DESC LIMIT 1",
                aliases,
            ).fetchone()
            if latest_movement:
                current_location = str(latest_movement["location"])
            elif balances:
                current_location = str(max(balances, key=lambda row: row["updated_at"])["location"])
            else:
                current_location = ""

            newest = max(group, key=lambda row: (row["updated_at"], row["sku"]))
            specification = next(
                (row["specification"] for row in sorted(
                    group, key=lambda row: (row["updated_at"], row["sku"]), reverse=True
                ) if str(row.get("specification") or "").strip()),
                "",
            )
            conn.execute(
                "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                (newest["description"], specification, stamp, keep_sku),
            )
            for alias in aliases:
                if alias != keep_sku:
                    conn.execute("UPDATE movements SET sku=? WHERE sku=?", (keep_sku, alias))
            conn.execute(f"DELETE FROM stock_balances WHERE sku IN ({placeholders})", aliases)
            for alias in aliases:
                if alias != keep_sku:
                    conn.execute("DELETE FROM materials WHERE sku=?", (alias,))
            if current_location and (balances or latest_movement):
                conn.execute(
                    "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                    (keep_sku, current_location, float(total), stamp),
                )

        # Collapse multiple locations for each remaining material into one location.
        skus = [row[0] for row in conn.execute("SELECT sku FROM materials")]
        for sku in skus:
            rows = [dict(row) for row in conn.execute(
                "SELECT location, quantity, updated_at FROM stock_balances WHERE sku=? "
                "ORDER BY updated_at DESC, location", (sku,)
            )]
            if len(rows) > 1:
                latest = conn.execute(
                    "SELECT location FROM movements WHERE sku=? ORDER BY id DESC LIMIT 1", (sku,)
                ).fetchone()
                if latest:
                    destination = str(latest["location"])
                else:
                    positive = [row for row in rows if _stored_quantity(row["quantity"]) > ZERO_QUANTITY]
                    destination = str((positive or rows)[0]["location"])

                total = sum((_stored_quantity(row["quantity"]) for row in rows), ZERO_QUANTITY)
                destination_row = next(
                    (row for row in rows if str(row["location"]).casefold() == destination.casefold()),
                    None,
                )
                destination_before = (
                    _stored_quantity(destination_row["quantity"]) if destination_row else ZERO_QUANTITY
                )
                moved_total = total - destination_before
                for old in rows:
                    old_location = str(old["location"])
                    old_qty = _stored_quantity(old["quantity"])
                    if old_location.casefold() == destination.casefold() or old_qty == ZERO_QUANTITY:
                        continue
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (sku, "", "", "库位调整", float(old_qty), float(-old_qty),
                         float(old_qty), 0.0, old_location, stamp, "系统迁移",
                         f"数据库升级：当前库位统一迁移至 {destination}", stamp),
                    )
                if moved_total > ZERO_QUANTITY:
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (sku, "", "", "库位调整", float(moved_total), float(moved_total),
                         float(destination_before), float(total), destination, stamp, "系统迁移",
                         "数据库升级：合并重复库位余额", stamp),
                    )
                conn.execute("DELETE FROM stock_balances WHERE sku=?", (sku,))
                conn.execute(
                    "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                    (sku, destination, float(total), stamp),
                )
            elif len(rows) == 1:
                # A zero row is valid: it preserves the current/default location.
                continue
            else:
                # V3.2.1 deleted these rows; reconstruct the last known location
                # from the movement ledger for each material with history.
                latest = conn.execute(
                    "SELECT location FROM movements WHERE sku=? ORDER BY id DESC LIMIT 1", (sku,)
                ).fetchone()
                if latest and str(latest["location"] or "").strip():
                    conn.execute(
                        "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,0,?)",
                        (sku, str(latest["location"]), stamp),
                    )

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

    def get_preferred_location(self, sku: str) -> str:
        """Return the remembered current location, including when stock is zero."""
        material = self.get_material(sku)
        actual_sku = material["sku"] if material else normalize_sku(sku)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT location FROM stock_balances WHERE sku=?", (actual_sku,)
            ).fetchone()
            if row:
                return str(row["location"])
            history = conn.execute(
                "SELECT location FROM movements WHERE sku=? ORDER BY id DESC LIMIT 1",
                (actual_sku,),
            ).fetchone()
            return str(history["location"]) if history else ""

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
        """Record movement while maintaining exactly one current location per SKU."""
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
        operation_id = uuid.uuid4().hex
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

            balance_row = conn.execute(
                "SELECT location, quantity FROM stock_balances WHERE sku=?", (actual_sku,)
            ).fetchone()
            if balance_row:
                current_location = str(balance_row["location"])
                before_decimal = _stored_quantity(balance_row["quantity"])
                if current_location.casefold() != location.casefold():
                    if movement_type == "出库":
                        raise ValueError(
                            f"物料当前库位为 {current_location}，不能从 {location} 出库；请先调整库位或选择当前库位。"
                        )
                    if before_decimal > ZERO_QUANTITY:
                        old_qty = float(before_decimal)
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at, operation_id) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, desc, spec, "库位调整", old_qty, -old_qty, old_qty, 0.0,
                             current_location, str(occurred_at).strip(), str(operator or "").strip(),
                             f"入库库位变更；原库存转移至 {location}", stamp, operation_id),
                        )
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at, operation_id) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, desc, spec, "库位调整", old_qty, old_qty, 0.0, old_qty,
                             location, str(occurred_at).strip(), str(operator or "").strip(),
                             f"接收原库位 {current_location} 转入库存", stamp, operation_id),
                        )
                    if before_decimal == ZERO_QUANTITY:
                        # Preserve the previous empty location as part of this
                        # inbound transaction so a later reversal can restore it.
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at, operation_id) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, desc, spec, "库位调整", 0.0, 0.0, 0.0, 0.0,
                             current_location, str(occurred_at).strip(), str(operator or "").strip(),
                             f"入库库位变更；原库位无库存，撤销时恢复位置 {current_location}", stamp, operation_id),
                        )
                    conn.execute(
                        "UPDATE stock_balances SET location=?, updated_at=? WHERE sku=?",
                        (location, stamp, actual_sku),
                    )
                elif current_location != location:
                    conn.execute(
                        "UPDATE stock_balances SET location=?, updated_at=? WHERE sku=?",
                        (location, stamp, actual_sku),
                    )
            else:
                before_decimal = ZERO_QUANTITY
                if movement_type == "出库":
                    raise ValueError(
                        f"库位 {location} 库存不足：当前 {format_quantity(before_decimal)}，本次出库 {format_quantity(qty)}。"
                    )

            delta_decimal = qty if movement_type == "入库" else -qty
            after_decimal = before_decimal + delta_decimal
            if after_decimal < ZERO_QUANTITY:
                raise ValueError(
                    f"库位 {location} 库存不足：当前 {format_quantity(before_decimal)}，本次出库 {format_quantity(qty)}。"
                )

            before, delta, after = float(before_decimal), float(delta_decimal), float(after_decimal)
            conn.execute(
                "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(sku) DO UPDATE SET location=excluded.location, "
                "quantity=excluded.quantity, updated_at=excluded.updated_at",
                (actual_sku, location, after, stamp),
            )
            conn.execute(
                "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                "balance_before, balance_after, location, occurred_at, operator, note, created_at, operation_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (actual_sku, desc, spec, movement_type, float(qty), delta, before, after, location,
                 str(occurred_at).strip(), str(operator or "").strip(), str(note or "").strip(), stamp, operation_id),
            )
            return before, after


    def reverse_movements(
        self, movement_ids: Iterable[int], operator: str = "电脑端",
        reason: str = "误操作撤销",
    ) -> dict[str, Any]:
        """Reverse the latest selected inbound/outbound operations atomically.

        Original movement rows remain in the ledger and are marked as reversed.
        Compensating rows are appended, so history is auditable and repeated
        reversals are rejected. All later movements for each affected SKU must
        be included in the same request; this prevents editing history underneath
        subsequent warehouse activity.
        """
        ids: list[int] = []
        for value in movement_ids:
            try:
                movement_id = int(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("撤销记录编号无效。") from exc
            if movement_id <= 0:
                raise ValueError("撤销记录编号无效。")
            if movement_id not in ids:
                ids.append(movement_id)
        if not ids:
            raise ValueError("请先勾选需要撤销的出入库记录。")

        operator = str(operator or "电脑端").strip() or "电脑端"
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("请填写撤销原因，便于后续追溯。")

        stamp = now_text()
        batch_id = uuid.uuid4().hex
        placeholders = ",".join("?" for _ in ids)

        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            selected_rows = [
                dict(row) for row in conn.execute(
                    f"SELECT * FROM movements WHERE id IN ({placeholders}) ORDER BY id",
                    ids,
                ).fetchall()
            ]
            if len(selected_rows) != len(ids):
                found = {row["id"] for row in selected_rows}
                missing = sorted(set(ids) - found)
                raise ValueError(f"找不到出入库记录：{missing}")

            for row in selected_rows:
                if row["movement_type"] not in ("入库", "出库"):
                    raise ValueError(f"记录 #{row['id']} 不是普通入库/出库记录，不能直接撤销。")
                if str(row.get("reversed_at") or "").strip():
                    raise ValueError(f"记录 #{row['id']} 已经撤销，不能重复操作。")

            groups: dict[str, list[dict[str, Any]]] = {}
            selected_group_keys: set[str] = set()
            for row in selected_rows:
                operation_id = str(row.get("operation_id") or "").strip()
                group_key = f"operation:{operation_id}" if operation_id else f"legacy:{row['id']}"
                if group_key in selected_group_keys:
                    continue
                selected_group_keys.add(group_key)

                if operation_id:
                    members = [
                        dict(item) for item in conn.execute(
                            "SELECT * FROM movements WHERE operation_id=? ORDER BY id",
                            (operation_id,),
                        ).fetchall()
                    ]
                else:
                    members = [row]
                    # V3.2.2 rows predate operation_id. Infer an automatic
                    # transfer only when the paired notes and IDs are exact.
                    if row["movement_type"] == "入库" and row["id"] >= 3:
                        candidates = [
                            dict(item) for item in conn.execute(
                                "SELECT * FROM movements WHERE sku=? AND id BETWEEN ? AND ? "
                                "AND movement_type='库位调整' AND occurred_at=? AND created_at=? ORDER BY id",
                                (row["sku"], row["id"] - 2, row["id"] - 1,
                                 row["occurred_at"], row["created_at"]),
                            ).fetchall()
                        ]
                        if (
                            len(candidates) == 2
                            and candidates[0]["id"] == row["id"] - 2
                            and candidates[1]["id"] == row["id"] - 1
                            and str(candidates[0]["note"] or "").startswith("入库库位变更")
                            and str(candidates[1]["note"] or "").startswith("接收原库位")
                            and str(candidates[1]["location"]).casefold() == str(row["location"]).casefold()
                        ):
                            members = candidates + [row]

                if not members or not any(item["id"] == row["id"] for item in members):
                    raise ValueError(f"记录 #{row['id']} 的业务流水关联关系异常，已停止撤销。")
                for member in members:
                    if str(member.get("reversed_at") or "").strip():
                        raise ValueError(f"记录 #{member['id']} 所属业务已撤销，不能重复操作。")
                    if member.get("reversal_of_id") is not None:
                        raise ValueError(f"记录 #{member['id']} 是冲销流水，不能作为原始业务撤销。")
                groups[group_key] = members

            member_ids_by_sku: dict[str, set[int]] = {}
            min_id_by_sku: dict[str, int] = {}
            for members in groups.values():
                sku = members[0]["sku"]
                member_ids_by_sku.setdefault(sku, set()).update(item["id"] for item in members)
                candidate_min = min(item["id"] for item in members)
                min_id_by_sku[sku] = min(candidate_min, min_id_by_sku.get(sku, candidate_min))

            # Require the selected operations to cover every later ledger row
            # for each SKU. This is deliberately conservative and avoids
            # reversing an old event underneath newer inventory activity.
            for sku, member_ids in member_ids_by_sku.items():
                later_ids = {
                    row[0] for row in conn.execute(
                        "SELECT id FROM movements WHERE sku=? AND id>=?",
                        (sku, min_id_by_sku[sku]),
                    ).fetchall()
                }
                missing_ids = sorted(later_ids - member_ids)
                if missing_ids:
                    raise ValueError(
                        f"物料 {sku} 在所选记录之后还有未选中的业务流水（记录 ID："
                        f"{', '.join(str(value) for value in missing_ids[:8])}）。"
                        "请先处理该物料更晚的记录，或将连续的后续出入库记录一并勾选。"
                    )

            reversed_ids: list[int] = []
            ordered_groups = sorted(
                groups.values(),
                key=lambda members: max(item["id"] for item in members),
                reverse=True,
            )
            for members in ordered_groups:
                for source in sorted(members, key=lambda item: item["id"], reverse=True):
                    balance_row = conn.execute(
                        "SELECT location, quantity FROM stock_balances WHERE sku=?",
                        (source["sku"],),
                    ).fetchone()
                    current_qty = _stored_quantity(balance_row["quantity"]) if balance_row else ZERO_QUANTITY
                    expected_after = _stored_quantity(source["balance_after"])
                    if current_qty != expected_after:
                        raise ValueError(
                            f"物料 {source['sku']} 的当前库存与记录 #{source['id']} 不匹配，"
                            "为避免库存错账，本次撤销已取消。"
                        )
                    current_location = str(balance_row["location"]) if balance_row else ""
                    source_location = str(source["location"])
                    if (
                        current_location
                        and current_location.casefold() != source_location.casefold()
                        and current_qty != ZERO_QUANTITY
                    ):
                        raise ValueError(
                            f"物料 {source['sku']} 当前库位为 {current_location}，与记录 "
                            f"#{source['id']} 的库位 {source_location} 不一致，无法安全撤销。"
                        )

                    source_delta = _stored_quantity(source["delta_qty"])
                    reverse_delta = -source_delta
                    after_qty = current_qty + reverse_delta
                    if after_qty < ZERO_QUANTITY:
                        raise ValueError(
                            f"撤销记录 #{source['id']} 会造成物料 {source['sku']} 库存为负数，"
                            "本次撤销已取消。"
                        )

                    conn.execute(
                        "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?) "
                        "ON CONFLICT(sku) DO UPDATE SET location=excluded.location, "
                        "quantity=excluded.quantity, updated_at=excluded.updated_at",
                        (source["sku"], source_location, float(after_qty), stamp),
                    )
                    conn.execute(
                        "INSERT INTO movements("
                        "sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at, "
                        "operation_id, reversal_of_id"
                        ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            source["sku"], source["description_snapshot"], source["specification_snapshot"],
                            "撤销", float(abs(reverse_delta)), float(reverse_delta), float(current_qty),
                            float(after_qty), source_location, stamp, operator,
                            f"冲销原记录 #{source['id']}（{source['movement_type']}）；原因：{reason}",
                            stamp, batch_id, source["id"],
                        ),
                    )
                    conn.execute(
                        "UPDATE movements SET reversed_at=?, reversed_by=? WHERE id=?",
                        (stamp, operator, source["id"]),
                    )
                    reversed_ids.append(source["id"])

            return {
                "selected_count": len(selected_rows),
                "reversed_count": len(reversed_ids),
                "sku_count": len(member_ids_by_sku),
                "reversed_ids": reversed_ids,
                "batch_id": batch_id,
            }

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
        """Move all stock to one location and retain that location even at zero."""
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
            total_decimal = sum(quantities, ZERO_QUANTITY)
            destination_before_decimal = sum(
                (qty for row, qty in zip(balances, quantities)
                 if str(row["location"]).casefold() == location.casefold()),
                ZERO_QUANTITY,
            )
            moved_decimal = total_decimal - destination_before_decimal

            for row, old_qty in zip(balances, quantities):
                old_location = str(row["location"])
                if old_location.casefold() == location.casefold() or old_qty == ZERO_QUANTITY:
                    continue
                conn.execute(
                    "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                    "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (actual_sku, desc, spec, "库位调整", float(old_qty), float(-old_qty),
                     float(old_qty), 0.0, old_location, occurred_at, str(operator or "").strip(),
                     f"库位调整；原库位库存转移至 {location}。{str(note or '').strip()}".strip(), stamp),
                )

            total = float(total_decimal)
            destination_before = float(destination_before_decimal)
            moved = float(moved_decimal)
            conn.execute("DELETE FROM stock_balances WHERE sku=?", (actual_sku,))
            # Zero is valid: this row preserves the current/default location.
            conn.execute(
                "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                (actual_sku, location, total, stamp),
            )
            conn.execute(
                "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (actual_sku, desc, spec, "库位调整", abs(moved), moved,
                 destination_before, total, location, occurred_at, str(operator or "").strip(),
                 f"库位调整；当前库位设为 {location}，库存总量保持不变。{str(note or '').strip()}".strip(), stamp),
            )
            return total, total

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
        """Set absolute balances while enforcing one current location per SKU.

        Accept legacy 4-tuples (sku, name, location, qty) and 5-tuples
        (sku, name, specification, location, qty). Zero quantities are retained.
        """
        stamp = now_text()
        parsed: list[dict[str, Any]] = []
        seen_skus: set[str] = set()
        locations_by_sku: dict[str, str] = {}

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
            target = quantity_decimal(target_quantity)
            if not sku or not description or not location:
                raise ValueError("导入数据的物料号、物料名称、库位不能为空。")
            if target < ZERO_QUANTITY:
                raise ValueError("库存快照数量必须为非负数。")
            group_key = sku.casefold()
            previous_location = locations_by_sku.setdefault(group_key, location)
            if previous_location.casefold() != location.casefold():
                raise ValueError(f"同一物料只能设置一个当前库位：{sku}（{previous_location} / {location}）")
            if group_key in seen_skus:
                raise ValueError(f"同一物料号在库存快照中只能出现一次：{sku}")
            seen_skus.add(group_key)
            parsed.append({
                "group_key": group_key, "sku": sku, "description": description,
                "specification": specification, "specification_provided": specification_provided,
                "location": location, "target": target,
            })

        if not parsed:
            raise ValueError("没有可导入的数据行。")

        results: dict[str, tuple[float, float]] = {}
        with self.connect() as conn:
            for record in parsed:
                row = _find_material_row(conn, record["sku"])
                if row:
                    actual_sku = row["sku"]
                    spec = record["specification"] if record["specification_provided"] else row["specification"]
                    conn.execute(
                        "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                        (record["description"], spec, stamp, actual_sku),
                    )
                else:
                    actual_sku = record["sku"]
                    spec = record["specification"] if record["specification_provided"] else ""
                    conn.execute(
                        "INSERT INTO materials(sku, description, specification, created_at, updated_at) VALUES(?,?,?,?,?)",
                        (actual_sku, record["description"], spec, stamp, stamp),
                    )

                old = conn.execute(
                    "SELECT location, quantity FROM stock_balances WHERE sku=?", (actual_sku,)
                ).fetchone()
                old_total = _stored_quantity(old["quantity"]) if old else ZERO_QUANTITY
                old_location = str(old["location"]) if old else ""
                target_location = record["location"]

                if old and old_location.casefold() != target_location.casefold() and old_total > ZERO_QUANTITY:
                    old_qty = float(old_total)
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (actual_sku, record["description"], spec, "库位调整", old_qty, -old_qty,
                         old_qty, 0.0, old_location, stamp, operator,
                         f"{note}；当前库位转移至 {target_location}", stamp),
                    )
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (actual_sku, record["description"], spec, "库位调整", old_qty, old_qty,
                         0.0, old_qty, target_location, stamp, operator,
                         f"{note}；接收原库位转入库存", stamp),
                    )

                target_after = record["target"]
                delta = target_after - old_total
                conn.execute("DELETE FROM stock_balances WHERE sku=?", (actual_sku,))
                conn.execute(
                    "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?)",
                    (actual_sku, target_location, float(target_after), stamp),
                )
                if delta != ZERO_QUANTITY:
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (actual_sku, record["description"], spec, "导入调整", float(abs(delta)), float(delta),
                         float(old_total), float(target_after), target_location, stamp, operator, note, stamp),
                    )
                elif target_after == ZERO_QUANTITY and (not old or old_location.casefold() != target_location.casefold()):
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (actual_sku, record["description"], spec, "库位调整", 0.0, 0.0, 0.0, 0.0,
                         target_location, stamp, operator, f"{note}；无库存，保留当前推荐库位", stamp),
                    )
                results[record["group_key"]] = (float(old_total), float(target_after))

        return [results[record["group_key"]] for record in parsed]

    def import_stock_additions(
        self, items: Iterable[tuple],
        operator: str = "Excel导入", note: str = "Excel 导入（数量累加，库位按最新值更新）"
    ) -> list[tuple[float, float]]:
        """Add imported quantities and replace each material's single current location.

        One material may appear only once in the workbook. Existing stock is
        transferred, never written off. A zero increment still retains location.
        """
        stamp = now_text()
        parsed: list[dict[str, Any]] = []
        seen_skus: set[str] = set()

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
            add_qty = quantity_decimal(add_quantity)
            if not sku or not description or not location:
                raise ValueError("导入数据的物料号、物料名称、库位不能为空。")
            if add_qty < ZERO_QUANTITY:
                raise ValueError("导入数量必须为非负数。")
            key = sku.casefold()
            if key in seen_skus:
                raise ValueError(f"同一物料在导入文件中只能出现一次：{sku}")
            seen_skus.add(key)
            parsed.append({
                "sku": sku, "key": key, "description": description,
                "specification": specification, "specification_provided": specification_provided,
                "location": location, "add_qty": add_qty,
            })

        if not parsed:
            raise ValueError("没有可导入的数据行。")

        results: dict[str, tuple[float, float]] = {}
        with self.connect() as conn:
            for record in parsed:
                material = _find_material_row(conn, record["sku"])
                if material:
                    actual_sku = material["sku"]
                    spec = (
                        record["specification"] if record["specification_provided"]
                        else material["specification"]
                    )
                    conn.execute(
                        "UPDATE materials SET description=?, specification=?, updated_at=? WHERE sku=?",
                        (record["description"], spec, stamp, actual_sku),
                    )
                else:
                    actual_sku = record["sku"]
                    spec = record["specification"] if record["specification_provided"] else ""
                    conn.execute(
                        "INSERT INTO materials(sku, description, specification, created_at, updated_at) VALUES(?,?,?,?,?)",
                        (actual_sku, record["description"], spec, stamp, stamp),
                    )

                old = conn.execute(
                    "SELECT location, quantity FROM stock_balances WHERE sku=?", (actual_sku,)
                ).fetchone()
                before = _stored_quantity(old["quantity"]) if old else ZERO_QUANTITY
                old_location = str(old["location"]) if old else ""
                destination = record["location"]

                if old and old_location.casefold() != destination.casefold():
                    if before > ZERO_QUANTITY:
                        old_qty = float(before)
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, record["description"], spec, "库位调整", old_qty, -old_qty,
                             old_qty, 0.0, old_location, stamp, operator,
                             f"{note}；库存从 {old_location} 转移至 {destination}", stamp),
                        )
                        conn.execute(
                            "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                            "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (actual_sku, record["description"], spec, "库位调整", old_qty, old_qty,
                             0.0, old_qty, destination, stamp, operator,
                             f"{note}；接收原库位转入库存", stamp),
                        )
                    conn.execute(
                        "UPDATE stock_balances SET location=?, updated_at=? WHERE sku=?",
                        (destination, stamp, actual_sku),
                    )
                elif old and old_location != destination:
                    conn.execute(
                        "UPDATE stock_balances SET location=?, updated_at=? WHERE sku=?",
                        (destination, stamp, actual_sku),
                    )

                after = before + record["add_qty"]
                conn.execute(
                    "INSERT INTO stock_balances(sku, location, quantity, updated_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(sku) DO UPDATE SET location=excluded.location, "
                    "quantity=excluded.quantity, updated_at=excluded.updated_at",
                    (actual_sku, destination, float(after), stamp),
                )
                if record["add_qty"] > ZERO_QUANTITY:
                    delta = record["add_qty"]
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (actual_sku, record["description"], spec, "导入调整", float(delta), float(delta),
                         float(before), float(after), destination, stamp, operator, note, stamp),
                    )
                elif after == ZERO_QUANTITY:
                    conn.execute(
                        "INSERT INTO movements(sku, description_snapshot, specification_snapshot, movement_type, quantity, delta_qty, "
                        "balance_before, balance_after, location, occurred_at, operator, note, created_at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (actual_sku, record["description"], spec, "库位调整", 0.0, 0.0, 0.0, 0.0,
                         destination, stamp, operator, f"{note}；无库存，保留当前推荐库位", stamp),
                    )
                results[record["key"]] = (float(before), float(after))

        return [results[record["key"]] for record in parsed]

    def list_inventory(self, keyword: str = "") -> list[dict[str, Any]]:
        """Return one row per material, including zero-stock materials."""
        kw = f"%{str(keyword or '').strip()}%"
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT m.sku, m.description, m.specification, "
                "COALESCE(b.location, '') AS location, COALESCE(b.quantity, 0) AS quantity, "
                "COALESCE(b.updated_at, m.updated_at) AS updated_at "
                "FROM materials m LEFT JOIN stock_balances b ON b.sku=m.sku "
                "WHERE m.sku LIKE ? OR m.description LIKE ? OR m.specification LIKE ? "
                "OR COALESCE(b.location, '') LIKE ? ORDER BY m.sku",
                (kw, kw, kw, kw),
            ).fetchall()
            return [dict(row) for row in rows]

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

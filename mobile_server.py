"""LAN mobile web interface for warehouse scanning and stock movements."""
from pathlib import Path
from io import BytesIO
from time import perf_counter
from urllib.parse import urlparse
import sys
import logging
from math import isfinite
from flask import Flask, jsonify, request, render_template
from db import WarehouseDB, now_text, normalize_sku
from mobile_lookup import lookup_material_payload
from app_paths import APP_HOME, DB_PATH, ensure_data_dirs


# Writable data locations are shared with the desktop manager via app_paths.py.
# PyInstaller read-only HTML/JS resources remain under sys._MEIPASS.
RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", APP_HOME)) if getattr(sys, "frozen", False) else APP_HOME
ensure_data_dirs()
LOGGER = logging.getLogger("keneng.mobile")
db = WarehouseDB(DB_PATH)
app = Flask(
    __name__,
    template_folder=str(RESOURCE_DIR / "templates"),
    static_folder=str(RESOURCE_DIR / "static"),
)

@app.get("/")
def mobile_home():
    # Avoid stale scanner JavaScript after deploying a new mobile page version.
    response = app.make_response(render_template("mobile.html"))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    return response



def _get_local_qr_engine():
    """Load the bundled-machine local ZXing-C++ engine; never contacts a remote service."""
    try:
        import zxingcpp  # type: ignore
        from PIL import Image, ImageEnhance, ImageOps  # type: ignore
        return zxingcpp, Image, ImageEnhance, ImageOps
    except Exception:
        return None


@app.get("/api/scan-engine")
def scan_engine_status():
    engine = _get_local_qr_engine()
    if engine is None:
        return jsonify({"available": False, "engine": "unavailable",
                        "message": "Missing local dependencies. Run install_mobile_dependencies.bat once."})
    zxingcpp = engine[0]
    version = getattr(zxingcpp, "__version__", "3.x")
    return jsonify({"available": True, "engine": "ZXing-C++", "version": version,
                    "message": "Local CPU decoder ready; no external QR service is used."})


@app.post("/api/scan-qr")
def scan_qr_snapshot():
    """Decode one JPEG snapshot on this warehouse PC; no camera stream is uploaded."""
    # Same-origin guard: keep this endpoint limited to requests from this LAN app.
    origin = request.headers.get("Origin")
    if origin:
        try:
            if urlparse(origin).netloc.lower() != request.host.lower():
                return jsonify({"ok": False, "error_code": "origin_rejected"}), 403
        except Exception:
            return jsonify({"ok": False, "error_code": "origin_rejected"}), 403

    if not request.mimetype or request.mimetype.lower() not in ("image/jpeg", "image/jpg"):
        return jsonify({"ok": False, "error_code": "invalid_image", "message": "JPEG snapshot required."}), 400
    max_payload_bytes = 2 * 1024 * 1024
    if request.content_length is not None and request.content_length > max_payload_bytes:
        return jsonify({"ok": False, "error_code": "image_too_large"}), 413
    # Read at most one byte over the limit even when Content-Length is absent.
    payload = request.stream.read(max_payload_bytes + 1)
    if not payload:
        return jsonify({"ok": False, "error_code": "empty_image"}), 400
    if len(payload) > max_payload_bytes:
        return jsonify({"ok": False, "error_code": "image_too_large"}), 413

    engine = _get_local_qr_engine()
    if engine is None:
        return jsonify({"ok": False, "error_code": "decoder_unavailable",
                        "message": "Run install_mobile_dependencies.bat once on the warehouse PC."}), 503

    zxingcpp, Image, ImageEnhance, ImageOps = engine
    started = perf_counter()
    try:
        with Image.open(BytesIO(payload)) as opened:
            if opened.format != "JPEG":
                return jsonify({"ok": False, "error_code": "invalid_image", "message": "JPEG content required."}), 400
            original_width, original_height = opened.size
            if (original_width < 48 or original_height < 48 or
                    original_width * original_height > 12_000_000):
                return jsonify({"ok": False, "error_code": "invalid_image_dimensions"}), 400
            image = ImageOps.exif_transpose(opened).convert("RGB")
        width, height = image.size
        # Keep resolution for small labels; only cap unusually large snapshots.
        if max(width, height) > 1600:
            scale = 1600 / max(width, height)
            image = image.resize((max(1, round(width * scale)), max(1, round(height * scale))), Image.Resampling.LANCZOS)

        # Pass 1: fast, normal-orientation QR scan. Avoid expensive rotate/invert work unless needed.
        barcode = zxingcpp.read_barcode(
            image,
            formats=zxingcpp.BarcodeFormat.QRCode,
            try_rotate=False,
            try_downscale=False,
            try_invert=False,
        )
        # Pass 2: broaden orientation and polarity for angled or inverted labels.
        if barcode is None:
            barcode = zxingcpp.read_barcode(
                image,
                formats=zxingcpp.BarcodeFormat.QRCode,
                try_rotate=True,
                try_downscale=False,
                try_invert=True,
            )
        # Pass 3: contrast/edge enhancement for yellow paper labels, faded thermal prints and glare.
        if barcode is None:
            gray = ImageOps.grayscale(image)
            enhanced = ImageOps.autocontrast(gray, cutoff=1)
            enhanced = ImageEnhance.Contrast(enhanced).enhance(1.18)
            enhanced = ImageEnhance.Sharpness(enhanced).enhance(1.55)
            barcode = zxingcpp.read_barcode(
                enhanced,
                formats=zxingcpp.BarcodeFormat.QRCode,
                try_rotate=True,
                try_downscale=False,
                try_invert=True,
            )
        elapsed_ms = round((perf_counter() - started) * 1000, 1)
        if barcode is None or not str(getattr(barcode, "text", "")).strip():
            return jsonify({"ok": False, "error_code": "not_found", "elapsed_ms": elapsed_ms})
        value = str(barcode.text).strip()
        if len(value) > 2048:
            return jsonify({"ok": False, "error_code": "payload_too_long"}), 422
        return jsonify({"ok": True, "data": value, "engine": "ZXing-C++ local",
                        "elapsed_ms": elapsed_ms, "image_width": image.width, "image_height": image.height})
    except Exception as ex:
        # Do not return internal traces or filesystem details to the phone.
        return jsonify({"ok": False, "error_code": "decode_error", "message": str(ex)[:180]}), 422

def _lookup_material_payload(raw_sku: str):
    return lookup_material_payload(db, raw_sku, LOGGER)

@app.get("/api/lookup")
def lookup_query():
    # Query-string form avoids path-decoding differences between mobile browsers.
    return jsonify(_lookup_material_payload(request.args.get("sku", "")))


@app.get("/api/lookup/<path:sku>")
def lookup_path(sku):
    # Keep the V2.9 URL form available for compatibility with cached pages.
    return jsonify(_lookup_material_payload(sku))

@app.get("/api/locations")
def locations():
    return jsonify(db.list_locations())


@app.post("/api/movement")
def movement():
    data = request.get_json(force=True, silent=True) or {}
    sku = normalize_sku(data.get("sku", ""))
    kind = data.get("movement_type")
    location = str(data.get("location", "")).strip()
    description = str(data.get("description", "")).strip()
    specification = str(data.get("specification", "")).strip()
    operator = str(data.get("operator", "")).strip()
    note = str(data.get("note", "")).strip()
    occurred_at = str(data.get("occurred_at", now_text())).strip()
    try:
        qty = float(data.get("quantity", 0))
        if not isfinite(qty) or qty < 0:
            raise ValueError("数量必须为有限的非负数。")
        if not sku or not location:
            raise ValueError("请填写物料号和库位。")
        if kind not in ("入库", "出库"):
            raise ValueError("请选择入库或出库。")

        if qty == 0:
            if kind != "入库":
                raise ValueError("出库数量必须大于 0。")
            if not db.get_material(sku):
                raise ValueError("数量为 0 时只能调整已有物料的库位，请先正常入库建立物料档案。")
            before, after = db.adjust_material_location(
                sku, location, occurred_at, operator=operator, note=note,
                description=description or None, specification=specification or None,
            )
            actual_kind = "库位调整"
            message = "库位调整成功，库存数量未改变。"
        else:
            if kind == "入库" and not db.get_material(sku) and not description:
                raise ValueError("新物料首次入库，请填写物料名称。")
            before, after = db.record_movement(
                sku, kind, qty, location, occurred_at, operator=operator, note=note,
                description=description or None, specification=specification or None,
            )
            actual_kind = kind
            message = f"{kind}成功"

        material = db.get_material(sku)
        return jsonify({"ok": True, "message": message, "movement_type": actual_kind,
                       "sku": material["sku"], "description": material["description"],
                       "specification": material.get("specification", ""),
                       "balance_before": before, "balance_after": after})
    except (ValueError, TypeError, OverflowError) as ex:
        return jsonify({"ok": False, "error": str(ex)}), 400

if __name__ == "__main__":
    import socket
    import threading
    from werkzeug.serving import make_server
    from tls_manager import ensure_tls_material, create_server_ssl_context
    from certificate_portal import create_certificate_portal

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("192.0.2.1", 80))
            lan_ip = sock.getsockname()[0]
        finally:
            sock.close()
        if not lan_ip or lan_ip.startswith("127."):
            raise RuntimeError("未检测到有效的局域网 IPv4 地址")
        tls_files = ensure_tls_material(APP_HOME, lan_ip)
        ssl_context = create_server_ssl_context(tls_files["server_cert"], tls_files["server_key"])
    except Exception as exc:
        raise SystemExit(f"无法准备局域网 HTTPS 服务：{exc}")

    https_server = make_server("0.0.0.0", 5000, app, threaded=True, ssl_context=ssl_context)
    https_url = f"https://{lan_ip}:5000"
    portal = create_certificate_portal(
        tls_files["profile"], tls_files["ca_cert"], https_url, str(tls_files["fingerprint"])
    )
    bootstrap_server = make_server("0.0.0.0", 5100, portal, threaded=True)
    threading.Thread(target=bootstrap_server.serve_forever, daemon=True).start()
    print("\n科能仓库管理系统 V3.0 启动中")
    print(f"手机日常访问（HTTPS）：{https_url}")
    print(f"iPhone 首次证书设置（HTTP，仅下载证书）：http://{lan_ip}:5100/")
    print("iPhone 安装描述文件后，还需在「设置 > 通用 > 关于本机 > 证书信任设置」开启根证书完全信任。")
    print("HTTP 引导端口仅提供公开证书文件，不提供库存 API。请勿暴露到公网。按 Ctrl+C 停止服务。\n")
    try:
        https_server.serve_forever()
    finally:
        bootstrap_server.shutdown()
        bootstrap_server.server_close()
        https_server.server_close()

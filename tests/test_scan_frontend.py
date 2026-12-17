from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "templates" / "mobile.html").read_text(encoding="utf-8")

def test_camera_scan_loop_starts_before_engine_probe_finishes():
    start = HTML.index("async function startCameraInternal()")
    end = HTML.index("async function scanTick(session)", start)
    body = HTML[start:end]
    assert body.index("scanTimer=setTimeout(()=>scanTick(session),60)") < body.index("const engine=await initializeScanWorker(session)")
    assert "checkLocalScanner(1000)" in body

def test_camera_constraints_are_non_blocking():
    start = HTML.index("function tuneCameraTrack(session)")
    end = HTML.index("async function checkLocalScanner", start)
    body = HTML[start:end]
    assert "await track.applyConstraints" not in body
    assert "Promise.resolve().then(()=>track.applyConstraints" in body

def test_main_thread_barcode_detector_fallback_exists():
    assert "window.BarcodeDetector" in HTML
    assert "scanMainDetector.detect(canvas)" in HTML

def test_video_first_frame_does_not_kill_scan_loop():
    assert "scanTimer=setTimeout(()=>scanTick(session),90);return;" in HTML

def test_scan_engine_status_separates_camera_fps_from_scanner_engine():
    assert "相机帧率" in HTML
    assert "识别：${scanEngineLabel}" in HTML

def test_worker_version_bumped():
    assert "qr_detect_worker.js?v=3.1.6" in HTML


def test_ios_compatibility_uses_server_decoder_fallback():
    assert "function isIOSBrowser()" in HTML
    assert "isIOSBrowser()?460:320" in HTML
    assert "仓库电脑本地 ZXing-C++" in HTML
    assert "Safari" in HTML


def test_successful_scan_uses_same_stop_button_action_before_lookup():
    start = HTML.index("async function onScanned(")
    end = HTML.index("function stopCamera(hide=true)", start)
    body = HTML[start:end]
    assert "stopCameraFromButton();" in body
    assert "stopButton.click()" not in body
    assert "stopCameraFromButton()" in HTML
    assert "await drawFreezeFrame" not in body
    assert "await lookup()" in body
    assert "showStatus('扫码识别成功：'+value,'ok')" in body
    assert "setCameraPanelVisible(false)" in body


def test_mobile_form_uses_compact_one_screen_layout():
    assert ".compact-pair" in HTML
    assert "@media(max-height:760px)" in HTML
    assert 'id="submitBtn"' in HTML


def test_camera_panel_is_forcibly_hidden_after_scan_even_on_ios():
    assert ".camera.hidden{display:none!important}" in HTML
    assert "#cameraBox[hidden],#cameraViewport[hidden]{display:none!important}" in HTML
    start = HTML.index("async function onScanned(")
    end = HTML.index("function stopCamera(hide=true)", start)
    body = HTML[start:end]
    assert "stopCameraFromButton();" in body
    assert "stopButton.click()" not in body
    assert "setCameraPanelVisible(false)" in body
    assert "document.body.classList.add('scan-result-ready')" in body
    assert "await lookup()" in body

def test_stop_camera_hides_panel_before_any_potential_camera_promise():
    start = HTML.index("function stopCamera(hide=true)")
    end = HTML.index("loadLocations();", start)
    body = HTML[start:end]
    assert "setCameraPanelVisible(false)" in body
    assert "box.hidden=true" in HTML
    assert "viewport.hidden=true" in HTML
    assert "t.stop()" in body
    assert "video.pause();video.srcObject=null;video.removeAttribute('src');video.load()" in body
    assert "await track.applyConstraints" not in body

def test_scan_result_shows_material_summary_without_duplicate_history_row():
    start = HTML.index("function renderMaterial(d)")
    end = HTML.index("function esc(s)", start)
    body = HTML[start:end]
    assert "总库存：<b>${formatQty(d.total)}</b>" in body
    assert "location_history" not in body
    assert "${history}" not in body
    assert "body.scan-result-ready .result" in HTML
    assert "body.scan-result-ready .stocklist" in HTML


def test_material_name_and_specification_share_compact_row():
    assert '<div class="row compact-pair"><div><label>物料名称' in HTML
    assert '<div><label>规格型号</label><input id="specification"' in HTML


def test_manual_stop_button_and_auto_stop_share_same_handler():
    assert 'id="stopScanBtn"' in HTML
    assert 'onclick="stopCameraFromButton()"' in HTML
    start = HTML.index("function stopCameraFromButton()")
    end = HTML.index("async function onScanned(", start)
    assert "document.body.classList.add('scan-result-ready')" in HTML[start:end]
    assert "stopCamera(true)" in HTML[start:end]


def test_result_compact_layout_applies_to_short_and_narrow_screens():
    assert "@media(max-height:820px)" in HTML
    assert "@media(max-width:390px)" in HTML
    assert "body.scan-result-ready .result" in HTML


def test_successful_scan_runs_same_stop_handler_and_detaches_camera_dom():
    start = HTML.index("async function onScanned(")
    end = HTML.index("function stopCamera(hide=true)", start)
    body = HTML[start:end]
    assert "stopCameraFromButton();" in body
    assert "stopButton.click()" not in body
    assert "cameraNodes.video" in body
    assert "cameraAnchor.parentNode.insertBefore(cameraNodes.box,cameraAnchor.nextSibling)" in HTML
    assert "if(box.isConnected)box.remove()" in HTML

def test_stop_handler_is_shared_by_manual_and_auto_stop():
    assert 'onclick="stopCameraFromButton()"' in HTML
    start = HTML.index("function stopCameraFromButton()")
    end = HTML.index("async function onScanned(", start)
    handler = HTML[start:end]
    assert "stopCamera(true)" in handler
    assert "scan-result-ready" in handler


def test_camera_dom_is_detached_after_stop_and_remounted_on_restart():
    assert "const cameraNodes={" in HTML
    assert "if(box.isConnected)box.remove()" in HTML
    assert "function mountCameraPanel()" in HTML
    assert "cameraAnchor.parentNode.insertBefore(cameraNodes.box,cameraAnchor.nextSibling)" in HTML
    stop_start = HTML.index("function stopCameraFromButton()")
    stop_end = HTML.index("async function onScanned(", stop_start)
    assert "stopCamera(true)" in HTML[stop_start:stop_end]


def test_auto_stop_calls_same_handler_directly_not_synthetic_click():
    start = HTML.index("async function onScanned(")
    end = HTML.index("function stopCamera(hide=true)", start)
    body = HTML[start:end]
    assert "stopCameraFromButton();" in body
    assert "stopButton.click()" not in body
    assert "扫码识别成功：'+value" in body
    assert "cameraNodes.video" in body


def test_inbound_zero_quantity_is_presented_as_location_adjustment():
    assert 'min="0" step="0.01" placeholder="入库可填 0.00"' in HTML
    assert "入库填 0.00 = 仅调整库位" in HTML
    assert "const action=(mode==='入库'&&qty===0)?'库位调整':mode" in HTML
    assert "确认仅调整库位？库存数量不会改变。" in HTML
    assert "库存总量保持不变" in HTML


def test_mobile_form_updates_quantity_minimum_for_outbound():
    assert "el('quantity').min=m==='入库'?'0':'0.01'" in HTML
    assert "if(mode==='出库'&&qty<=0)" in HTML

def test_scan_result_does_not_append_duplicate_location_history():
    start = HTML.index("function renderMaterial(d)")
    end = HTML.index("function esc(s)", start)
    body = HTML[start:end]
    assert "location_history" not in body
    assert "${history}" not in body
    assert "库位：${esc(x.location)}" in body

def test_scan_result_stock_locations_show_location_only():
    start = HTML.index("function renderMaterial(d)")
    end = HTML.index("function esc(s)", start)
    body = HTML[start:end]
    assert '<div class="stock-location">库位：${esc(x.location)}</div>' in body
    assert "${x.quantity}" not in body
    assert "总库存：<b>${formatQty(d.total)}</b>" in body
    assert '<div class="stocklist">' in body

def test_mobile_quantity_fields_and_summaries_use_two_decimal_precision():
    assert 'step="0.01"' in HTML
    assert "function formatQty(value)" in HTML
    assert "minimumFractionDigits:2,maximumFractionDigits:2" in HTML
    assert "formatQty(d.total)" in HTML
    assert "formatQty(d.balance_before)" in HTML
    assert "formatQty(d.balance_after)" in HTML
    assert "fractionalDigits>2" in HTML
    assert "Math.round(number*100)" in HTML

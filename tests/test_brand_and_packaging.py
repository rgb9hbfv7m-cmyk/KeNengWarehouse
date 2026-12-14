from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HTML = (ROOT / "templates" / "mobile.html").read_text(encoding="utf-8")


def test_mobile_page_uses_keneng_brand_only_in_header():
    assert "<title>科能仓库管理系统</title>" in HTML
    assert '<div class="top"><h1>科能仓库管理系统</h1></div>' in HTML
    assert "仓库扫码操作 V2.8" not in HTML
    assert "本机 QR 检测 + 局域网 ZXing-C++ 回退" not in HTML
    assert '<div class="foot">' not in HTML


def test_camera_debug_metadata_is_not_user_visible():
    assert ".scanmeta{display:none!important}" in HTML


def test_windows_packaging_contains_runtime_bundle_instructions():
    build_script = (ROOT / "build_windows_release.bat").read_text(encoding="utf-8")
    assert "warehouse_build.spec" in build_script
    spec = (ROOT / "warehouse_build.spec").read_text(encoding="utf-8")
    assert "collect_all(package)" in spec
    assert "os.path.join(ROOT, \"templates\")" in spec
    assert "_internal" in build_script
    assert "KeNengWarehouse.exe" in build_script
    assert all(ord(ch) < 128 for ch in build_script)
    assert "README.md" in build_script and "CHANGELOG.md" in build_script
    launcher = (ROOT / "mobile_launcher.py").read_text(encoding="utf-8")
    assert "make_server" in launcher
    assert 'text="进入仓库管理系统"' in launcher
    assert "command=self.open_desktop" in launcher
    assert 'text="打开手机扫码网页"' in launcher
    assert "command=self.open_local" in launcher
    assert 'self.enter_button.configure(state="normal")' in launcher
    assert 'webbrowser.open(self.server_url, new=2)' in launcher
    assert 'webbrowser.open(f"https://127.0.0.1:' not in launcher


def test_frozen_data_directory_uses_one_shared_path_resolver():
    mobile_server = (ROOT / "mobile_server.py").read_text(encoding="utf-8")
    desktop = (ROOT / "app.py").read_text(encoding="utf-8")
    resolver = (ROOT / "app_paths.py").read_text(encoding="utf-8")
    assert "from app_paths import APP_HOME, DB_PATH" in mobile_server
    assert "from app_paths import APP_HOME, DB_PATH" in desktop
    assert "Path(sys.executable).resolve().parent" in resolver

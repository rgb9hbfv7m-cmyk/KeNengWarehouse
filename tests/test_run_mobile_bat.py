from pathlib import Path


def test_run_mobile_bat_starts_full_launcher_and_keeps_console_open():
    bat = (Path(__file__).resolve().parents[1] / "run_mobile_windows.bat").read_text(encoding="ascii")
    assert "mobile_launcher.py" in bat
    assert "mobile_server.py" not in bat
    assert 'cmd%" /k' not in bat  # guard against malformed command-shell syntax
    assert 'pause >nul' in bat
    assert "run_mobile_windows.log" in bat
    assert "flask, cryptography, openpyxl, PIL, zxingcpp, tkinter" in bat

import ast
from pathlib import Path


def test_primary_launcher_button_opens_desktop_manager():
    source = Path(__file__).resolve().parents[1] / "mobile_launcher.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    calls = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "Button":
                for keyword in node.keywords:
                    if keyword.arg == "command" and isinstance(keyword.value, ast.Attribute):
                        calls.append(keyword.value.attr)
    assert "open_desktop" in calls
    assert "open_local" in calls


def test_primary_and_mobile_navigation_are_labeled_separately():
    source = Path(__file__).resolve().parents[1] / "mobile_launcher.py"
    text = source.read_text(encoding="utf-8")
    assert 'text="进入仓库管理系统"' in text
    assert 'command=self.open_desktop' in text
    assert 'text="打开手机扫码网页"' in text
    assert 'command=self.open_local' in text

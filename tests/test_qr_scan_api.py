from io import BytesIO
from types import SimpleNamespace

from PIL import Image

import mobile_server


def make_jpeg():
    image = Image.new("RGB", (240, 240), "white")
    output = BytesIO()
    image.save(output, format="JPEG", quality=90)
    return output.getvalue()


def test_scan_route_requires_jpeg():
    client = mobile_server.app.test_client()
    response = client.post("/api/scan-qr", data=b"not an image", content_type="text/plain")
    assert response.status_code == 400
    assert response.get_json()["error_code"] == "invalid_image"


def test_scan_route_rejects_large_image():
    client = mobile_server.app.test_client()
    response = client.post("/api/scan-qr", data=b"x" * (2 * 1024 * 1024 + 1), content_type="image/jpeg")
    assert response.status_code == 413


def test_scan_route_rejects_cross_origin():
    client = mobile_server.app.test_client()
    response = client.post("/api/scan-qr", data=make_jpeg(), content_type="image/jpeg",
                           headers={"Origin": "https://example.invalid"})
    assert response.status_code == 403


def test_scan_route_uses_local_zxing(monkeypatch):
    class FakeZxing:
        class BarcodeFormat:
            QRCode = "QR_CODE"

        calls = []

        @classmethod
        def read_barcode(cls, image, **kwargs):
            assert kwargs["formats"] == "QR_CODE"
            cls.calls.append(kwargs)
            # Fast first pass misses; robust rotated/inverted pass succeeds.
            if kwargs["try_rotate"]:
                return SimpleNamespace(text="KN.XI.31.01.01.0037")
            return None

    monkeypatch.setattr(mobile_server, "_get_local_qr_engine",
                        lambda: (FakeZxing, Image, None, __import__("PIL.ImageOps", fromlist=["ImageOps"])))
    client = mobile_server.app.test_client()
    response = client.post("/api/scan-qr", data=make_jpeg(), content_type="image/jpeg")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["ok"] is True
    assert payload["data"] == "KN.XI.31.01.01.0037"


def test_scan_engine_reports_missing_decoder(monkeypatch):
    monkeypatch.setattr(mobile_server, "_get_local_qr_engine", lambda: None)
    client = mobile_server.app.test_client()
    response = client.get("/api/scan-engine")
    assert response.status_code == 200
    assert response.get_json()["available"] is False

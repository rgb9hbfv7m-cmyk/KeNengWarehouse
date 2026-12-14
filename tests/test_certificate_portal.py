import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from certificate_portal import create_certificate_portal  # noqa: E402
from tls_manager import ensure_tls_material  # noqa: E402


def test_certificate_portal_only_exposes_public_enrollment_files(tmp_path):
    files = ensure_tls_material(tmp_path, "192.168.29.5")
    app = create_certificate_portal(files["profile"], files["ca_cert"],
                                   "https://192.168.29.5:5000", str(files["fingerprint"]))
    client = app.test_client()

    home = client.get("/")
    assert home.status_code == 200
    assert b"https://192.168.29.5:5000" in home.data
    assert b"ios-profile.mobileconfig" in home.data
    assert b"Certificate Trust" not in home.data

    profile = client.get("/ios-profile.mobileconfig")
    assert profile.status_code == 200
    assert profile.mimetype == "application/x-apple-aspen-config"

    root = client.get("/root-ca.cer")
    assert root.status_code == 200
    assert root.data == Path(files["ca_cert"]).read_bytes()

    # The HTTP listener is deliberately not the inventory application.
    assert client.get("/api/locations").status_code == 404
    assert client.post("/api/movement", json={}).status_code == 404

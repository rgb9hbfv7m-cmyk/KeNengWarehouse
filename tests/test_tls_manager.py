import plistlib
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tls_manager import ensure_tls_material  # noqa: E402


def test_tls_material_has_lan_ip_san_and_persistent_ca(tmp_path):
    first = ensure_tls_material(tmp_path, "192.168.29.5")
    server_cert = x509.load_pem_x509_certificate(Path(first["server_cert"]).read_bytes())
    san = server_cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "192.168.29.5" in [str(value) for value in san.get_values_for_type(x509.IPAddress)]
    assert "127.0.0.1" in [str(value) for value in san.get_values_for_type(x509.IPAddress)]

    fingerprint = first["fingerprint"]
    second = ensure_tls_material(tmp_path, "192.168.29.5")
    assert second["fingerprint"] == fingerprint

    third = ensure_tls_material(tmp_path, "192.168.29.6")
    assert third["fingerprint"] == fingerprint
    changed_cert = x509.load_pem_x509_certificate(Path(third["server_cert"]).read_bytes())
    changed_san = changed_cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "192.168.29.6" in [str(value) for value in changed_san.get_values_for_type(x509.IPAddress)]


def test_apple_profile_contains_public_ca_certificate(tmp_path):
    files = ensure_tls_material(tmp_path, "192.168.29.5")
    profile = plistlib.loads(Path(files["profile"]).read_bytes())
    payload = profile["PayloadContent"][0]
    assert payload["PayloadType"] == "com.apple.security.root"
    assert payload["PayloadContent"] == Path(files["ca_cert"]).read_bytes()
    assert (Path(files["directory"]) / "root-ca.key").exists()
    assert b"PRIVATE KEY" not in Path(files["ca_cert"]).read_bytes()

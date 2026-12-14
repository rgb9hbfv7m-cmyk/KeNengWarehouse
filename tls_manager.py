"""Persistent local CA and iOS trust-profile support for the LAN web server.

The private root key stays on the warehouse PC under data/tls and is never served.
Only the public root certificate and an Apple configuration profile are downloadable.
"""
from __future__ import annotations

import datetime as dt
import ipaddress
import os
import plistlib
import socket
import ssl
import uuid
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


CA_NAME = "KeNeng Warehouse LAN Root CA"
CA_VALID_DAYS = 3650
SERVER_VALID_DAYS = 397


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _write_private_key(path: Path, key) -> None:
    payload = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(payload)
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(path)


def _write_bytes(path: Path, payload: bytes) -> None:
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(payload)
    temp.replace(path)


def _load_or_create_ca(directory: Path):
    key_path = directory / "root-ca.key"
    cert_path = directory / "root-ca.pem"
    if key_path.exists() and cert_path.exists():
        try:
            key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
            same_public_key = (
                key.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                ) == cert.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            )
            if (same_public_key and cert.not_valid_after_utc > _utcnow() + dt.timedelta(days=30)
                    and cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca):
                return key, cert
        except Exception:
            pass

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "KeNeng"),
        x509.NameAttribute(NameOID.COMMON_NAME, CA_NAME),
    ])
    now = _utcnow()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=CA_VALID_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    _write_private_key(key_path, key)
    _write_bytes(cert_path, cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def _server_cert_matches(cert: x509.Certificate, ip_address: str, hostname: str, ca_cert: x509.Certificate) -> bool:
    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        names = set(san.get_values_for_type(x509.IPAddress))
        dns_names = set(san.get_values_for_type(x509.DNSName))
        current = _utcnow()
        return (
            cert.issuer == ca_cert.subject
            and ipaddress.ip_address(ip_address) in names
            and ipaddress.ip_address("127.0.0.1") in names
            and "localhost" in dns_names
            and hostname.lower() in {n.lower() for n in dns_names}
            and cert.not_valid_after_utc > current + dt.timedelta(days=14)
        )
    except Exception:
        return False


def _create_server_certificate(directory: Path, ca_key, ca_cert,
                               ip_address: str, hostname: str) -> None:
    ip_obj = ipaddress.ip_address(ip_address)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    names: list[x509.GeneralName] = [
        x509.IPAddress(ip_obj),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        x509.DNSName("localhost"),
    ]
    if hostname and hostname.lower() != "localhost":
        try:
            hostname_ascii = hostname.encode("idna").decode("ascii")
            if hostname_ascii:
                names.append(x509.DNSName(hostname_ascii))
        except UnicodeError:
            # LAN access uses the numeric IP SAN; a non-ASCII Windows host name is optional.
            pass
    subject = x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "KeNeng"),
        x509.NameAttribute(NameOID.COMMON_NAME, ip_address),
    ])
    now = _utcnow()
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=SERVER_VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(names), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    _write_private_key(directory / "server.key", key)
    _write_bytes(directory / "server.crt", cert.public_bytes(serialization.Encoding.PEM))


def _write_apple_profile(directory: Path, ca_cert: x509.Certificate) -> Path:
    cert_der = ca_cert.public_bytes(serialization.Encoding.DER)
    cert_path = directory / "root-ca.cer"
    profile_path = directory / "KeNeng-Warehouse-Root-CA.mobileconfig"
    _write_bytes(cert_path, cert_der)

    cert_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, "com.keneng.warehouse.root-ca"))
    profile_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, "com.keneng.warehouse.ios-trust-profile"))
    certificate_payload = {
        "PayloadType": "com.apple.security.root",
        "PayloadVersion": 1,
        "PayloadIdentifier": "com.keneng.warehouse.rootca",
        "PayloadUUID": cert_uuid,
        "PayloadDisplayName": CA_NAME,
        "PayloadDescription": "用于信任仓库电脑在局域网内提供的 HTTPS 证书。",
        "PayloadContent": cert_der,
    }
    profile = {
        "PayloadType": "Configuration",
        "PayloadVersion": 1,
        "PayloadIdentifier": "com.keneng.warehouse.ios-trust",
        "PayloadUUID": profile_uuid,
        "PayloadDisplayName": "科能仓库系统 HTTPS 信任证书",
        "PayloadDescription": (
            "安装后仍需在 iPhone 设置 > 通用 > 关于本机 > 证书信任设置中，"
            "手动开启该根证书的完全信任。"
        ),
        "PayloadOrganization": "KeNeng",
        "PayloadContent": [certificate_payload],
    }
    _write_bytes(profile_path, plistlib.dumps(profile, fmt=plistlib.FMT_XML, sort_keys=False))
    return profile_path


def ensure_tls_material(app_home: Path, lan_ip: str) -> dict[str, Path | str]:
    """Ensure a persistent CA and a server certificate whose SAN covers lan_ip."""
    try:
        ipaddress.ip_address(lan_ip)
    except ValueError as exc:
        raise ValueError(f"无效的电脑局域网 IP：{lan_ip}") from exc

    directory = Path(app_home) / "data" / "tls"
    directory.mkdir(parents=True, exist_ok=True)
    hostname = socket.gethostname().split(".")[0]
    ca_key, ca_cert = _load_or_create_ca(directory)

    cert_path = directory / "server.crt"
    key_path = directory / "server.key"
    regenerate = not (cert_path.exists() and key_path.exists())
    if not regenerate:
        try:
            existing = x509.load_pem_x509_certificate(cert_path.read_bytes())
            existing_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
            key_matches = (
                existing_key.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                ) == existing.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
            )
            regenerate = (not key_matches) or not _server_cert_matches(existing, lan_ip, hostname, ca_cert)
        except Exception:
            regenerate = True
    if regenerate:
        _create_server_certificate(directory, ca_key, ca_cert, lan_ip, hostname)

    profile_path = _write_apple_profile(directory, ca_cert)
    return {
        "directory": directory,
        "ca_cert": directory / "root-ca.cer",
        "profile": profile_path,
        "server_cert": cert_path,
        "server_key": key_path,
        "hostname": hostname,
        "fingerprint": ca_cert.fingerprint(hashes.SHA256()).hex(":").upper(),
    }


def create_server_ssl_context(cert_path: Path, key_path: Path) -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(cert_path), str(key_path))
    return context

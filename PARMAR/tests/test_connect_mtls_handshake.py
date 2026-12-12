import shutil
import socket
import ssl
import subprocess
import threading

import pytest

from PARMAR.connect.client_auth import (
    MutualTLSClientIdentityResolver,
    VerifiedClientIdentity,
)
from PARMAR.connect.mtls_registry import SQLiteMTLSClientRegistry


pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="OpenSSL CLI is required")


def _run(*args):
    subprocess.run(args, check=True, capture_output=True, text=True)


def _issue_certificate(tmp_path, name, ca_cert, ca_key, extensions):
    key = tmp_path / f"{name}.key"
    csr = tmp_path / f"{name}.csr"
    cert = tmp_path / f"{name}.pem"
    ext = tmp_path / f"{name}.ext"
    _run("openssl", "req", "-new", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(key), "-out", str(csr), "-subj", f"/CN={name}")
    ext.write_text(extensions, encoding="utf-8")
    _run("openssl", "x509", "-req", "-in", str(csr), "-CA", str(ca_cert),
         "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(cert),
         "-days", "2", "-sha256", "-extfile", str(ext))
    return cert, key


@pytest.fixture
def certificates(tmp_path):
    ca_key = tmp_path / "ca.key"
    ca_cert = tmp_path / "ca.pem"
    _run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(ca_key), "-out", str(ca_cert), "-subj",
         "/CN=PARMAR CONNECT test CA", "-days", "2", "-sha256")
    server_cert, server_key = _issue_certificate(
        tmp_path, "server", ca_cert, ca_key,
        "subjectAltName=DNS:localhost,IP:127.0.0.1\nextendedKeyUsage=serverAuth\n",
    )
    client_cert, client_key = _issue_certificate(
        tmp_path, "trusted-client", ca_cert, ca_key,
        "extendedKeyUsage=clientAuth\n",
    )
    other_cert, other_key = _issue_certificate(
        tmp_path, "unregistered-client", ca_cert, ca_key,
        "extendedKeyUsage=clientAuth\n",
    )
    return ca_cert, server_cert, server_key, client_cert, client_key, other_cert, other_key


def _handshake_and_resolve(certificates, registry, client_pair):
    ca_cert, server_cert, server_key, _, _, _, _ = certificates
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.minimum_version = ssl.TLSVersion.TLSv1_2
    server_context.verify_mode = ssl.CERT_REQUIRED
    server_context.load_cert_chain(str(server_cert), str(server_key))
    server_context.load_verify_locations(cafile=str(ca_cert))

    client_context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=str(ca_cert))
    client_context.check_hostname = True
    client_context.minimum_version = ssl.TLSVersion.TLSv1_2
    client_context.load_cert_chain(str(client_pair[0]), str(client_pair[1]))

    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    result = {}
    failure = {}

    def serve():
        try:
            raw, _ = listener.accept()
            with server_context.wrap_socket(raw, server_side=True) as tls:
                result["identity"] = MutualTLSClientIdentityResolver(registry)(tls)
                result["version"] = tls.version()
        except Exception as exc:
            failure["error"] = exc
        finally:
            listener.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        with client_context.wrap_socket(
            socket.create_connection(("127.0.0.1", port)), server_hostname="localhost"
        ):
            pass
    finally:
        thread.join(timeout=5)
    assert not thread.is_alive()
    return result, failure


def test_real_mutual_tls_handshake_resolves_registered_client_certificate(tmp_path, certificates):
    _, _, _, client_cert, client_key, _, _ = certificates
    der = ssl.PEM_cert_to_DER_cert(client_cert.read_text(encoding="utf-8"))
    identity = VerifiedClientIdentity("verified-client", "Verified Test Client")
    store = SQLiteMTLSClientRegistry(tmp_path / "private" / "mtls.sqlite3")
    store.register(certificate_der=der, identity=identity)
    result, failure = _handshake_and_resolve(certificates, store, (client_cert, client_key))
    assert not failure
    assert result["identity"] == identity
    assert result["version"] in {"TLSv1.2", "TLSv1.3"}


def test_real_mutual_tls_handshake_rejects_unregistered_client_certificate(tmp_path, certificates):
    _, _, _, _, _, other_cert, other_key = certificates
    store = SQLiteMTLSClientRegistry(tmp_path / "private" / "mtls.sqlite3")
    result, failure = _handshake_and_resolve(certificates, store, (other_cert, other_key))
    assert result == {}
    assert isinstance(failure.get("error"), PermissionError)


def test_real_mutual_tls_handshake_rejects_client_without_certificate(certificates):
    ca_cert, server_cert, server_key, _, _, _, _ = certificates
    server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_context.verify_mode = ssl.CERT_REQUIRED
    server_context.load_cert_chain(str(server_cert), str(server_key))
    server_context.load_verify_locations(cafile=str(ca_cert))
    client_context = ssl.create_default_context(ssl.Purpose.SERVER_AUTH, cafile=str(ca_cert))
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    server_errors = []

    def serve():
        try:
            raw, _ = listener.accept()
            with server_context.wrap_socket(raw, server_side=True):
                pass
        except Exception as exc:
            server_errors.append(exc)
        finally:
            listener.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        with client_context.wrap_socket(
            socket.create_connection(("127.0.0.1", port)), server_hostname="localhost"
        ):
            pass
    except (ssl.SSLError, OSError):
        pass
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert server_errors


def test_real_mutual_tls_handshake_rejects_certificate_from_untrusted_ca(tmp_path, certificates):
    rogue_ca_key = tmp_path / "rogue-ca.key"
    rogue_ca_cert = tmp_path / "rogue-ca.pem"
    _run("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(rogue_ca_key), "-out", str(rogue_ca_cert), "-subj",
         "/CN=Untrusted Test CA", "-days", "2", "-sha256")
    rogue_cert, rogue_key = _issue_certificate(
        tmp_path, "rogue-client", rogue_ca_cert, rogue_ca_key,
        "extendedKeyUsage=clientAuth\n",
    )
    store = SQLiteMTLSClientRegistry(tmp_path / "private" / "mtls.sqlite3")
    result, failure = _handshake_and_resolve(certificates, store, (rogue_cert, rogue_key))
    assert result == {}
    assert isinstance(failure.get("error"), ssl.SSLError)

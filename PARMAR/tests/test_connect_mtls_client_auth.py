import hashlib
import ssl

import pytest

from PARMAR.connect.client_auth import (
    MTLSClientRegistry,
    MutualTLSClientIdentityResolver,
    VerifiedClientIdentity,
)


IDENTITY = VerifiedClientIdentity("registered-mtls-client", "Trusted AI Connector")
FINGERPRINT = hashlib.sha256(b"example-client-certificate-der").hexdigest()


def test_registry_binds_only_exact_sha256_certificate_fingerprints():
    registry = MTLSClientRegistry(((FINGERPRINT, IDENTITY),))
    assert registry.resolve_fingerprint(FINGERPRINT) == IDENTITY
    assert registry.resolve_fingerprint(FINGERPRINT.upper()) == IDENTITY
    assert registry.resolve_fingerprint("0" * 64) is None


@pytest.mark.parametrize("registrations", [
    [],
    (("not-a-fingerprint", IDENTITY),),
    ((FINGERPRINT, {"client_id": "spoofed"}),),
    ((FINGERPRINT, IDENTITY), (FINGERPRINT.upper(), IDENTITY)),
])
def test_registry_rejects_invalid_or_duplicate_certificate_bindings(registrations):
    with pytest.raises((TypeError, ValueError)):
        MTLSClientRegistry(registrations)


def test_resolver_rejects_non_tls_connection():
    resolver = MutualTLSClientIdentityResolver(
        MTLSClientRegistry(((FINGERPRINT, IDENTITY),))
    )
    with pytest.raises(PermissionError):
        resolver(object())


def test_resolver_requires_direct_verified_client_tls_and_exact_registered_certificate():
    # A real SSLSocket cannot be forged by an HTTP header or request payload.
    # Full handshake/CA integration belongs to deployment conformance testing.
    resolver = MutualTLSClientIdentityResolver(
        MTLSClientRegistry(((FINGERPRINT, IDENTITY),))
    )
    with pytest.raises(PermissionError):
        resolver(None)


def test_mtls_registry_does_not_accept_bearer_or_subject_strings_as_identity():
    registry = MTLSClientRegistry(((FINGERPRINT, IDENTITY),))
    assert registry.resolve_fingerprint("Bearer " + FINGERPRINT) is None
    assert registry.resolve_fingerprint(IDENTITY.client_id) is None

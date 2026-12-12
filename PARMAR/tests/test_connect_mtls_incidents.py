from datetime import datetime, timezone
import pytest
from PARMAR.connect.client_auth import VerifiedClientIdentity
from PARMAR.connect.mtls_registry import SQLiteMTLSClientRegistry
I=VerifiedClientIdentity("incident-client","Incident Client")
J=VerifiedClientIdentity("other-client","Other Client")
NOW=datetime(2026,12,12,tzinfo=timezone.utc)
A,B,C=b"incident-A",b"incident-B",b"incident-C"
def reg(tmp): return SQLiteMTLSClientRegistry(tmp/"private"/"mtls.sqlite3")
def test_client_wide_emergency_revoke_and_audit(tmp_path):
    r=reg(tmp_path); a=r.register(certificate_der=A,identity=I,now=NOW); b=r.register(certificate_der=B,identity=I,now=NOW); c=r.register(certificate_der=C,identity=J,now=NOW)
    incident=r.emergency_revoke(actor_id="operator-1",severity="critical",reason_code="compromise",description="Key compromise suspected",client_id=I.client_id,now=NOW)
    assert incident.status=="open" and incident.opened_by=="operator-1"
    assert r.resolve_fingerprint(a.fingerprint) is None and r.resolve_fingerprint(b.fingerprint) is None
    assert r.resolve_fingerprint(c.fingerprint)==J and r.verify_audit_chain()
    assert [x.event_type for x in r.list_audit_events()][-3:]==["security_incident_opened","certificate_emergency_revoked","certificate_emergency_revoked"]
def test_fingerprint_target_only_revokes_one_certificate(tmp_path):
    r=reg(tmp_path); a=r.register(certificate_der=A,identity=I,now=NOW); b=r.register(certificate_der=B,identity=I,now=NOW)
    inc=r.emergency_revoke(actor_id="operator",severity="high",reason_code="key_loss",description="Lost key",fingerprint=a.fingerprint,now=NOW)
    assert inc.fingerprint==a.fingerprint and r.resolve_fingerprint(a.fingerprint) is None
    assert r.resolve_fingerprint(b.fingerprint)==I and r.verify_audit_chain()
def test_resolution_never_reactivates_revoked_certificate(tmp_path):
    r=reg(tmp_path); a=r.register(certificate_der=A,identity=I,now=NOW)
    inc=r.emergency_revoke(actor_id="operator",severity="high",reason_code="other",description="Containment",fingerprint=a.fingerprint,now=NOW)
    resolved=r.resolve_incident(incident_id=inc.incident_id,actor_id="operator-2",resolution_summary="Review complete")
    assert resolved.status=="resolved" and r.resolve_fingerprint(a.fingerprint) is None
    with pytest.raises(PermissionError): r.resolve_incident(incident_id=inc.incident_id,actor_id="operator",resolution_summary="Again")
    assert r.verify_audit_chain()
def test_incident_persists_across_registry_restart(tmp_path):
    r=reg(tmp_path); r.register(certificate_der=A,identity=I,now=NOW)
    inc=r.emergency_revoke(actor_id="operator",severity="medium",reason_code="operator_action",description="Containment",client_id=I.client_id,now=NOW)
    reopened=SQLiteMTLSClientRegistry(r.database_path)
    assert reopened.list_incidents(status="open")[0].incident_id==inc.incident_id
@pytest.mark.parametrize("severity,reason,description",[("urgent","compromise","bad"),("high","bad","bad"),("high","key_loss",""),("high","key_loss","x"*501)])
def test_invalid_incident_metadata_fails_closed(tmp_path,severity,reason,description):
    r=reg(tmp_path); r.register(certificate_der=A,identity=I,now=NOW)
    with pytest.raises(ValueError): r.emergency_revoke(actor_id="operator",severity=severity,reason_code=reason,description=description,client_id=I.client_id,now=NOW)
def test_failed_emergency_revoke_rolls_back_incident_and_audit(tmp_path):
    r=reg(tmp_path)
    with pytest.raises(LookupError): r.emergency_revoke(actor_id="operator",severity="critical",reason_code="compromise",description="Unknown target",fingerprint=r.fingerprint(A),now=NOW)
    assert r.list_incidents()==() and r.list_audit_events()==() and r.verify_audit_chain()

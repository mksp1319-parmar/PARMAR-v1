import sqlite3

import pytest

from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry


def test_database_integrity_check_accepts_healthy_registry(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "healthy-connect.sqlite3")
    registry.verify_database_integrity()


def test_database_integrity_check_detects_foreign_key_violation(tmp_path):
    database = tmp_path / "corrupt-connect.sqlite3"
    registry = SQLiteInvitationRegistry(database)
    # Simulate an offline/manual database edit that bypassed SQLite FK enforcement.
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA foreign_keys = OFF")
        db.execute(
            """INSERT INTO connect_requests
            (request_id, invitation_id, owner_id, client_id, client_name,
             requested_scopes_json, created_at, status, approved_scopes_json)
            VALUES ('orphan-request', 'missing-invitation', 'owner-1',
                    'client-1', 'Test Client', '["connect.tools.read"]',
                    '2026-12-13T00:00:00+00:00', 'pending', '[]')"""
        )
        db.commit()

    with pytest.raises(sqlite3.DatabaseError, match="foreign-key check failed"):
        registry.verify_database_integrity()

import sqlite3
import stat

import pytest

from PARMAR.connect.sqlite_invitations import SQLiteInvitationRegistry


def test_backup_is_consistent_private_and_preserves_persisted_records(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    created = registry.create(owner_id="owner-1", scopes={"connect.tools.read"})
    backup = registry.backup_database(tmp_path / "backups" / "connect-backup.sqlite3")

    assert backup.is_file()
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    SQLiteInvitationRegistry.validate_database_backup(backup)

    with sqlite3.connect(backup) as db:
        row = db.execute(
            "SELECT owner_id, token_digest, status FROM connect_invitations WHERE invitation_id=?",
            (created.invitation_id,),
        ).fetchone()
    assert row is not None
    assert row[0] == "owner-1"
    assert row[1] != created.token
    assert row[2] == "pending"


def test_backup_refuses_to_overwrite_existing_destination(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    destination = tmp_path / "backups" / "existing.sqlite3"
    destination.parent.mkdir(mode=0o700)
    destination.write_bytes(b"preserve-existing-file")

    with pytest.raises(FileExistsError):
        registry.backup_database(destination)
    assert destination.read_bytes() == b"preserve-existing-file"


def test_backup_validation_rejects_non_private_file(tmp_path):
    registry = SQLiteInvitationRegistry(tmp_path / "source" / "connect.sqlite3")
    backup = registry.backup_database(tmp_path / "backups" / "connect-backup.sqlite3")
    backup.chmod(0o644)

    with pytest.raises(ValueError, match="permissions must be private"):
        SQLiteInvitationRegistry.validate_database_backup(backup)


def test_backup_validation_rejects_incomplete_sqlite_schema(tmp_path):
    incomplete = tmp_path / "incomplete.sqlite3"
    with sqlite3.connect(incomplete) as db:
        db.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
    incomplete.chmod(0o600)

    with pytest.raises(sqlite3.DatabaseError, match="schema is incomplete"):
        SQLiteInvitationRegistry.validate_database_backup(incomplete)

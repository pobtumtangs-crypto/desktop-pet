"""Operator commands: backup and restore round-trip real accounts, and refuse bad input."""

import sqlite3
from pathlib import Path

import pytest

from tigerpet_server.app import backup_database, main, restore_database
from tigerpet_server.db import Database


def make_db(path):
    db = Database(str(path))
    a, secret_a = db.create_user("Ana", "Ana", "white_tiger")
    b, _secret_b = db.create_user("Bo", "Bo", "bunny")
    db.send_request(a["id"], b["id"])
    assert db.accept_request(b["id"], a["id"])
    db.close()
    return a, b, secret_a


def test_backup_then_restore_brings_back_accounts_and_friendships(tmp_path):
    live = tmp_path / "live.db"
    a, b, secret_a = make_db(live)
    backup = tmp_path / "backup.db"
    backup_database(str(live), str(backup))
    live.unlink()                                          # the disk died
    assert restore_database(str(backup), str(live)) is None
    db = Database(str(live))
    try:
        assert db.are_friends(a["id"], b["id"])
        assert db.verify(a["id"], secret_a)
        assert not db.verify(a["id"], "wrong-secret-wrong")
    finally:
        db.close()


def test_restore_refuses_to_overwrite_without_force_and_keeps_a_safety_copy(tmp_path):
    live = tmp_path / "live.db"
    make_db(live)
    backup = tmp_path / "backup.db"
    backup_database(str(live), str(backup))
    with pytest.raises(SystemExit, match="--force"):
        restore_database(str(backup), str(live))
    kept = restore_database(str(backup), str(live), force=True)
    assert kept and Path(kept).exists() and Path(kept).parent == tmp_path


def test_restore_rejects_files_that_are_not_tigerpet_databases(tmp_path):
    other = tmp_path / "other.db"
    c = sqlite3.connect(other)
    c.execute("CREATE TABLE t (x)")
    c.commit()
    c.close()
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not sqlite" * 100)
    live = tmp_path / "live.db"
    with pytest.raises(SystemExit, match="not a TigerPet database"):
        restore_database(str(other), str(live))
    with pytest.raises(SystemExit):
        restore_database(str(junk), str(live))
    with pytest.raises(SystemExit, match="not found"):
        restore_database(str(tmp_path / "missing.db"), str(live))
    assert not live.exists()


def test_command_line_backup_and_restore(tmp_path, capsys):
    live = tmp_path / "live.db"
    make_db(live)
    dest = tmp_path / "copy.db"
    main(["--db", str(live), "backup", str(dest)])
    assert dest.exists() and "backed up" in capsys.readouterr().out
    other = tmp_path / "new.db"
    main(["--db", str(other), "restore", str(dest)])
    assert other.exists() and "restored" in capsys.readouterr().out


def test_production_refuses_a_public_address_without_tls(tmp_path, monkeypatch):
    monkeypatch.setenv("TIGERPET_PRODUCTION", "1")
    monkeypatch.delenv("TIGERPET_TRUST_PROXY", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--host", "0.0.0.0", "--db", str(tmp_path / "x.db")])
    assert "TLS" in str(exc.value)

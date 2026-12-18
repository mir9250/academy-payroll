"""Remove teacher login IDs without changing account IDs or related records."""
import sqlite3
from contextlib import closing
from datetime import datetime


def migrate_v16(conn, backup_dir):
    if conn.execute('PRAGMA user_version').fetchone()[0] >= 16:
        return
    snapshot = backup_dir / f'마이그레이션전_v15_{datetime.now():%Y%m%d_%H%M%S_%f}.sqlite3'
    with closing(sqlite3.connect(snapshot)) as target:
        conn.backup(target)
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('ALTER TABLE teachers ADD COLUMN account_key TEXT')
        conn.execute('UPDATE teachers SET account_key=lower(hex(randomblob(16)))')
        conn.execute('CREATE UNIQUE INDEX idx_account_key ON teachers(account_key)')
        conn.execute("CREATE TRIGGER teacher_account_key AFTER INSERT ON teachers WHEN NEW.account_key IS NULL BEGIN UPDATE teachers SET account_key=lower(hex(randomblob(16))) WHERE id=NEW.id; END")
        conn.execute("UPDATE teachers SET login_id=NULL WHERE role='teacher'")
        conn.execute("CREATE TRIGGER teacher_no_login_insert BEFORE INSERT ON teachers WHEN NEW.role='teacher' AND NEW.login_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'teacher login ID forbidden'); END")
        conn.execute("CREATE TRIGGER teacher_no_login_update BEFORE UPDATE OF login_id,role ON teachers WHEN NEW.role='teacher' AND NEW.login_id IS NOT NULL BEGIN SELECT RAISE(ABORT, 'teacher login ID forbidden'); END")
        conn.execute('PRAGMA user_version=16')
        conn.commit()
    except Exception:
        conn.rollback()
        raise

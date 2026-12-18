"""Canonical student enrollment dates and correction audit, schema revision 17."""
import sqlite3
from contextlib import closing
from datetime import datetime

REGISTRATION_COLUMNS = ['student_id', 'registered_on']
CORRECTION_COLUMNS = ['id', 'student_id', 'old_date', 'new_date', 'changed_at']
REGISTRATION_BACKUP_TABLES = [
    ('학생등록일', 'student_registrations', REGISTRATION_COLUMNS),
    ('학생등록일정정이력', 'student_registration_corrections', CORRECTION_COLUMNS),
]


def migrate_student_registration(conn, backup_dir):
    if conn.execute('PRAGMA user_version').fetchone()[0] >= 17:
        return
    snapshot = backup_dir / f'학생등록일변경전_v16_{datetime.now():%Y%m%d_%H%M%S_%f}.sqlite3'
    with closing(sqlite3.connect(snapshot)) as target:
        conn.backup(target)
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('CREATE TABLE student_registrations(student_id INTEGER PRIMARY KEY REFERENCES students(id),registered_on TEXT NOT NULL)')
        conn.execute('CREATE TABLE student_registration_corrections(id INTEGER PRIMARY KEY AUTOINCREMENT,student_id INTEGER NOT NULL REFERENCES students(id),old_date TEXT NOT NULL,new_date TEXT NOT NULL,changed_at TEXT NOT NULL)')
        conn.execute('INSERT INTO student_registrations SELECT student_id,MIN(effective_date) FROM student_history GROUP BY student_id')
        conn.execute('PRAGMA user_version=17')
        conn.commit()
    except Exception:
        conn.rollback()
        raise

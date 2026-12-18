import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import create_app
from academy_v15 import BACKUP_TABLES, migrate_v15
from payroll_v14 import SETTLEMENT_COLUMNS, save_settlement as save_v14
from tests.helpers import setup_admin, login, register
from tests.test_academy import student, ratio, assign, auto_payload
from tests.test_v14_compatibility import make_v13


def make_v14(folder):
    # The migration snapshot is a genuine v14 schema, before any v15 columns exist.
    make_v13(folder)
    create_app(folder)
    snapshot=next((folder/'backups').glob('마이그레이션전_v14_*'))
    target=folder/'v14';target.mkdir()
    with closing(sqlite3.connect(snapshot)) as source, closing(sqlite3.connect(target/'academy_payroll.sqlite3')) as dest:
        source.backup(dest)
    with closing(sqlite3.connect(target/'academy_payroll.sqlite3')) as db:
        db.row_factory=sqlite3.Row
        db.execute("UPDATE teachers SET bank_name='가상 은행',account_number='000-0123',account_holder='가상 예금주' WHERE id=8")
        db.execute("INSERT INTO contracts(teacher_id,effective_date,pay_type,amount,withholding_bps,teacher_share_bps,tax_mode) VALUES (8,'2027-01-01','ratio',0,0,6000,'manual')")
        db.commit()
        save_v14(db,8,'2027-02',dict(revenue=1000000,base_deduction=0,teacher_share_bps=6000,tax_amount=1234,status='completed',expected_revision=0),7)
        db.commit()
    return target


def test_v14_migration_keeps_original_values_and_manual_history(tmp_path):
    folder=make_v14(tmp_path)
    with closing(sqlite3.connect(folder/'academy_payroll.sqlite3')) as db:
        tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence'")]
        columns={t:[r[1] for r in db.execute(f'PRAGMA table_info({t})')] for t in tables}
        before={t:db.execute(f'SELECT * FROM {t}').fetchall() for t in tables}
        before['teachers']=[tuple(None if columns['teachers'][i]=='login_id' and row[columns['teachers'].index('role')]=='teacher' else v for i,v in enumerate(row)) for row in before['teachers']]
    app=create_app(folder);create_app(folder)
    with closing(sqlite3.connect(folder/'academy_payroll.sqlite3')) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==17
        assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
        for t in tables:
            assert db.execute(f"SELECT {','.join(columns[t])} FROM {t}").fetchall()==before[t]
    assert len(list((folder/'backups').glob('마이그레이션전_v14_*')))==1
    with TestClient(app) as admin:
        login(admin,'old-admin')
        data=admin.get('/api/teachers/8/settlements/2027-02').json()
        assert data['net']==598766 and data['revenue_mode']=='manual' and data['student_snapshot']==[]
        assert admin.get('/api/students').json()['students']==[]
        login(admin,'old-teacher')
        assert admin.get('/api/teachers/8/months/2026-08').json()['salary']['gross']==75000


def test_v15_migration_aborts_without_backup(tmp_path):
    folder=make_v14(tmp_path)
    invalid=folder/'not-directory';invalid.write_text('synthetic')
    with closing(sqlite3.connect(folder/'academy_payroll.sqlite3')) as db:
        with pytest.raises(sqlite3.Error):migrate_v15(db,invalid)
        assert db.execute('PRAGMA user_version').fetchone()[0]==14
        assert 'students' not in [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]


def test_students_history_roster_backup_roundtrip_restart_and_tamper(tmp_path):
    app=create_app(tmp_path)
    with TestClient(app) as admin:
        setup_admin(admin)
        sid=student(admin,name='가상 백업 학생',phone='000-123-456',school='가상 학교',notes='=가상 메모')['id']
        tid=ratio(admin)
        assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':200001}}).status_code==200
        assert assign(admin,tid,[sid]).status_code==200
        endpoint,payload=auto_payload(admin,tid)
        assert admin.put(endpoint,json=payload).status_code==200
        payload.update(expected_revision=1,confirm_revision=True,tax_amount=1)
        assert admin.put(endpoint,json=payload).status_code==200
        assert admin.patch(f'/api/students/{sid}/status',json={'is_active':0,'effective_date':'2026-09-15'}).status_code==200
        original=admin.get(endpoint).json()
        data=admin.get('/api/backup/excel').content
        wb=load_workbook(io.BytesIO(data))
        assert all(name in wb.sheetnames for name,_,_ in BACKUP_TABLES)
        assert wb['학생정보']['D2'].value=='000-123-456' and wb['학생정보']['F2'].data_type=='s'
        result=admin.post('/api/backup/restore',files={'file':('v15.xlsx',data)})
        assert result.status_code==200,result.text
        login(admin,'admin')
        restored=admin.get(endpoint).json()
        assert restored['student_snapshot']==original['student_snapshot'] and restored['net']==original['net']
        assert len(restored['history'])==2
        assert admin.get(f'/api/students/{sid}').json()['phone']=='000-123-456'
        # Financial mismatch, missing roster row and overlapping assignment must all abort.
        for mutate in ('tuition','missing','overlap'):
            bad=load_workbook(io.BytesIO(data))
            if mutate=='tuition':bad['정산학생내역']['G2']=1
            if mutate=='missing':bad['정산학생내역'].delete_rows(2)
            if mutate=='overlap':
                values=[c.value for c in bad['담당학생이력'][2]];values[0]=999
                bad['담당학생이력'].append(values)
            stream=io.BytesIO();bad.save(stream);bad.close()
            assert admin.post('/api/backup/restore',files={'file':('invalid.xlsx',stream.getvalue())}).status_code==422
            assert admin.get(endpoint).json()['net']==original['net']
        wb.close()
    with TestClient(create_app(tmp_path)) as admin:
        login(admin,'admin')
        assert admin.get(endpoint).json()['net']==original['net']
        assert len(admin.get(f'/api/students/{sid}').json()['history'])==2


def test_v14_excel_import_clears_new_data_only_after_safe_backup(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        tid=ratio(admin)
        raw=dict(revenue=100000,base_deduction=0,teacher_share_bps=6000,tax_amount=0,status='completed',expected_revision=0)
        endpoint=f'/api/teachers/{tid}/settlements/2026-08'
        assert admin.put(endpoint,json=raw).status_code==200
        wb=load_workbook(io.BytesIO(admin.get('/api/backup/excel').content))
        wb['비율정산'].delete_cols(len(SETTLEMENT_COLUMNS)+1,4)
        for name,_,_ in BACKUP_TABLES:del wb[name]
        # A genuine old-format audit JSON has no v15 metadata.
        for row in wb['정산변경이력'].iter_rows(min_row=2):
            snapshot=json.loads(row[4].value)
            row[4].value=json.dumps({k:snapshot[k] for k in SETTLEMENT_COLUMNS},ensure_ascii=False)
        for row in wb['설정']:
            if row[0].value=='format_version':row[1].value='14'
        old=io.BytesIO();wb.save(old);wb.close()
        sid=student(admin)['id']
        result=admin.post('/api/backup/restore',files={'file':('v14.xlsx',old.getvalue())})
        assert result.status_code==200,result.text
        login(admin,'admin')
        assert admin.get('/api/students').json()['students']==[]
        assert admin.get(endpoint).json()['net']==60000
        backup=max((tmp_path/'backups').glob('복원전_안전백업_*'))
        with closing(sqlite3.connect(backup)) as db:
            assert db.execute('SELECT name FROM students WHERE id=?',(sid,)).fetchone()


def test_sqlite_auto_backup_restores_all_student_tables(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        sid=student(admin,phone='000-222-333')['id'];tid=ratio(admin)
        assert assign(admin,tid,[sid]).status_code==200
        assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100000}}).status_code==200
        endpoint,payload=auto_payload(admin,tid)
        assert admin.put(endpoint,json=payload).status_code==200
        expected=admin.get(endpoint).json()['student_snapshot']
    recovered=tmp_path/'recovered';recovered.mkdir()
    with closing(sqlite3.connect(tmp_path/'backups'/'급여관리_최신.sqlite3')) as source, closing(sqlite3.connect(recovered/'academy_payroll.sqlite3')) as destination:
        source.backup(destination)
    with TestClient(create_app(recovered)) as admin:
        login(admin,'admin')
        assert admin.get(f'/api/students/{sid}').json()['phone']=='000-222-333'
        assert admin.get(endpoint).json()['student_snapshot']==expected
        assert admin.get(endpoint).json()['net']==60000

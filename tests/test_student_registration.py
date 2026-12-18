import io
import json
import sqlite3

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import create_app
from tests.helpers import setup_admin, login
from tests.test_academy import student, ratio, assign, auto_payload


def test_correction_preserves_details_history_assignments_and_completed_pay(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        sid=student(admin,effective_date='2026-03-01',phone='000-123',school='학교',notes='비고')['id']
        tid=ratio(admin)
        assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100000}}).status_code==200
        assert assign(admin,tid,[sid],'2026-03-01').status_code==200
        endpoint,payload=auto_payload(admin,tid,'2026-03')
        assert admin.put(endpoint,json=payload).status_code==200
        frozen=admin.get(endpoint).json()
        before=admin.get(f'/api/students/{sid}').json()
        with sqlite3.connect(tmp_path/'academy_payroll.sqlite3') as db:
            assignments=db.execute('SELECT * FROM teacher_students').fetchall()
            completed=db.execute('SELECT * FROM ratio_settlements').fetchall()
            histories=db.execute('SELECT * FROM ratio_settlement_history').fetchall()
            rosters=db.execute('SELECT * FROM settlement_students').fetchall()
        # Move the real initial date earlier, then across an existing completed month.
        for day in ('2025-11-01','2026-05-01','2026-01-01'):
            result=admin.put(f'/api/students/{sid}',json={'registered_on':day,'effective_date':'2020-01-01'})
            assert result.status_code==200,result.text
            changed=result.json()['student']
            assert changed['registered_on']==day
            for key in ('id','name','grade','phone','school','notes','is_active','created_at','history'):
                assert changed[key]==before[key]
            current=admin.get(endpoint).json()
            for key in ('revenue','net','status','revision','confirmed_at','student_snapshot','history'):
                assert current[key]==frozen[key]
        assert [(h['old_date'],h['new_date']) for h in changed['registration_corrections']]==[
            ('2026-03-01','2025-11-01'),('2025-11-01','2026-05-01'),('2026-05-01','2026-01-01')]
        with sqlite3.connect(tmp_path/'academy_payroll.sqlite3') as db:
            assert db.execute('SELECT * FROM teacher_students').fetchall()==assignments
            assert db.execute('SELECT * FROM ratio_settlements').fetchall()==completed
            assert db.execute('SELECT * FROM ratio_settlement_history').fetchall()==histories
            assert db.execute('SELECT * FROM settlement_students').fetchall()==rosters
        # Correction history and canonical date survive Excel round-trip.
        content=admin.get('/api/backup/excel').content
        assert admin.post('/api/backup/restore',files={'file':('dates.xlsx',content)}).status_code==200
        login(admin,'admin')
        assert admin.get(f'/api/students/{sid}').json()==changed


def test_correction_changes_assignment_choices_and_draft_total(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        sid=student(admin,effective_date='2026-03-01')['id'];tid=ratio(admin)
        admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100000}})
        assert assign(admin,tid,[sid],'2026-01-01').status_code==422
        assert admin.put(f'/api/students/{sid}',json={'registered_on':'2025-12-01'}).status_code==200
        choices=admin.get(f'/api/student-assignments?teacher_id={tid}&month=2026-01').json()
        assert sid in [s['id'] for s in choices['students']]
        assert assign(admin,tid,[sid],'2026-01-01').status_code==200
        endpoint,payload=auto_payload(admin,tid,'2026-02')
        payload['status']='draft'
        assert admin.put(endpoint,json=payload).status_code==200
        initial=admin.get(endpoint).json()
        assert initial['revenue']==100000
        assert admin.put(f'/api/students/{sid}',json={'registered_on':'2026-04-01'}).status_code==200
        changed=admin.get(endpoint).json()
        assert changed['status']=='draft' and changed['revenue']==0
        assert changed['automatic']['token']!=initial['automatic']['token']
        choices=admin.get(f'/api/student-assignments?teacher_id={tid}&month=2026-02').json()
        assert sid not in [s['id'] for s in choices['students']]
        # Old initial history must not bypass a corrected later registration.
        other=ratio(admin,'other')
        assert assign(admin,other,[sid],'2026-03-01').status_code==422


def test_registration_migration_and_legacy_excel(tmp_path):
    application=create_app(tmp_path)
    with TestClient(application) as admin:
        setup_admin(admin);sid=student(admin,effective_date='2026-03-01')['id']
        content=admin.get('/api/backup/excel').content
        wb=load_workbook(io.BytesIO(content))
        del wb['학생등록일'];del wb['학생등록일정정이력']
        for row in wb['설정']:
            if row[0].value=='format_version':row[1].value='16'
        out=io.BytesIO();wb.save(out);wb.close()
        assert admin.post('/api/backup/restore',files={'file':('old.xlsx',out.getvalue())}).status_code==200
        login(admin,'admin')
        assert admin.get(f'/api/students/{sid}').json()['registered_on']=='2026-03-01'
    # Simulate the pre-feature schema in this disposable test database.
    with sqlite3.connect(tmp_path/'academy_payroll.sqlite3') as db:
        old=db.execute('SELECT * FROM students').fetchall()
        history=db.execute('SELECT * FROM student_history').fetchall()
        db.execute('DROP TABLE student_registration_corrections');db.execute('DROP TABLE student_registrations')
        db.execute('PRAGMA user_version=16')
    create_app(tmp_path);create_app(tmp_path)
    with sqlite3.connect(tmp_path/'academy_payroll.sqlite3') as db:
        assert db.execute('SELECT * FROM students').fetchall()==old
        assert db.execute('SELECT * FROM student_history').fetchall()==history
        assert db.execute('SELECT registered_on FROM student_registrations').fetchone()[0]=='2026-03-01'
        assert not db.execute('PRAGMA foreign_key_check').fetchall()
    assert len(list((tmp_path/'backups').glob('학생등록일변경전_v16_*')))==2


def test_date_correction_preserves_later_grade_history_and_rejects_bad_restore(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        sid=student(admin,effective_date='2026-03-01')['id']
        assert admin.put(f'/api/students/{sid}',json={'name':'진급 학생','grade':'M1','effective_date':'2026-08-01'}).status_code==200
        before=admin.get(f'/api/students/{sid}').json()
        assert admin.put(f'/api/students/{sid}',json={'registered_on':'2026-01-01'}).status_code==200
        changed=admin.get(f'/api/students/{sid}').json()
        assert changed['history']==before['history'] and changed['grade']=='M1'
        jan=admin.get('/api/students?as_of=2026-01-01').json()['students']
        august=admin.get('/api/students?as_of=2026-08-01').json()['students']
        assert jan[0]['grade']=='E1' and august[0]['grade']=='M1'
        for day in ('2026-02-30','bad',1234,None):
            assert admin.put(f'/api/students/{sid}',json={'registered_on':day}).status_code==422
            assert admin.get(f'/api/students/{sid}').json()==changed
        content=admin.get('/api/backup/excel').content
        wb=load_workbook(io.BytesIO(content))
        wb['학생등록일정정이력'].cell(2,4,'2025-01-01')
        out=io.BytesIO();wb.save(out);wb.close()
        assert admin.post('/api/backup/restore',files={'file':('bad.xlsx',out.getvalue())}).status_code==422
        assert admin.get(f'/api/students/{sid}').json()==changed

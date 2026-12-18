import sqlite3

from fastapi.testclient import TestClient

from app import create_app
from tests.helpers import PASSWORD, setup_admin, register
from tests.test_academy import student, assign


def test_teacher_update_without_id_preserves_credentials_and_relations(tmp_path):
    application=create_app(tmp_path)
    with TestClient(application) as admin,TestClient(application) as teacher:
        setup_admin(admin)
        tid=register(admin,pay_type='ratio',teacher_share_bps=6000,default_deduction=10000,
                     phone='000-111',bank_name='은행',account_number='000-222',account_holder='예금주').json()['teacher']['id']
        sid=student(admin)['id']
        assert assign(admin,tid,[sid]).status_code==200
        assert teacher.post('/api/auth/login',json={'teacher_id':tid,'password':PASSWORD}).status_code==200
        assert teacher.put(f'/api/teachers/{tid}/records/2026-08-01',json={'start_time':'15:00','end_time':'17:00'}).status_code==200
        db_path=tmp_path/'academy_payroll.sqlite3'
        with sqlite3.connect(db_path) as db:
            before={table:db.execute('SELECT * FROM '+table).fetchall() for table in ('teachers','contracts','teacher_students','work_records')}
        payload=dict(name='김 선생',phone='000-111',bank_name='은행',account_number='000-222',account_holder='예금주',
                     role='teacher',pay_type='ratio',teacher_share_bps=6000,default_deduction=10000,effective_date='2026-01-01')
        assert 'login_id' not in payload
        response=admin.put(f'/api/teachers/{tid}',json=payload)
        assert response.status_code==200,response.text
        with sqlite3.connect(db_path) as db:
            for table,rows in before.items():assert db.execute('SELECT * FROM '+table).fetchall()==rows
        # Updating profile fields without a new PIN keeps the original session and PIN.
        assert teacher.get(f'/api/teachers/{tid}/months/2026-08').status_code==200
        assert teacher.post('/api/auth/login',json={'teacher_id':tid,'password':PASSWORD}).status_code==200
        assert admin.post('/api/teachers',json={'name':'새 일반 강사','password':PASSWORD}).status_code==200
        assert admin.post('/api/teachers',json={'name':'새 원장','role':'director','password':PASSWORD}).status_code==422
        assert admin.post('/api/auth/login',json={'login_id':'admin','password':PASSWORD}).status_code==200


def test_frontend_assets_revalidate_and_versioned_script(tmp_path):
    with TestClient(create_app(tmp_path)) as client:
        root=client.get('/')
        assert root.headers['cache-control']=='no-cache'
        assert '/static/app.js?v=teacher-pin-only-2' in root.text
        response=client.get('/static/app.js?v=teacher-pin-only-2')
        assert response.status_code==200 and response.headers['cache-control']=='no-cache'
        assert 'directorLoginField' in response.text
        assert client.get('/static/styles.css').headers['cache-control']=='no-cache'
        assert client.get('/api/bootstrap').headers['cache-control']=='no-store'

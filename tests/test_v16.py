import io
import sqlite3

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import create_app
from tests.helpers import setup_admin, PASSWORD


def test_no_id_duplicates_auth_edit_and_restore(tmp_path):
    application=create_app(tmp_path)
    with TestClient(application) as admin, TestClient(application) as teacher:
        setup_admin(admin)
        ids=[]
        for pin in ('0123','9876'):
            response=admin.post('/api/teachers',json={'name':'동명','password':pin})
            assert response.status_code==200,response.text
            ids.append(response.json()['teacher']['id'])
        people=[t for t in teacher.get('/api/bootstrap').json()['teachers'] if t['role']=='teacher']
        assert len({t['display_name'] for t in people})==2
        assert all(t['login_id'] is None and t['credentials_set'] and 'account_key' not in t for t in people)
        for tid,pin in zip(ids,('0123','9876')):
            assert teacher.post('/api/auth/login',json={'teacher_id':tid,'password':pin}).status_code==200
        assert teacher.post('/api/auth/login',json={'teacher_id':ids[0],'password':'9876'}).status_code==401
        assert admin.put(f'/api/teachers/{ids[0]}',json={'name':'새 이름'}).status_code==200
        assert admin.patch(f'/api/teachers/{ids[1]}/status?active=false').status_code==200
        assert teacher.post('/api/auth/login',json={'teacher_id':ids[1],'password':'9876'}).status_code==401
        content=admin.get('/api/backup/excel').content
        assert admin.post('/api/backup/restore',files={'file':('v16.xlsx',content)}).status_code==200
        assert teacher.post('/api/auth/login',json={'teacher_id':ids[0],'password':PASSWORD}).status_code==200
        assert admin.post('/api/auth/login',json={'login_id':'admin','password':PASSWORD}).status_code==200
        # Same numeric ID and name from a different DB must never inherit a PIN.
        wb=load_workbook(io.BytesIO(content));ws=wb['선생님정보']
        headers=[c.value for c in ws[1]]
        ws.cell(3,headers.index('account_key')+1,'a'*32)
        changed=io.BytesIO();wb.save(changed);wb.close()
        assert admin.post('/api/backup/restore',files={'file':('foreign.xlsx',changed.getvalue())}).status_code==200
        assert teacher.post('/api/auth/login',json={'teacher_id':ids[0],'password':PASSWORD}).status_code==401


def test_v15_migration_preserves_every_related_value(tmp_path):
    from tests.test_v14_compatibility import make_v13
    from payroll_v14 import migrate_v14
    from academy_v15 import migrate_v15
    db_path=make_v13(tmp_path)
    with sqlite3.connect(db_path) as db:
        db.row_factory=sqlite3.Row
        migrate_v14(db,tmp_path/'backups');migrate_v15(db,tmp_path/'backups')
        tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        columns={t:[r[1] for r in db.execute(f'PRAGMA table_info({t})')] for t in tables}
        before={t:[tuple(r) for r in db.execute(f'SELECT * FROM {t}')] for t in tables}
    create_app(tmp_path);create_app(tmp_path)
    with sqlite3.connect(db_path) as db:
        for table in tables:
            expected=before[table]
            if table=='teachers':
                expected=[tuple(None if columns[table][i]=='login_id' and row[columns[table].index('role')]=='teacher' else v for i,v in enumerate(row)) for row in expected]
            assert db.execute(f"SELECT {','.join(columns[table])} FROM {table}").fetchall()==expected
        assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert db.execute('PRAGMA user_version').fetchone()[0]==17
    assert len(list((tmp_path/'backups').glob('마이그레이션전_v15_*')))==1


def test_local_reset_targets_teacher_number(tmp_path):
    from reset_pin import reset_pin
    application=create_app(tmp_path)
    with TestClient(application) as admin, TestClient(application) as teacher:
        setup_admin(admin)
        tid=admin.post('/api/teachers',json={'name':'강사','password':PASSWORD}).json()['teacher']['id']
        reset_pin(tmp_path/'academy_payroll.sqlite3','admin',PASSWORD,None,'9876',teacher_id=tid)
        assert teacher.post('/api/auth/login',json={'teacher_id':tid,'password':'9876'}).status_code==200
        assert teacher.post('/api/auth/login',json={'teacher_id':tid,'password':PASSWORD}).status_code==401

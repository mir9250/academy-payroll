import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from app import create_app
from tests.helpers import setup_admin, register, login


@pytest.fixture
def academy(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        yield admin


def student(admin,**fields):
    result=admin.post('/api/students',json={'name':'가상 학생','grade':'E1','effective_date':'2026-01-01',**fields})
    assert result.status_code==200,result.text
    return result.json()['student']


def ratio(admin, login_id='ratio', **fields):
    return register(admin,login_id=login_id,pay_type='ratio',teacher_share_bps=6000,default_deduction=0,**fields).json()['teacher']['id']


def assign(admin,tid,ids,day='2026-01-01'):
    return admin.put(f'/api/teachers/{tid}/students',json={'student_ids':ids,'effective_date':day})


def auto_payload(admin,tid,month='2026-08',**fields):
    endpoint=f'/api/teachers/{tid}/settlements/{month}'
    current=admin.get(endpoint).json()
    return endpoint,dict(revenue_mode='auto',students_token=current['automatic']['token'],revenue=current['automatic']['total'],base_deduction=0,teacher_share_bps=6000,tax_amount=0,status='completed',expected_revision=current['revision'],**fields)


def test_student_minimal_names_grades_filters_and_history(academy):
    admin=academy
    a=student(admin)
    b=student(admin,grade='H3',phone='000-0123',school='가상 학교',notes='가상 비고')
    assert a['id']!=b['id'] and a['phone']=='' and a['school']==''
    data=admin.get('/api/students?query=가상&grade=H3').json()
    assert len(data['grades'])==12 and len(data['students'])==1
    assert data['students'][0]['phone']=='000-0123' and data['students'][0]['tuition'] is None
    assert admin.put(f"/api/students/{a['id']}",json={'name':'수정 학생','grade':'M2','effective_date':'2026-02-01'}).status_code==200
    for active,day in [(0,'2026-03-15'),(1,'2026-04-01')]:
        assert admin.patch(f"/api/students/{a['id']}/status",json={'is_active':active,'effective_date':day}).status_code==200
    history=admin.get(f"/api/students/{a['id']}").json()['history']
    assert [r['is_active'] for r in history]==[1,1,0,1]
    assert admin.get('/api/students?as_of=2026-03-20&active=false').json()['students'][0]['id']==a['id']


@pytest.mark.parametrize('data',[{}, {'name':'','grade':'E1'}, {'name':'가상','grade':'Z1'}, {'name':'가상','grade':[]}, {'name':'가상','grade':'E1','phone':123}, {'name':'가상','grade':'E1','is_active':True}])
def test_invalid_student_rejected(academy,data):
    assert academy.post('/api/students',json=data).status_code==422


def test_tuition_all_grades_zero_unset_and_history(academy):
    admin=academy
    grades=admin.get('/api/tuition?month=2026-08').json()['grades']
    assert len(grades)==12
    rates={grade:(0 if grade=='E1' else 100000) for grade in grades}
    assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':rates}).status_code==200
    assert admin.put('/api/tuition',json={'effective_month':'2026-09','rates':{'E1':200000,'M1':None}}).status_code==200
    august={r['grade']:r['amount'] for r in admin.get('/api/tuition?month=2026-08').json()['rates']}
    september={r['grade']:r['amount'] for r in admin.get('/api/tuition?month=2026-09').json()['rates']}
    assert august['E1']==0 and september['E1']==200000 and september['M1'] is None
    assert len(admin.get('/api/tuition?month=2026-09').json()['history'])==14


@pytest.mark.parametrize('amount',[-1,1.5,True,'100',1000000000001])
def test_invalid_tuition_rejected(academy,amount):
    assert academy.put('/api/tuition',json={'effective_month':'2026-08','rates':{'E1':amount}}).status_code==422


def test_assignment_conflicts_inactive_and_history(academy):
    admin=academy
    sid=student(admin)['id']; a=ratio(admin); b=ratio(admin,'ratio2')
    assert assign(admin,a,[sid]).status_code==200
    assert assign(admin,a,[sid,sid]).status_code==422
    assert assign(admin,b,[sid]).status_code==409
    assert assign(admin,a,[],'2026-09-01').status_code==200
    assert assign(admin,b,[sid],'2026-09-01').status_code==200
    before=admin.get(f'/api/student-assignments?month=2026-08&teacher_id={a}').json()
    after=admin.get(f'/api/student-assignments?month=2026-09&teacher_id={b}').json()
    assert before['selected_ids']==[sid] and after['selected_ids']==[sid]
    assert admin.patch(f'/api/students/{sid}/status',json={'is_active':0,'effective_date':'2026-10-01'}).status_code==200
    assert admin.get('/api/student-assignments?month=2026-10').json()['students']==[]
    assert assign(admin,a,[sid],'2026-11-01').status_code==422
    assert admin.get(f'/api/student-assignments?month=2026-10&teacher_id={b}').json()['selected_ids']==[sid]


def test_teacher_create_assignment_atomic_and_ratio_only(academy):
    admin=academy
    sid=student(admin)['id']
    tid=ratio(admin,student_ids=[sid],assignment_month='2026-01')
    assert admin.get(f'/api/student-assignments?month=2026-08&teacher_id={tid}').json()['selected_ids']==[sid]
    count=len(admin.get('/api/bootstrap').json()['teachers'])
    response=admin.post('/api/teachers',json={'name':'충돌 강사','login_id':'conflict','password':'0123','pay_type':'ratio','teacher_share_bps':5000,'effective_date':'2026-01-01','student_ids':[sid],'assignment_month':'2026-01'})
    assert response.status_code==409
    assert len(admin.get('/api/bootstrap').json()['teachers'])==count
    fixed=register(admin,login_id='fixed').json()['teacher']['id']
    assert assign(admin,fixed,[sid]).status_code==422


def test_auto_calculation_snapshot_and_manual_compatibility(academy):
    admin=academy
    a=student(admin)['id']; b=student(admin,name='가상 2',grade='M1')['id']; tid=ratio(admin)
    assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100001,'M1':200000}}).status_code==200
    assert assign(admin,tid,[a,b]).status_code==200
    endpoint,payload=auto_payload(admin,tid)
    payload.update(tax_amount=123,base_deduction=10000)
    assert payload['revenue']==300001
    response=admin.put(endpoint,json=payload)
    assert response.status_code==200,response.text
    data=response.json()['settlement']
    assert data['net']==173877 and len(data['student_snapshot'])==2 and data['confirmed_at']
    snapshot=data['student_snapshot']
    assert admin.put(f'/api/students/{a}',json={'name':'나중 이름','grade':'H3','effective_date':'2026-09-01'}).status_code==200
    assert admin.put('/api/tuition',json={'effective_month':'2026-09','rates':{'E1':999999,'H3':500000}}).status_code==200
    assert assign(admin,tid,[],'2026-09-01').status_code==200
    unchanged=admin.get(endpoint).json()
    assert unchanged['net']==173877 and unchanged['student_snapshot']==snapshot
    manual=f'/api/teachers/{tid}/settlements/2026-10'
    raw=dict(revenue=500000,base_deduction=0,teacher_share_bps=6000,tax_amount=0,status='completed',expected_revision=0)
    assert admin.put(manual,json={**raw,'revenue_mode':'manual','manual_reason':''}).status_code==422
    assert admin.put(manual,json={**raw,'revenue_mode':'manual','manual_reason':'가상 예외 정산'}).status_code==200
    legacy=f'/api/teachers/{tid}/settlements/2026-11'
    assert admin.put(legacy,json=raw).status_code==200
    assert admin.get(legacy).json()['student_snapshot']==[]


def test_missing_fee_zero_and_stale_student_token(academy):
    admin=academy
    sid=student(admin)['id']; tid=ratio(admin)
    assert assign(admin,tid,[sid]).status_code==200
    endpoint,payload=auto_payload(admin,tid)
    assert payload['revenue'] is None
    assert admin.put(endpoint,json=payload).status_code==422
    assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':0}}).status_code==200
    assert admin.put(endpoint,json=payload).status_code==409
    endpoint,payload=auto_payload(admin,tid)
    assert payload['revenue']==0
    assert admin.put(endpoint,json=payload).json()['settlement']['net']==0


def test_midmonth_move_withdrawal_and_grade_change_block_auto(academy):
    admin=academy
    sid=student(admin)['id']; a=ratio(admin); b=ratio(admin,'other')
    assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100000,'E2':200000}}).status_code==200
    assert assign(admin,a,[sid]).status_code==200
    assert assign(admin,a,[],'2026-08-15').status_code==200
    assert assign(admin,b,[sid],'2026-08-15').status_code==200
    for tid in (a,b):
        endpoint,payload=auto_payload(admin,tid)
        assert payload['revenue']==0
        assert admin.put(endpoint,json=payload).status_code==422
    assert admin.patch(f'/api/students/{sid}/status',json={'is_active':0,'effective_date':'2026-09-15'}).status_code==200
    endpoint,payload=auto_payload(admin,b,'2026-09')
    assert payload['revenue']==100000 and admin.put(endpoint,json=payload).status_code==422
    assert admin.get(f'/api/teachers/{b}/settlements/2026-10').json()['automatic']['total']==0


def test_student_data_director_only_no_salary_or_bootstrap_leak(tmp_path):
    app=create_app(tmp_path)
    with TestClient(app) as admin, TestClient(app) as teacher, TestClient(app) as anonymous:
        setup_admin(admin)
        sid=student(admin,name='학생 전용 비밀 이름',phone='000-012345',school='전용 학교')['id']
        tid=ratio(admin)
        assert assign(admin,tid,[sid]).status_code==200
        login(teacher,'ratio')
        for client,status in ((teacher,403),(anonymous,401)):
            for method,path in [('get','/api/students'),('get',f'/api/students/{sid}'),('post','/api/students'),('get','/api/tuition?month=2026-08'),('put','/api/tuition'),('get',f'/api/student-assignments?month=2026-08&teacher_id={tid}'),('put',f'/api/teachers/{tid}/students')]:
                assert getattr(client,method)(path).status_code==status
        content=teacher.get('/api/bootstrap').text+teacher.get(f'/api/teachers/{tid}/months/2026-08').text+anonymous.get('/api/bootstrap').text
        for secret in ('학생 전용 비밀 이름','000-012345','전용 학교','student_ids','student_snapshot'):
            assert secret not in content


def test_historical_grade_fee_and_midmonth_grade_review(academy):
    admin=academy
    sid=student(admin)['id'];tid=ratio(admin)
    assert assign(admin,tid,[sid]).status_code==200
    assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100000,'M1':300000}}).status_code==200
    assert admin.put(f'/api/students/{sid}',json={'name':'가상 새 이름','grade':'M1','effective_date':'2026-08-15'}).status_code==200
    assert admin.get(f'/api/teachers/{tid}/settlements/2026-07').json()['automatic']['total']==100000
    assert admin.get(f'/api/teachers/{tid}/settlements/2026-08').json()['automatic']['total']==100000
    september=admin.get(f'/api/teachers/{tid}/settlements/2026-09').json()['automatic']
    assert september['total']==300000 and september['students'][0]['name']=='가상 새 이름'


@pytest.mark.parametrize('ids',[[True],[1.1],['1'],[{}]])
def test_strict_assignment_ids_reject_invalid_types(academy,ids):
    admin=academy
    tid=ratio(admin)
    assert assign(admin,tid,ids).status_code==422
    result=admin.post('/api/teachers',json={'name':'가상 검증','login_id':'invalid-ids','password':'0123','pay_type':'ratio','teacher_share_bps':5000,'effective_date':'2026-01-01','student_ids':ids,'assignment_month':'2026-01'})
    assert result.status_code==422


def test_student_logging_omits_private_fields(tmp_path,caplog):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        target=tmp_path/'backups'/'급여관리_최신.xlsx'
        target.unlink();target.mkdir()
        result=admin.post('/api/students',json={'name':'가상 로그 학생','grade':'E1','phone':'000-987654321','school':'로그 제외 학교','notes':'로그 제외 비고'})
        assert result.status_code==200 and not result.json()['backup']['ok']
        assert 'Automatic backup failed' in caplog.text
        for secret in ('000-987654321','로그 제외 학교','로그 제외 비고'):
            assert secret not in caplog.text and secret not in result.json()['backup']['message']


def test_name_change_in_month_updates_preview_but_not_confirmed_roster(academy):
    admin=academy
    sid=student(admin,name='확정 당시 가상 이름')['id'];tid=ratio(admin)
    assert assign(admin,tid,[sid]).status_code==200
    assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100000}}).status_code==200
    endpoint,payload=auto_payload(admin,tid)
    assert admin.put(endpoint,json=payload).status_code==200
    assert admin.put(f'/api/students/{sid}',json={'name':'변경된 가상 이름','grade':'E1','effective_date':'2026-08-15'}).status_code==200
    data=admin.get(endpoint).json()
    assert data['student_snapshot'][0]['name']=='확정 당시 가상 이름'
    assert data['automatic']['students'][0]['name']=='변경된 가상 이름'
    assert not data['automatic']['warnings']
    assert data['history'][0]['students'][0]['name']=='확정 당시 가상 이름'

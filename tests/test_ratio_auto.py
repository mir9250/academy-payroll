import io
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import create_app
from ratio_payroll import business_tax, POLICY
from tests.helpers import setup_admin, login, register
from tests.test_academy import student, ratio, assign


def current(admin,tid,month='2026-08'):
    endpoint=f'/api/teachers/{tid}/settlements/{month}'
    data=admin.get(endpoint).json()
    return endpoint,data,dict(calculation_policy=POLICY,calculation_token=data['calculation_token'],expected_revision=data['revision'],status='completed')


def fixture_data(admin,day='2026-01-01',fee=1000001,**contract):
    sid=student(admin,effective_date=day)['id']
    tid=register(admin,**{'pay_type':'ratio','teacher_share_bps':6000,'default_deduction':0,**contract}).json()['teacher']['id']
    assert admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':fee}}).status_code==200
    assert assign(admin,tid,[sid],day).status_code==200
    return sid,tid


@pytest.mark.parametrize('gross,income,local',[(0,0,0),(1,0,0),(333,0,0),(334,10,0),(10000,300,30),(33333,990,90),(33334,1000,100),(600001,18000,1800),(999999,29990,2990),(1000000000000,30000000000,3000000000)])
def test_tax_rounding_and_no_small_income_exemption(gross,income,local):
    assert business_tax(gross)=={'income_tax':income,'local_tax':local,'total':income+local}


def test_automatic_defaults_snapshot_and_backup(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin)
        sid,tid=fixture_data(admin,default_deduction=10000,teacher_share_bps=6000)
        endpoint,data,payload=current(admin,tid)
        assert data['revenue']==1000001 and data['base_deduction']==10000 and data['teacher_share_bps']==6000
        assert data['calculation']['distributable']==990001
        assert data['calculation']['gross']==594000 and data['calculation']['academy_amount']==396001
        assert data['tax_amount']==19600 and data['calculation']['net']==574400
        # Automatic requests ignore browser-supplied money.
        response=admin.put(endpoint,json={**payload,'revenue':1,'base_deduction':0,'teacher_share_bps':0,'tax_amount':0})
        assert response.status_code==200,response.text
        data=response.json()['settlement']
        assert data['calculation']['net']==574400
        saved=data.copy()
        content=admin.get('/api/backup/excel').content
        assert admin.post('/api/backup/restore',files={'file':('auto.xlsx',content)}).status_code==200
        login(admin,'admin')
        assert admin.get(endpoint).json()['history']==saved['history']
        with sqlite3.connect(tmp_path/'academy_payroll.sqlite3') as db:
            before={t:db.execute('SELECT * FROM '+t).fetchall() for t in ('ratio_settlements','ratio_settlement_history','settlement_students')}
        # Later fee and student changes must not rewrite completed money or audit rows.
        assert admin.put('/api/tuition',json={'effective_month':'2026-08','rates':{'E1':2000000}}).status_code==200
        assert admin.put(f'/api/students/{sid}',json={'registered_on':'2026-09-01'}).status_code==200
        after=admin.get(endpoint).json()
        assert after['calculation']==saved['calculation'] and after['student_snapshot']==saved['student_snapshot']
        with sqlite3.connect(tmp_path/'academy_payroll.sqlite3') as db:
            assert all(db.execute('SELECT * FROM '+t).fetchall()==rows for t,rows in before.items())


def test_draft_reloads_fee_contract_assignment_and_stale_token(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin);sid,tid=fixture_data(admin,fee=100000,default_deduction=1000,teacher_share_bps=5000)
        endpoint,data,payload=current(admin,tid)
        assert admin.put(endpoint,json={**payload,'status':'draft'}).status_code==200
        _,before,stale=current(admin,tid)
        assert admin.put('/api/tuition',json={'effective_month':'2026-08','rates':{'E1':200000}}).status_code==200
        assert admin.put(endpoint,json=stale).status_code==409
        assert admin.put(f'/api/teachers/{tid}',json={'name':'비율','pay_type':'ratio','teacher_share_bps':7000,'default_deduction':20000,'effective_date':'2026-08-01'}).status_code==200
        _,data,payload=current(admin,tid)
        assert data['base_deduction']==20000 and data['teacher_share_bps']==7000 and data['calculation']['gross']==126000
        salary=admin.get(f'/api/teachers/{tid}/months/2026-08').json()['salary']
        assert salary['gross']==126000 and salary['withholding']==4150
        assert assign(admin,tid,[],'2026-08-01').status_code==200
        assert admin.put(endpoint,json=payload).status_code==409
        _,data,payload=current(admin,tid)
        assert data['revenue']==0 and data['calculation']['errors']


def test_midmonth_registration_and_withdrawal_show_total_but_require_review(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin);sid,tid=fixture_data(admin,day='2026-08-15',fee=100000)
        endpoint,data,payload=current(admin,tid)
        assert data['automatic']['total']==100000 and data['automatic']['warnings'] and not data['automatic']['errors']
        assert admin.put(endpoint,json=payload).status_code==422
        assert admin.put(endpoint,json={**payload,'review_confirmed':True}).status_code==200
        assert admin.patch(f'/api/students/{sid}/status',json={'is_active':0,'effective_date':'2026-09-15'}).status_code==200
        endpoint,data,payload=current(admin,tid,'2026-09')
        assert data['revenue']==100000
        assert admin.put(endpoint,json={**payload,'review_confirmed':True}).status_code==200
        content=admin.get('/api/backup/excel').content
        assert admin.post('/api/backup/restore',files={'file':('reviewed.xlsx',content)}).status_code==200


def test_shared_month_allocation_prevents_duplicate_revenue_and_survives_restore(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin);sid,a=fixture_data(admin,fee=100000);b=ratio(admin,'second')
        assert assign(admin,a,[],'2026-08-15').status_code==200
        assert assign(admin,b,[sid],'2026-08-15').status_code==200
        ea,da,pa=current(admin,a);eb,db,pb=current(admin,b)
        assert da['revenue']==db['revenue']==0
        assert admin.put(ea,json={**pa,'review_confirmed':True}).status_code==422
        adjust=dict(adjusted=True,adjustment_reason='이동 월 합의 배분',review_confirmed=True)
        assert admin.put(ea,json={**pa,**adjust,'student_amounts':{str(sid):60000}}).status_code==200
        assert admin.put(eb,json={**pb,**adjust,'student_amounts':{str(sid):50000}}).status_code==409
        eb,db,pb=current(admin,b)
        assert db['allocation_remaining'][str(sid)]==40000
        assert admin.put(eb,json={**pb,**adjust,'student_amounts':{str(sid):50000}}).status_code==422
        assert admin.put(eb,json={**pb,**adjust,'student_amounts':{str(sid):40000}}).status_code==200
        assert admin.get(ea).json()['revenue']+admin.get(eb).json()['revenue']==100000
        content=admin.get('/api/backup/excel').content
        assert admin.post('/api/backup/restore',files={'file':('split.xlsx',content)}).status_code==200
        login(admin,'admin')
        assert admin.get(ea).json()['student_amounts']=={str(sid):60000}


def test_adjustment_tax_recalculation_validation_and_tampered_backup(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin);_,tid=fixture_data(admin,fee=100000)
        endpoint,data,payload=current(admin,tid)
        adjusted={**payload,'adjusted':True,'revenue':120000,'base_deduction':20000,'teacher_share_bps':5000}
        assert admin.put(endpoint,json=adjusted).status_code==422
        adjusted['adjustment_reason']='할인 정정'
        response=admin.put(endpoint,json=adjusted)
        assert response.status_code==200,response.text
        assert response.json()['settlement']['tax_amount']==1650
        content=admin.get('/api/backup/excel').content
        wb=load_workbook(io.BytesIO(content));ws=wb['정산변경이력']
        headers=[c.value for c in ws[1]];cell=ws.cell(2,headers.index('snapshot')+1)
        snap=json.loads(cell.value);snap['tax_breakdown']['income_tax']=1;cell.value=json.dumps(snap)
        out=io.BytesIO();wb.save(out);wb.close()
        assert admin.post('/api/backup/restore',files={'file':('bad.xlsx',out.getvalue())}).status_code==422
        endpoint,data,payload=current(admin,tid)
        assert admin.put(endpoint,json={**payload,'adjusted':True,'adjustment_reason':'세액 조정','tax_amount':123,'confirm_revision':True}).status_code==200
        assert admin.get(endpoint).json()['tax_amount']==123


def test_missing_fee_and_overlapping_assignment_block_even_adjustment(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin);sid,tid=fixture_data(admin,fee=None)
        endpoint,data,payload=current(admin,tid)
        assert data['revenue'] is None and data['automatic']['errors']
        assert admin.put(endpoint,json={**payload,'adjusted':True,'adjustment_reason':'예외','revenue':100000}).status_code==422
        admin.put('/api/tuition',json={'effective_month':'2026-01','rates':{'E1':100000}})
        other=ratio(admin,'overlap')
        with sqlite3.connect(tmp_path/'academy_payroll.sqlite3') as db:
            db.execute("INSERT INTO teacher_students(teacher_id,student_id,start_date,created_at) VALUES (?,?,'2026-01-01','2026-01-01')",(other,sid))
        endpoint,data,payload=current(admin,tid)
        assert data['automatic']['errors'] and data['revenue'] is None
        assert admin.put(endpoint,json={**payload,'review_confirmed':True}).status_code==422


def test_shared_draft_reserves_amount_and_zero_full_percent(tmp_path):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin);sid,a=fixture_data(admin,fee=100001);b=ratio(admin,'second')
        assign(admin,a,[],'2026-08-15');assign(admin,b,[sid],'2026-08-15')
        ea,da,pa=current(admin,a);eb,db,pb=current(admin,b)
        adjust=dict(adjusted=True,adjustment_reason='합의 배분',review_confirmed=True)
        assert admin.put(ea,json={**pa,**adjust,'status':'draft','student_amounts':{str(sid):100001},'teacher_share_bps':0}).status_code==200
        eb,db,pb=current(admin,b)
        assert db['allocation_remaining'][str(sid)]==0
        assert admin.put(eb,json={**pb,**adjust,'student_amounts':{str(sid):1}}).status_code==422
        assert admin.put(eb,json={**pb,**adjust,'student_amounts':{str(sid):0}}).status_code==200
        ea,da,pa=current(admin,a)
        assert admin.put(ea,json={**pa,**adjust,'student_amounts':{str(sid):100001},'teacher_share_bps':10000}).status_code==200
        data=admin.get(ea).json()
        assert data['calculation']['gross']==100001 and data['calculation']['academy_amount']==0 and data['tax_amount']==3300


@pytest.mark.parametrize('deduction,valid,expected',[(None,True,58020),(0,True,58020),(100001,False,None)])
def test_optional_zero_and_excess_contract_deduction(tmp_path,deduction,valid,expected):
    with TestClient(create_app(tmp_path)) as admin:
        setup_admin(admin);_,tid=fixture_data(admin,fee=100000,default_deduction=deduction)
        endpoint,data,payload=current(admin,tid)
        assert data['base_deduction']==(deduction or 0)
        assert data['net']==expected
        assert admin.put(endpoint,json=payload).status_code==(200 if valid else 422)

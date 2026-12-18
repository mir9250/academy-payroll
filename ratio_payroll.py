"""Automatic business-income ratio payroll; legacy snapshots remain authoritative."""
import hashlib
import json

from fastapi import HTTPException
from payroll_v14 import (allocation, integer, month_contract, save_settlement as save_v14,
                         calculate_salary as legacy_salary)
from academy_v15 import (automatic_total, settlement_view as legacy_view,
                         save_settlement as legacy_save, ROSTER_COLUMNS)

POLICY = 'business_330_v1'


def business_tax(gross):
    if gross is None:
        return dict(income_tax=None, local_tax=None, total=None)
    integer(gross, '강사 세전 급여', nullable=False)
    income = gross * 3 // 1000 * 10
    local = income // 100 * 10
    return dict(income_tax=income, local_tax=local, total=income+local)


def calculate(values, tax_override=None):
    result=allocation(dict(values,tax_amount=0))
    tax=business_tax(result['gross'])
    amount=tax['total'] if tax_override is None else integer(tax_override,'조정 세액',nullable=False)
    result=allocation(dict(values,tax_amount=amount))
    result['errors']=[e.replace('총원비·기본공제액·강사 비율·실제 세액을 모두 입력해 주세요. 0원도 직접 입력합니다.','총원비·기본공제액·강사 비율을 확인해 주세요.') for e in result['errors']]
    return result,amount,tax


def snapshot_metadata(data):
    return json.loads(data['history'][0]['snapshot']) if data['history'] else {}


def allocation_usage(conn,tid,month,sid):
    """Reserve each other teacher's latest saved student allocation, including drafts."""
    used=0
    for row in conn.execute('SELECT teacher_id,revision FROM ratio_settlements WHERE teacher_id!=? AND month=?',(tid,month)):
        history=conn.execute('SELECT snapshot FROM ratio_settlement_history WHERE teacher_id=? AND month=? AND revision=?',(row['teacher_id'],month,row['revision'])).fetchone()
        snap=json.loads(history['snapshot'])
        if snap.get('calculation_policy')==POLICY and snap.get('adjusted'):
            used+=snap.get('student_amounts',{}).get(str(sid),0)
        else:
            roster=conn.execute('SELECT tuition FROM settlement_students WHERE teacher_id=? AND month=? AND revision=? AND student_id=? AND included=1',(row['teacher_id'],month,row['revision'],sid)).fetchone()
            if roster:used+=roster['tuition'] or 0
    return used


def settlement_view(conn,tid,month):
    data=legacy_view(conn,tid,month)
    meta=snapshot_metadata(data)
    contract,_,_=month_contract(conn,tid,month)
    data['calculation_policy']=meta.get('calculation_policy') if data['status']=='completed' else POLICY
    data['tax_overridden']=meta.get('tax_overridden',data['status']=='completed' and data['revenue_mode']=='manual')
    data['adjusted']=bool(meta.get('calculation_policy')==POLICY and meta.get('adjusted'))
    data['student_amounts']=meta.get('student_amounts',{}) if data['adjusted'] else {}
    auto=data['automatic']
    data['allocation_remaining']={str(sid):max(0,next(s['tuition'] or 0 for s in auto['students'] if s['student_id']==sid)-allocation_usage(conn,tid,month,sid)) for sid in auto['shared_students']}
    defaults=dict(contract_id=contract['id'],base_deduction=contract['default_deduction'] or 0,teacher_share_bps=contract['teacher_share_bps'])
    data['contract_defaults']=defaults
    data['calculation_token']=hashlib.sha256(json.dumps([auto['token'],defaults,data['allocation_remaining'],data['review_reasons']],sort_keys=True).encode()).hexdigest()
    data['review_required']=bool(auto['warnings'] or data['review_reasons'])
    if data['status']!='completed':
        if not data['adjusted']:
            data.update(defaults,revenue=auto['total'],revenue_mode='auto',manual_reason='')
            data['calculation'],data['tax_amount'],data['tax_breakdown']=calculate(data)
        else:
            # Manual exception amounts stay visible; current student data still requires review.
            data['tax_breakdown']=meta.get('tax_breakdown')
            data['calculation']=allocation(data)
    else:
        data['tax_breakdown']=meta.get('tax_breakdown')
    if data['status']!='completed':
        data.update({key:data['calculation'][key] for key in ('distributable','gross','academy_amount','net')})
    data['blocking_errors']=list(auto['errors'])+list(data['calculation']['errors']) if data['status']!='completed' else []
    return data


def save_settlement(conn,tid,month,payload,actor_id):
    # Compatibility with older clients that send the original numeric form.
    # The current UI always specifies calculation_policy and uses the server calculation.
    if 'calculation_policy' not in payload and any(k in payload for k in ('revenue','tax_amount','revenue_mode')):
        legacy_auto=automatic_total(conn,tid,month)
        if legacy_auto['errors']:
            raise HTTPException(422,' · '.join(legacy_auto['errors']))
        if legacy_auto['shared_students']:
            raise HTTPException(422,'월중 강사 이동 학생은 정산 조정에서 학생별 배분액을 지정해 주세요.')
        return legacy_save(conn,tid,month,payload,actor_id)
    if payload.get('calculation_policy',POLICY)!=POLICY:
        raise HTTPException(422,'지원하지 않는 정산 계산 방식입니다.')
    current=settlement_view(conn,tid,month)
    if payload.get('calculation_token')!=current['calculation_token']:
        raise HTTPException(409,'학생·학원비·계약 또는 다른 강사의 배분액이 변경되었습니다. 새로고침 후 확인해 주세요.')
    auto=current['automatic']
    if auto['errors']:
        raise HTTPException(422,' · '.join(auto['errors']))
    adjusted=payload.get('adjusted',False)
    if type(adjusted) is not bool:
        raise HTTPException(422,'정산 조정 여부가 올바르지 않습니다.')
    if auto['shared_students'] and not adjusted:
        raise HTTPException(422,'월중 강사 이동 학생의 배분액을 정산 조정에서 지정해 주세요.')
    reason=payload.get('adjustment_reason','') if adjusted else ''
    if not isinstance(reason,str) or len(reason)>500 or adjusted and not reason.strip():
        raise HTTPException(422,'정산 조정 사유를 500자 이하로 기록해 주세요.')
    copied={**payload,**current['contract_defaults'], 'revenue':auto['total']}
    amounts={}
    if adjusted:
        for key in ('revenue','base_deduction','teacher_share_bps'):
            if key in payload:copied[key]=payload[key]
        raw=payload.get('student_amounts',{})
        if not isinstance(raw,dict) or set(raw)!=set(map(str,auto['shared_students'])):
            raise HTTPException(422,'이동 학생별 배분액을 모두 지정해 주세요.')
        for key,value in raw.items():
            amounts[key]=integer(value,'학생별 배분액',nullable=False)
            if value>current['allocation_remaining'][key]:
                raise HTTPException(422,'다른 강사의 배분액과 합산한 금액이 해당 학생의 학원비를 초과합니다.')
        if amounts:
            copied['revenue']=auto['total']+sum(amounts.values())
    calc,tax,breakdown=calculate(copied,payload.get('tax_amount') if adjusted else None)
    copied['tax_amount']=tax
    confirmed=payload.get('review_confirmed') is True
    if payload.get('status')=='completed' and current['review_required'] and not confirmed:
        raise HTTPException(422,'월중 변경 및 정산 확인 사항을 검토한 뒤 확인해 주세요.')
    data=save_v14(conn,tid,month,copied,actor_id,reviewed=confirmed)
    data['contract_id']=current['contract_defaults']['contract_id']
    data.update(revenue_mode='manual' if adjusted else 'auto',manual_reason=reason.strip(),
                confirmed_at=data['updated_at'] if data['status']=='completed' else None,
                roster_count=len(auto['students']) if data['status']=='completed' else 0,
                calculation_policy=POLICY,adjusted=adjusted,student_amounts=amounts,
                review_confirmed=confirmed,tax_breakdown=breakdown,
                tax_overridden=adjusted and payload.get('tax_amount') is not None,
                source_token=current['calculation_token'])
    conn.execute('UPDATE ratio_settlements SET contract_id=?,revenue_mode=?,manual_reason=?,confirmed_at=?,roster_count=? WHERE teacher_id=? AND month=?',(data['contract_id'],data['revenue_mode'],data['manual_reason'],data['confirmed_at'],data['roster_count'],tid,month))
    if data['status']=='completed':
        for row in auto['students']:
            values=dict(row,teacher_id=tid,month=month,revision=data['revision'])
            conn.execute(f"INSERT INTO settlement_students({','.join(ROSTER_COLUMNS)}) VALUES ({','.join('?' for _ in ROSTER_COLUMNS)})",[values[k] for k in ROSTER_COLUMNS])
    conn.execute('UPDATE ratio_settlement_history SET snapshot=? WHERE teacher_id=? AND month=? AND revision=?',(json.dumps(data,ensure_ascii=False),tid,month,data['revision']))
    return data


def calculate_salary(conn,teacher,month,records):
    salary=legacy_salary(conn,teacher,month,records)
    if not salary.get('is_ratio') or salary['settlement_status']=='completed':
        return salary
    try:
        data=settlement_view(conn,teacher['id'],month)
    except HTTPException:
        return salary
    calc=data['calculation']
    salary.update(gross=calc['gross'],withholding=data['tax_amount'],net=calc['net'],teacher_share_bps=data['teacher_share_bps'],
                  needs_review=bool(data['blocking_errors'] or data['review_required'] or data['automatic']['shared_students']),
                  review_reason=' · '.join(data['blocking_errors']+data['automatic']['warnings']+data['review_reasons']))
    return salary


def validate_policy_backup(bundle,settlements,histories):
    """Validate optional new snapshot metadata without rewriting legacy histories."""
    students={r['id'] for r in bundle['students']}
    latest={(r['teacher_id'],r['month']):r['revision'] for r in settlements}
    shared_usage={}
    for history in histories:
        snap=json.loads(history['snapshot'])
        if 'calculation_policy' not in snap:
            continue
        def require(condition):
            if not condition:raise ValueError('자동 비율 정산 이력 오류')
        require(snap['calculation_policy']==POLICY)
        require(type(snap.get('adjusted')) is bool and type(snap.get('review_confirmed')) is bool and type(snap.get('tax_overridden')) is bool)
        require(snap['adjusted'] or not snap['tax_overridden'])
        require(snap.get('revenue_mode')==('manual' if snap['adjusted'] else 'auto'))
        require(isinstance(snap.get('source_token'),str) and len(snap['source_token'])==64 and all(c in '0123456789abcdef' for c in snap['source_token']))
        tax=business_tax(snap['gross'])
        require(snap.get('tax_breakdown')==tax)
        if not snap['tax_overridden']:require(snap['tax_amount']==tax['total'])
        amounts=snap.get('student_amounts')
        require(isinstance(amounts,dict) and (snap['adjusted'] or not amounts))
        for sid,amount in amounts.items():
            require(isinstance(sid,str) and sid.isascii() and sid.isdigit() and str(int(sid))==sid and int(sid) in students)
            integer(amount,'학생별 배분액',nullable=False)
            if snap['status']=='completed':
                row=next((r for r in bundle['settlement_students'] if (r['teacher_id'],r['month'],r['revision'],r['student_id'])==(snap['teacher_id'],snap['month'],snap['revision'],int(sid))),None)
                require(row is not None and row['tuition'] is not None and not row['included'] and amount<=row['tuition'])
                if latest[(snap['teacher_id'],snap['month'])]==snap['revision']:
                    shared_usage.setdefault((int(sid),snap['month']),[]).append((amount,row['tuition']))
        if amounts:
            require(snap['revenue'] is not None and sum(amounts.values())<=snap['revenue'])
    for entries in shared_usage.values():
        if sum(amount for amount,_ in entries)>max(fee for _,fee in entries):
            raise ValueError('이동 학생의 강사별 배분 합계 초과')

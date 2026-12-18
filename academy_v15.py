"""Academy administration with dated histories and immutable settlement rosters."""
import calendar
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime

from fastapi import HTTPException
from payroll_v13 import contract_on
from payroll_v14 import (SETTLEMENT_COLUMNS, integer, settlement_view as view_v14,
                         save_settlement as save_v14)

GRADES = {**{f'E{i}':f'초등학교 {i}학년' for i in range(1,7)},
          **{f'M{i}':f'중학교 {i}학년' for i in range(1,4)},
          **{f'H{i}':f'고등학교 {i}학년' for i in range(1,4)}}
STUDENT_FIELDS = ['name','grade','phone','school','notes','is_active']
STUDENT_COLUMNS = ['id']+STUDENT_FIELDS+['created_at']
STUDENT_HISTORY_COLUMNS = ['id','student_id','effective_date']+STUDENT_FIELDS+['changed_at']
TUITION_COLUMNS = ['id','grade','effective_month','amount','changed_at']
ASSIGNMENT_COLUMNS = ['id','teacher_id','student_id','start_date','end_date','created_at']
ROSTER_COLUMNS = ['teacher_id','month','revision','student_id','name','grade','tuition','rate_id','assignment_id','included','review_note']
EXTRA_SETTLEMENT_COLUMNS = ['revenue_mode','manual_reason','confirmed_at','roster_count']
V15_SETTLEMENT_COLUMNS = SETTLEMENT_COLUMNS + EXTRA_SETTLEMENT_COLUMNS
BACKUP_TABLES = [
    ('학생정보','students',STUDENT_COLUMNS),
    ('학생변경이력','student_history',STUDENT_HISTORY_COLUMNS),
    ('학년별학원비','tuition_rates',TUITION_COLUMNS),
    ('담당학생이력','teacher_students',ASSIGNMENT_COLUMNS),
    ('정산학생내역','settlement_students',ROSTER_COLUMNS),
]


def month_check(value):
    if not isinstance(value,str) or not re.fullmatch(r'(?:20\d\d|2100)-(?:0[1-9]|1[0-2])',value):
        raise HTTPException(422,'적용 연월은 2000~2100년의 YYYY-MM 형식으로 입력해 주세요.')
    return value


def day_check(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):
        raise HTTPException(422,'적용일은 YYYY-MM-DD 형식으로 입력해 주세요.')
    try:
        day=date.fromisoformat(value)
    except ValueError:
        raise HTTPException(422,'올바른 적용일을 입력해 주세요.') from None
    if not 2000<=day.year<=2100:
        raise HTTPException(422,'적용 연도는 2000~2100년으로 입력해 주세요.')
    return value


def month_days(month):
    month_check(month)
    y,m=map(int,month.split('-'))
    return month+'-01',f'{month}-{calendar.monthrange(y,m)[1]:02d}'


def now():
    return datetime.now().isoformat(timespec='microseconds')


def migrate_v15(conn, backup_dir):
    if conn.execute('PRAGMA user_version').fetchone()[0]>=15:
        return
    with closing(sqlite3.connect(backup_dir / f'마이그레이션전_v14_{datetime.now():%Y%m%d_%H%M%S_%f}.sqlite3')) as dst:
        conn.backup(dst)
    try:
        conn.execute('BEGIN IMMEDIATE')
        statements = [
            "CREATE TABLE students(id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,grade TEXT NOT NULL,phone TEXT NOT NULL DEFAULT '',school TEXT NOT NULL DEFAULT '',notes TEXT NOT NULL DEFAULT '',is_active INTEGER NOT NULL CHECK(is_active IN (0,1)),created_at TEXT NOT NULL)",
            "CREATE TABLE student_history(id INTEGER PRIMARY KEY AUTOINCREMENT,student_id INTEGER NOT NULL REFERENCES students(id),effective_date TEXT NOT NULL,name TEXT NOT NULL,grade TEXT NOT NULL,phone TEXT NOT NULL DEFAULT '',school TEXT NOT NULL DEFAULT '',notes TEXT NOT NULL DEFAULT '',is_active INTEGER NOT NULL CHECK(is_active IN (0,1)),changed_at TEXT NOT NULL)",
            'CREATE INDEX idx_student_history_date ON student_history(student_id,effective_date,id)',
            'CREATE TABLE tuition_rates(id INTEGER PRIMARY KEY AUTOINCREMENT,grade TEXT NOT NULL,effective_month TEXT NOT NULL,amount INTEGER CHECK(amount>=0),changed_at TEXT NOT NULL)',
            'CREATE INDEX idx_tuition_month ON tuition_rates(grade,effective_month,id)',
            'CREATE TABLE teacher_students(id INTEGER PRIMARY KEY AUTOINCREMENT,teacher_id INTEGER NOT NULL REFERENCES teachers(id),student_id INTEGER NOT NULL REFERENCES students(id),start_date TEXT NOT NULL,end_date TEXT CHECK(end_date>=start_date),created_at TEXT NOT NULL)',
            'CREATE INDEX idx_student_assignment ON teacher_students(student_id,start_date,end_date)',
            'CREATE TABLE settlement_students(teacher_id INTEGER NOT NULL REFERENCES teachers(id),month TEXT NOT NULL,revision INTEGER NOT NULL,student_id INTEGER NOT NULL REFERENCES students(id),name TEXT NOT NULL,grade TEXT NOT NULL,tuition INTEGER CHECK(tuition>=0),rate_id INTEGER REFERENCES tuition_rates(id),assignment_id INTEGER NOT NULL REFERENCES teacher_students(id),included INTEGER NOT NULL CHECK(included IN (0,1)),review_note TEXT NOT NULL,PRIMARY KEY(teacher_id,month,revision,student_id))',
            "ALTER TABLE ratio_settlements ADD COLUMN revenue_mode TEXT NOT NULL DEFAULT 'manual' CHECK(revenue_mode IN ('auto','manual'))",
            "ALTER TABLE ratio_settlements ADD COLUMN manual_reason TEXT NOT NULL DEFAULT 'v1.4 직접 입력 기록'",
            'ALTER TABLE ratio_settlements ADD COLUMN confirmed_at TEXT',
            'ALTER TABLE ratio_settlements ADD COLUMN roster_count INTEGER NOT NULL DEFAULT 0 CHECK(roster_count>=0)',
            "UPDATE ratio_settlements SET confirmed_at=updated_at WHERE status='completed'",
        ]
        for statement in statements:
            conn.execute(statement)
        conn.execute('PRAGMA user_version=15')
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def clean_student(payload):
    limits={'name':80,'phone':40,'school':100,'notes':1000}
    result={}
    for key,limit in limits.items():
        value=payload.get(key,'')
        if not isinstance(value,str) or len(value)>limit or key=='name' and not value.strip():
            raise HTTPException(422,'학생 이름은 필수이며 선택 정보의 입력 길이를 확인해 주세요.')
        result[key]=value.strip()
    if not isinstance(payload.get('grade'),str) or payload['grade'] not in GRADES:
        raise HTTPException(422,'지원하는 12개 학년 중 하나를 선택해 주세요.')
    result['grade']=payload['grade']
    active=payload.get('is_active',1)
    if type(active) is not int or active not in (0,1):
        raise HTTPException(422,'학생 활성화 상태를 확인해 주세요.')
    result['is_active']=active
    return result


def student_on(conn, sid, day):
    registration=conn.execute('SELECT registered_on FROM student_registrations WHERE student_id=?',(sid,)).fetchone()
    if not registration or day<registration['registered_on']:
        return None
    initial=conn.execute('SELECT * FROM student_history WHERE student_id=? ORDER BY id LIMIT 1',(sid,)).fetchone()
    row=conn.execute('SELECT * FROM student_history WHERE student_id=? AND id!=? AND effective_date<=? ORDER BY effective_date DESC,id DESC LIMIT 1',(sid,initial['id'],day)).fetchone()
    return dict(row or initial)


def get_student(conn,sid):
    row=conn.execute('SELECT * FROM students WHERE id=?',(sid,)).fetchone()
    if not row:
        raise HTTPException(404,'학생을 찾을 수 없습니다.')
    data=dict(row)
    data['registered_on']=conn.execute('SELECT registered_on FROM student_registrations WHERE student_id=?',(sid,)).fetchone()[0]
    data['registration_corrections']=[dict(r) for r in conn.execute('SELECT * FROM student_registration_corrections WHERE student_id=? ORDER BY id',(sid,))]
    data['history']=[dict(r) for r in conn.execute('SELECT * FROM student_history WHERE student_id=? ORDER BY effective_date,id',(sid,))]
    return data


def save_student(conn,payload,sid=None):
    if sid is not None and 'registered_on' in payload:
        existing=get_student(conn,sid)
        payload={**{k:existing[k] for k in STUDENT_FIELDS},**payload}
    values=clean_student(payload)
    day=day_check(payload.get('effective_date') or date.today().isoformat())
    registered_on=day_check(payload['registered_on']) if 'registered_on' in payload else None
    timestamp=now()
    if sid is None:
        columns=STUDENT_FIELDS+['created_at']
        sid=conn.execute(f"INSERT INTO students({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",[values[k] for k in STUDENT_FIELDS]+[timestamp]).lastrowid
        conn.execute('INSERT INTO student_registrations VALUES (?,?)',(sid,registered_on or day))
    else:
        current=get_student(conn,sid)
        changed=any(values[k]!=current[k] for k in STUDENT_FIELDS)
        if changed and day<current['history'][-1]['effective_date']:
            raise HTTPException(409,'마지막 학생 변경 적용일 이후 날짜를 선택해 주세요.')
        if registered_on is not None and registered_on!=current['registered_on']:
            conn.execute('UPDATE student_registrations SET registered_on=? WHERE student_id=?',(registered_on,sid))
            conn.execute('INSERT INTO student_registration_corrections(student_id,old_date,new_date,changed_at) VALUES (?,?,?,?)',(sid,current['registered_on'],registered_on,timestamp))
        if not changed:
            return get_student(conn,sid)
        conn.execute('UPDATE students SET '+','.join(k+'=?' for k in STUDENT_FIELDS)+' WHERE id=?',[values[k] for k in STUDENT_FIELDS]+[sid])
    columns=['student_id','effective_date']+STUDENT_FIELDS+['changed_at']
    conn.execute(f"INSERT INTO student_history({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",[sid,day]+[values[k] for k in STUDENT_FIELDS]+[timestamp])
    return get_student(conn,sid)


def rate_on(conn,grade,month):
    row=conn.execute('SELECT * FROM tuition_rates WHERE grade=? AND effective_month<=? ORDER BY effective_month DESC,id DESC LIMIT 1',(grade,month)).fetchone()
    return dict(row) if row else None


def tuition_view(conn,month):
    month_check(month)
    return {'month':month,'grades':GRADES,
        'rates':[{**{'grade':grade,'label':label,'amount':None,'effective_month':None},**(rate_on(conn,grade,month) or {})} for grade,label in GRADES.items()],
        'history':[dict(r) for r in conn.execute('SELECT * FROM tuition_rates ORDER BY effective_month DESC,id DESC')]}


def save_tuition(conn,payload):
    month=month_check(payload.get('effective_month'))
    rates=payload.get('rates')
    if not isinstance(rates,dict) or not rates or any(grade not in GRADES for grade in rates):
        raise HTTPException(422,'학년별 학원비 입력을 확인해 주세요.')
    for grade,amount in rates.items():
        integer(amount,'학원비')
    for grade,amount in rates.items():
        old=rate_on(conn,grade,month)
        if not old or old['amount']!=amount:
            conn.execute('INSERT INTO tuition_rates(grade,effective_month,amount,changed_at) VALUES (?,?,?,?)',(grade,month,amount,now()))
    return tuition_view(conn,month)


def list_students(conn, query='', grade=None, active=None, day=None):
    day=day_check(day or date.today().isoformat())
    if grade and grade not in GRADES:
        raise HTTPException(422,'학년 필터가 올바르지 않습니다.')
    result=[]
    for row in conn.execute('SELECT * FROM students ORDER BY name,id'):
        state=student_on(conn,row['id'],day)
        # Scheduled new students are shown with their first planned state and date.
        state=state or dict(row)
        if query.casefold() not in state['name'].casefold() or grade and state['grade']!=grade or active is not None and state['is_active']!=active:
            continue
        rate=rate_on(conn,state['grade'],day[:7])
        result.append({**{k:state[k] for k in STUDENT_FIELDS},'id':row['id'],'tuition':rate['amount'] if rate else None})
    return result


def assigned_on(conn,tid,day):
    return [dict(r) for r in conn.execute('SELECT * FROM teacher_students WHERE teacher_id=? AND start_date<=? AND (end_date IS NULL OR end_date>?) ORDER BY student_id',(tid,day,day))]


def assignment_view(conn,tid,month):
    first,last=month_days(month)
    if tid and not conn.execute("SELECT 1 FROM teachers WHERE id=? AND role='teacher'",(tid,)).fetchone():
        raise HTTPException(404,'선생님을 찾을 수 없습니다.')
    selected=assigned_on(conn,tid,first) if tid else []
    selected_ids={r['student_id'] for r in selected}
    choices=[]
    for row in conn.execute('SELECT * FROM students ORDER BY name,id'):
        state=student_on(conn,row['id'],last)
        if not state or not state['is_active'] and row['id'] not in selected_ids:
            continue
        rate=rate_on(conn,state['grade'],month)
        owners=[dict(r) for r in conn.execute('SELECT a.teacher_id,t.name FROM teacher_students a JOIN teachers t ON t.id=a.teacher_id WHERE a.student_id=? AND a.start_date<=? AND (a.end_date IS NULL OR a.end_date>?) AND (a.end_date IS NULL OR a.end_date>a.start_date)',(row['id'],last,first))]
        choices.append({'id':row['id'],'name':state['name'],'grade':state['grade'],'is_active':state['is_active'],
            'tuition':rate['amount'] if rate else None,'owners':owners})
    return {'month':month,'grades':GRADES,'selected_ids':sorted(selected_ids),'students':choices,
            'history':[dict(r) for r in conn.execute('SELECT * FROM teacher_students WHERE teacher_id=? ORDER BY start_date,id',(tid,))] if tid else []}


def set_assignments(conn,tid,ids,start):
    day_check(start)
    if not isinstance(ids,list) or any(type(i) is not int or i<=0 for i in ids) or len(ids)!=len(set(ids)):
        raise HTTPException(422,'중복 없는 학생 ID 목록을 선택해 주세요.')
    teacher=conn.execute("SELECT * FROM teachers WHERE id=? AND role='teacher'",(tid,)).fetchone()
    contract=contract_on(conn,tid,month_days(start[:7])[1])
    if not teacher or not contract or contract['pay_type']!='ratio':
        if ids:
            raise HTTPException(422,'비율제 계약이 적용되는 강사만 학생을 배정할 수 있습니다.')
    latest=conn.execute('SELECT MAX(day) FROM (SELECT start_date day FROM teacher_students WHERE teacher_id=? UNION ALL SELECT end_date day FROM teacher_students WHERE teacher_id=? AND end_date IS NOT NULL)',(tid,tid)).fetchone()[0]
    current={r['student_id']:r for r in assigned_on(conn,tid,start)}
    if set(ids)==set(current):
        return
    if conn.execute("SELECT 1 FROM ratio_settlements WHERE teacher_id=? AND status='completed' AND month>=?",(tid,start[:7])).fetchone():
        raise HTTPException(422,'확정된 정산 월의 배정은 변경할 수 없습니다. 다음 달 이후로 적용해 주세요.')
    if latest and start<latest:
        raise HTTPException(409,'마지막 배정 변경일 이후로 적용해 주세요. 예정된 배정 이력은 덮어쓰지 않습니다.')
    for sid in set(ids)-set(current):
        state=student_on(conn,sid,start)
        if not state:
            registration=conn.execute('SELECT registered_on FROM student_registrations WHERE student_id=?',(sid,)).fetchone()
            if registration and start<=registration['registered_on']<=month_days(start[:7])[1]:
                state=student_on(conn,sid,registration['registered_on'])
        if not state or not state['is_active']:
            raise HTTPException(422,'활성화된 학생만 새로 배정할 수 있습니다.')
        other=conn.execute('SELECT t.name FROM teacher_students a JOIN teachers t ON t.id=a.teacher_id WHERE a.student_id=? AND a.teacher_id!=? AND (a.end_date IS NULL OR a.end_date>?) AND (a.end_date IS NULL OR a.end_date>a.start_date) LIMIT 1',(sid,tid,start)).fetchone()
        if other:
            # Names remain in a director-only response, never logs or public APIs.
            raise HTTPException(409,f"이미 다른 강사({other['name']})에게 배정되어 있습니다. 기존 배정 종료일을 먼저 설정해 주세요.")
    for sid,row in current.items():
        if sid not in ids:
            conn.execute('UPDATE teacher_students SET end_date=? WHERE id=?',(start,row['id']))
    for sid in set(ids)-set(current):
        conn.execute('INSERT INTO teacher_students(teacher_id,student_id,start_date,created_at) VALUES (?,?,?,?)',(tid,sid,start,now()))


def automatic_total(conn,tid,month):
    first,last=month_days(month)
    grouped={}
    for row in conn.execute('SELECT * FROM teacher_students WHERE teacher_id=? AND start_date<=? AND (end_date IS NULL OR end_date>?) AND (end_date IS NULL OR end_date>start_date) ORDER BY student_id,start_date,id',(tid,last,first)):
        grouped.setdefault(row['student_id'],[]).append(dict(row))
    students=[]; warnings=[]; errors=[]; shared_students=[]; total=0
    for sid,assignments in grouped.items():
        state=student_on(conn,sid,first)
        fallback=student_on(conn,sid,last)
        chosen=state or fallback
        if not chosen:
            continue
        reasons=[]
        if not state:
            reasons.append('월중 학생 등록')
        previous=state
        for event in conn.execute('SELECT * FROM student_history WHERE student_id=? AND id!=(SELECT MIN(id) FROM student_history WHERE student_id=?) AND effective_date>? AND effective_date<=? ORDER BY effective_date,id',(sid,sid,first,last)):
            if previous and (event['grade'],event['is_active'])!=(previous['grade'],previous['is_active']):
                reasons.append('월중 학년 또는 활성 상태 변경')
            previous=dict(event)
        if any(r['start_date']>first or r['end_date'] and r['end_date']<=last for r in assignments):
            reasons.append('월중 담당 학생 이동·배정 종료')
        included=not state or bool(state['is_active']) or any(r['is_active'] for r in conn.execute('SELECT is_active FROM student_history WHERE student_id=? AND effective_date>? AND effective_date<=?',(sid,first,last)))
        owners=[dict(r) for r in conn.execute('SELECT * FROM teacher_students WHERE student_id=? AND start_date<=? AND (end_date IS NULL OR end_date>?) AND (end_date IS NULL OR end_date>start_date) ORDER BY start_date,id',(sid,last,first))]
        overlapping=any(max(a['start_date'],b['start_date'],first)<=last and max(a['start_date'],b['start_date'],first)<min(a['end_date'] or '9999-12-31',b['end_date'] or '9999-12-31') for i,a in enumerate(owners) for b in owners[i+1:])
        shared=len({a['teacher_id'] for a in owners})>1
        if overlapping:
            errors.append(f'학생 #{sid}: 중복 배정 기간을 먼저 정정해 주세요.')
        if shared:
            shared_students.append(sid)
            reasons.append('월중 강사 이동: 학생별 배분액 지정 전 합산 제외')
        rate=rate_on(conn,chosen['grade'],month)
        fee=rate['amount'] if rate else None
        if included and fee is None:
            reasons.append('학원비 미설정')
            errors.append(f'학생 #{sid}: 학원비 미설정')
        if included and fee is not None and not shared and not overlapping:
            total+=fee
        if not included:
            reasons.append('이 달 전체 비활성: 합산 제외')
        if included and reasons:
            warnings.append(f"학생 #{sid}: "+' · '.join(dict.fromkeys(reasons)))
        students.append(dict(student_id=sid,name=(fallback or chosen)['name'],grade=chosen['grade'],tuition=fee,
            rate_id=rate['id'] if rate else None,assignment_id=assignments[0]['id'],included=int(included and not shared and not overlapping),review_note=' · '.join(dict.fromkeys(reasons))))
    if total>1_000_000_000_000:
        errors.append('학원비 합계가 지원 금액 상한을 초과합니다.')
    result={'students':students,'total':None if errors else total,'warnings':warnings,'errors':errors,'shared_students':shared_students,
            'description':'실제 수납액이 아닌 적용 학년별 기본 학원비 합계'}
    result['token']=hashlib.sha256(json.dumps(result,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return result


def settlement_view(conn,tid,month):
    data=view_v14(conn,tid,month)
    data.setdefault('revenue_mode','auto')
    data.setdefault('manual_reason','')
    data.setdefault('confirmed_at',None)
    data.setdefault('roster_count',0)
    data['automatic']=automatic_total(conn,tid,month)
    rosters={}
    for row in conn.execute('SELECT * FROM settlement_students WHERE teacher_id=? AND month=? ORDER BY revision,student_id',(tid,month)):
        rosters.setdefault(row['revision'],[]).append(dict(row))
    data['student_snapshot']=rosters.get(data['revision'],[])
    for entry in data['history']:
        entry['students']=rosters.get(entry['revision'],[])
    if data['status']!='completed' and data['revenue_mode']=='auto':
        data['revenue']=data['automatic']['total']
        from payroll_v14 import allocation
        data['calculation']=allocation(data)
    return data


def save_settlement(conn,tid,month,payload,actor_id):
    explicit='revenue_mode' in payload
    mode=payload.get('revenue_mode','manual')
    if mode not in ('auto','manual'):
        raise HTTPException(422,'총원비 산정 방식을 선택해 주세요.')
    current=view_v14(conn,tid,month)
    reason=payload.get('manual_reason', current.get('manual_reason') or 'v1.4 호환 직접 입력')
    if not isinstance(reason,str) or len(reason)>500 or mode=='manual' and explicit and not reason.strip():
        raise HTTPException(422,'직접 입력 사유를 500자 이하로 기록해 주세요.')
    auto=automatic_total(conn,tid,month)
    copied=dict(payload)
    if mode=='auto':
        if payload.get('students_token')!=auto['token']:
            raise HTTPException(409,'담당 학생 또는 학원비 정보가 변경되었습니다. 새로고침 후 다시 검토해 주세요.')
        if copied.get('status')=='completed' and auto['warnings']:
            raise HTTPException(422,'자동 정산 확인 필요: '+' · '.join(auto['warnings']))
        if payload.get('revenue')!=auto['total']:
            raise HTTPException(409,'자동 합산 금액을 다시 불러온 후 확인해 주세요.')
        copied['revenue']=auto['total']
    data=save_v14(conn,tid,month,copied,actor_id)
    data.update(revenue_mode=mode,manual_reason=reason.strip() if mode=='manual' else '',
                confirmed_at=data['updated_at'] if data['status']=='completed' else None)
    capture=data['status']=='completed' and (mode=='auto' or explicit and reason!='v1.4 직접 입력 기록')
    data['roster_count']=len(auto['students']) if capture else 0
    conn.execute('UPDATE ratio_settlements SET revenue_mode=?,manual_reason=?,confirmed_at=?,roster_count=? WHERE teacher_id=? AND month=?', (data['revenue_mode'],data['manual_reason'],data['confirmed_at'],data['roster_count'],tid,month))
    if capture:
        for row in auto['students']:
            values=dict(row,teacher_id=tid,month=month,revision=data['revision'])
            conn.execute(f"INSERT INTO settlement_students({','.join(ROSTER_COLUMNS)}) VALUES ({','.join('?' for _ in ROSTER_COLUMNS)})",[values[k] for k in ROSTER_COLUMNS])
    conn.execute('UPDATE ratio_settlement_history SET snapshot=? WHERE teacher_id=? AND month=? AND revision=?',(json.dumps(data,ensure_ascii=False),tid,month,data['revision']))
    return data


def normalize_legacy_settlements(settlements):
    for row in settlements:
        row.setdefault('revenue_mode','manual')
        row.setdefault('manual_reason','v1.4 직접 입력 기록')
        row.setdefault('confirmed_at',row['updated_at'] if row['status']=='completed' else None)
        row.setdefault('roster_count',0)


def validate_academy_backup(bundle,teachers,contracts,settlements,histories):
    """Check relations and historical financial snapshots before any restore write."""
    def require(condition):
        if not condition:
            raise ValueError('학원 관리 백업 데이터 또는 참조·기간·정산 내역 오류')
    def identifier(value):
        return type(value) is int and value>0
    def timestamp(value):
        require(isinstance(value,str))
        datetime.fromisoformat(value)
    students={}
    for row in bundle['students']:
        require(identifier(row['id']) and row['id'] not in students)
        values=clean_student(row)
        require(all(values[k]==row[k] for k in STUDENT_FIELDS))
        timestamp(row['created_at']);students[row['id']]=row
    student_history={sid:[] for sid in students}; seen=set()
    for row in bundle['student_history']:
        require(identifier(row['id']) and row['id'] not in seen and row['student_id'] in students)
        clean_student(row);day_check(row['effective_date']);timestamp(row['changed_at'])
        seen.add(row['id']);student_history[row['student_id']].append(row)
    for sid,rows in student_history.items():
        require(bool(rows))
        final=max(rows,key=lambda r:(r['effective_date'],r['id']))
        require(all(final[k]==students[sid][k] for k in STUDENT_FIELDS))
    registrations={}
    for row in bundle['student_registrations']:
        sid=row['student_id']
        require(identifier(sid) and sid in students and sid not in registrations)
        day_check(row['registered_on']);registrations[sid]=row['registered_on']
    require(set(registrations)==set(students))
    correction_ids=set();last_correction={}
    for row in sorted(bundle['student_registration_corrections'],key=lambda r:r['id']):
        sid=row['student_id']
        require(identifier(row['id']) and row['id'] not in correction_ids and sid in students)
        correction_ids.add(row['id'])
        day_check(row['old_date']);day_check(row['new_date']);timestamp(row['changed_at'])
        require(row['old_date']!=row['new_date'])
        if sid in last_correction:require(last_correction[sid]==row['old_date'])
        last_correction[sid]=row['new_date']
    for sid,day in last_correction.items():require(registrations[sid]==day)
    rates={}
    for row in bundle['tuition_rates']:
        require(identifier(row['id']) and row['id'] not in rates and row['grade'] in GRADES)
        integer(row['amount'],'학원비');month_check(row['effective_month']);timestamp(row['changed_at'])
        rates[row['id']]=row
    teacher_ids={t['id'] for t in teachers if t['role']=='teacher'}
    assignments={}; by_student={}
    for row in bundle['teacher_students']:
        require(identifier(row['id']) and row['id'] not in assignments and row['teacher_id'] in teacher_ids and row['student_id'] in students)
        day_check(row['start_date'])
        if row['end_date']:
            day_check(row['end_date']);require(row['end_date']>=row['start_date'])
        timestamp(row['created_at'])
        require(any(c['teacher_id']==row['teacher_id'] and c['pay_type']=='ratio' and c['effective_date'][:7]<=row['start_date'][:7] for c in contracts))
        assignments[row['id']]=row
        if row['end_date']!=row['start_date']:
            by_student.setdefault(row['student_id'],[]).append(row)
    for rows in by_student.values():
        rows.sort(key=lambda r:(r['start_date'],r['id']))
        for previous,following in zip(rows,rows[1:]):
            require(previous['end_date'] is not None and previous['end_date']<=following['start_date'])
    revisions={}
    for history in histories:
        snap=json.loads(history['snapshot'])
        key=(history['teacher_id'],history['month'],history['revision'])
        revisions[key]=snap
        if 'revenue_mode' in snap:
            require(snap['revenue_mode'] in ('auto','manual') and isinstance(snap['manual_reason'],str) and len(snap['manual_reason'])<=500)
            require(type(snap['roster_count']) is int and snap['roster_count']>=0)
            if snap['status']=='completed':timestamp(snap['confirmed_at'])
            else:require(snap['confirmed_at'] is None and snap['roster_count']==0)
    roster={}; seen=set()
    for row in bundle['settlement_students']:
        key=(row['teacher_id'],row['month'],row['revision'])
        require(key in revisions and revisions[key]['status']=='completed' and row['student_id'] in students)
        require((key,row['student_id']) not in seen and row['grade'] in GRADES and isinstance(row['name'],str) and 0<len(row['name'])<=80)
        require(type(row['included']) is int and row['included'] in (0,1) and isinstance(row['review_note'],str) and len(row['review_note'])<=500)
        integer(row['tuition'],'정산 학원비')
        assignment=assignments.get(row['assignment_id'])
        first,last=month_days(row['month'])
        require(assignment is not None and assignment['teacher_id']==row['teacher_id'] and assignment['student_id']==row['student_id'])
        require(assignment['start_date']<=last and (assignment['end_date'] is None or assignment['end_date']>first))
        if row['rate_id'] is not None:
            rate=rates.get(row['rate_id'])
            require(rate is not None and rate['grade']==row['grade'] and rate['amount']==row['tuition'] and rate['effective_month']<=row['month'])
        else:require(row['tuition'] is None)
        seen.add((key,row['student_id']));roster.setdefault(key,[]).append(row)
    for key,snap in revisions.items():
        rows=roster.get(key,[])
        require(len(rows)==snap.get('roster_count',0))
        if snap.get('revenue_mode')=='auto' and snap['status']=='completed':
            require(all(r['tuition'] is not None and (not r['review_note'] or snap.get('calculation_policy')=='business_330_v1' and snap.get('review_confirmed') is True) for r in rows if r['included']))
            require(sum(r['tuition'] for r in rows if r['included'])==snap['revenue'])
    for row in settlements:
        snap=revisions[(row['teacher_id'],row['month'],row['revision'])]
        require(row['revenue_mode'] in ('auto','manual'))
        require(isinstance(row['manual_reason'],str) and len(row['manual_reason'])<=500)
        if 'revenue_mode' in snap:
            require(all(row[k]==snap[k] for k in EXTRA_SETTLEMENT_COLUMNS))
        else:
            require(row['revenue_mode']=='manual' and row['manual_reason']=='v1.4 직접 입력 기록' and row['roster_count']==0)
            require(row['confirmed_at']==(row['updated_at'] if row['status']=='completed' else None))

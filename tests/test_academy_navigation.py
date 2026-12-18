from tests.test_navigation import browser_page, screen, click, login_ui, playwright
from tests.helpers import PASSWORD


def test_academy_students_tuition_navigation_and_access(browser_page,tmp_path):
    page,base,tid=browser_page
    errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
    click(page,'director');screen(page,'#director','원장님 로그인');login_ui(page,'admin')
    screen(page,'#director','선생님별 월간 현황')
    a=page.locator('.page-header [data-action=manage]');b=page.locator('.page-header [data-action=academy-open]')
    playwright.expect(b).to_have_text('학원 관리')
    assert a.get_attribute('class')==b.get_attribute('class')
    click(page,'manage');screen(page,'#management','신규 선생님 등록')
    playwright.expect(page.locator('#settings-form')).to_have_count(0)
    playwright.expect(page.locator('[data-action=restore-pick]')).to_have_count(0)
    click(page,'director');screen(page,'#director','선생님별 월간 현황')
    click(page,'academy-open');screen(page,'#academy','학원 관리')
    playwright.expect(page.locator('#settings-form')).to_be_visible()
    page.locator('#academy-name').fill('가상 학원 v15')
    page.locator('#principal-name').fill('가상 발행인')
    page.locator('#settings-form [type=submit]').click()
    playwright.expect(page.locator('#header-academy')).to_have_text('가상 학원 v15')
    with page.expect_download() as downloaded:page.locator('a[href="/api/backup/excel"]').click()
    assert downloaded.value.suggested_filename.endswith('.xlsx')
    click(page,'academy-students');screen(page,'#academy/students','학생 등록')
    form=page.locator('#academy-student-form')
    for grade in ('E1','H3'):
        form.locator('[name=name]').fill('동명 가상 학생')
        form.locator('[name=grade]').select_option(grade)
        form.locator('[name=effective_date]').fill('2026-01-01')
        if grade=='H3':
            form.locator('[name=phone]').fill('000-012-345')
            form.locator('[name=school]').fill('가상 고등학교')
        form.locator('[type=submit]').click()
        playwright.expect(form.locator('[name=name]')).to_have_value('')
    playwright.expect(page.locator('#academy-student-list tbody tr')).to_have_count(2)
    page.locator('#student-search').fill('동명')
    page.locator('#student-grade-filter').select_option('H3')
    playwright.expect(page.locator('#academy-student-list tbody tr')).to_have_count(1)
    playwright.expect(page.locator('#academy-student-list')).to_contain_text('000-012-345')
    click(page,'academy-student-edit')
    page.wait_for_url('**/#academy/students/*')
    playwright.expect(page.locator('#academy-student-form [name=phone]')).to_have_value('000-012-345')
    page.locator('#academy-student-form [name=school]').fill('수정 가상 학교')
    page.locator('#academy-student-form [type=submit]').click()
    playwright.expect(page.locator('#academy-student-list')).to_contain_text('수정 가상 학교')
    click(page,'academy-students');screen(page,'#academy/students','학생 등록')
    page.locator('#student-grade-filter').select_option('H3')
    page.once('dialog',lambda dialog:dialog.accept());click(page,'academy-student-toggle')
    playwright.expect(page.locator('#academy-student-list')).to_contain_text('재활성화')
    page.locator('#student-grade-filter').select_option('H3')
    page.once('dialog',lambda dialog:dialog.accept());click(page,'academy-student-toggle')
    playwright.expect(page.locator('#academy-student-list')).not_to_contain_text('재활성화')
    page.screenshot(path=str(tmp_path/'academy-students.png'),full_page=True)
    click(page,'academy-tuition');screen(page,'#academy/tuition','학년별 기본 월 학원비')
    playwright.expect(page.locator('#academy-tuition-form input[name^="fee-"]')).to_have_count(12)
    page.locator('[name=fee-E1]').fill('123000');page.locator('[name=fee-H3]').fill('0')
    page.locator('#academy-tuition-form [type=submit]').click()
    playwright.expect(page.locator('[name=fee-E1]')).to_have_value('123000')
    page.screenshot(path=str(tmp_path/'academy-tuition.png'),full_page=True)
    page.reload();screen(page,'#academy/tuition','학년별 기본 월 학원비')
    playwright.expect(page.locator('[name=fee-H3]')).to_have_value('0')
    page.go_back();screen(page,'#academy/students','학생 등록')
    page.go_forward();screen(page,'#academy/tuition','학년별 기본 월 학원비')
    click(page,'director');screen(page,'#director','선생님별 월간 현황')
    assert page.request.post(base+'/api/auth/login',data={'teacher_id':tid,'password':PASSWORD}).ok
    page.goto(base+'/#academy/students');screen(page,'#academy/students','접근 권한이 없습니다.')
    playwright.expect(page.locator('#academy-student-form')).to_have_count(0)
    assert page.request.get(base+'/api/students').status==403
    assert page.request.post(base+'/api/auth/logout').ok
    page.reload();screen(page,'#academy/students','원장님 로그인')
    assert not errors


def test_student_assignment_auto_settlement_and_snapshot_ui(browser_page,tmp_path):
    page,base,_=browser_page
    assert page.request.post(base+'/api/auth/login',data={'login_id':'admin','password':PASSWORD}).ok
    sids=[]
    malicious='<img src=x onerror="window.studentXSS=1">'
    for name,grade in [('원장용 학생 A','E1'),(malicious,'H3')]:
        response=page.request.post(base+'/api/students',data={'name':name,'grade':grade,'effective_date':'2026-01-01','phone':'000-999-123','school':'가상 비밀 학교'})
        assert response.ok;sids.append(response.json()['student']['id'])
    assert page.request.put(base+'/api/tuition',data={'effective_month':'2026-01','rates':{'E1':123001,'H3':0}}).ok
    page.goto(base+'/#management');screen(page,'#management','신규 선생님 등록')
    page.locator('#teacher-contract-kind').select_option('ratio')
    for selector,value in [('#teacher-name','가상 학생 연동 강사'),('#teacher-password',PASSWORD),('#teacher-share','60'),('#contract-date','2026-01-01')]:page.locator(selector).fill(value)
    page.locator('[name=default_deduction]').fill('0')
    with page.expect_response(lambda response:'/api/student-assignments?month=2026-01' in response.url):page.locator('#assignment-month').fill('2026-01')
    playwright.expect(page.locator('#assignment-choices .assignment-student-checkbox')).to_have_count(2)
    assert page.locator('#assignment-choices img').count()==0 and page.evaluate('window.studentXSS || 0')==0
    page.locator(f'.assignment-student-checkbox[value="{sids[0]}"]').check()
    page.locator('#assignment-grade-filter').select_option('H3')
    page.locator(f'.assignment-student-checkbox[value="{sids[1]}"]').check()
    playwright.expect(page.locator('#assignment-count')).to_contain_text('선택 2명')
    playwright.expect(page.locator('#assignment-count')).to_contain_text('123,001원')
    page.screenshot(path=str(tmp_path/'assigned-students.png'),full_page=True)
    page.locator('#create-teacher-form [type=submit]').click()
    playwright.expect(page.locator('#teacher-name')).to_have_value('')
    teacher=next(t for t in page.request.get(base+'/api/bootstrap').json()['teachers'] if t['name']=='가상 학생 연동 강사')
    tid=teacher['id']
    click(page,'tab-edit');screen(page,'#management/edit','수정할 선생님 선택')
    page.locator(f'[data-action=manage-edit-teacher][data-id="{tid}"]').click()
    screen(page,f'#management/edit/{tid}','변경사항 저장')
    playwright.expect(page.locator('.assignment-student-checkbox:checked')).to_have_count(2)
    page.goto(base+f'/#director/teacher/{tid}');screen(page,f'#director/teacher/{tid}','비율제 월별 정산')
    playwright.expect(page.locator('#revenue-mode')).to_have_count(0)
    playwright.expect(page.locator('#settlement-preview')).to_contain_text('123,001원')
    playwright.expect(page.locator('#settlement-form [name=revenue]')).to_be_hidden()
    playwright.expect(page.locator('#settlement-form [name=revenue]')).to_be_disabled()
    playwright.expect(page.locator('#settlement-student-list tbody tr')).to_have_count(2)
    playwright.expect(page.locator('#settlement-form [name=tax_amount]')).to_be_hidden()
    playwright.expect(page.locator('#settlement-preview')).to_contain_text('원천징수액(3.3%) 2,430원')
    page.locator('#settlement-form [data-status=completed]').click()
    playwright.expect(page.locator('.settlement-card > .pill')).to_have_text('정산 완료')
    playwright.expect(page.locator('#settlement-student-list')).to_contain_text('확정 당시 학생별 학원비')
    playwright.expect(page.locator('#app')).to_contain_text('71,370원')
    # Use the month shown by the running application rather than a hard-coded current month.
    month=page.evaluate('state.month')
    page.screenshot(path=str(tmp_path/'auto-settlement.png'),full_page=True)
    old=page.request.get(base+f'/api/teachers/{tid}/settlements/{month}').json()
    assert old['net']==71370 and len(old['student_snapshot'])==2
    page.goto(base+f'/#management/edit/{tid}');screen(page,f'#management/edit/{tid}','변경사항 저장')
    with page.expect_response(lambda response:'/api/student-assignments?month=2027-01' in response.url):page.locator('#assignment-month').fill('2027-01')
    page.locator(f'.assignment-student-checkbox[value="{sids[0]}"]').uncheck()
    page.locator('#edit-teacher-form [type=submit]').click()
    playwright.expect(page.locator('.assignment-student-checkbox:checked')).to_have_count(1)
    assert page.request.get(base+f'/api/teachers/{tid}/settlements/{month}').json()['student_snapshot']==old['student_snapshot']
    page.evaluate("() => {window.studentPNGText=[]; const old=CanvasRenderingContext2D.prototype.fillText; CanvasRenderingContext2D.prototype.fillText=function(t,...args){window.studentPNGText.push(String(t));return old.call(this,t,...args);};}")
    page.goto(base+f'/#director/teacher/{tid}/payslip');screen(page,f'#director/teacher/{tid}/payslip','급여명세서')
    playwright.expect(page.locator('#app')).not_to_contain_text('원장용 학생 A')
    page.wait_for_function('window.studentPNGText.length>20')
    for secret in ('원장용 학생 A','000-999-123','가상 비밀 학교',malicious):
        assert secret not in ' '.join(page.evaluate('window.studentPNGText'))
    assert page.request.post(base+'/api/auth/login',data={'teacher_id':tid,'password':PASSWORD}).ok
    page.goto(base+f'/#teacher/{tid}');screen(page,f'#teacher/{tid}','출퇴근 시각 입력')
    for secret in ('원장용 학생 A','000-999-123','가상 비밀 학교',malicious):playwright.expect(page.locator('#app')).not_to_contain_text(secret)
    assert page.evaluate('state.assignmentData') is None
    assert page.evaluate('window.studentXSS || 0')==0


def test_edit_initial_registration_earlier_and_later(browser_page):
    page,base,tid=browser_page
    click(page,'director');screen(page,'#director','원장님 로그인');login_ui(page,'admin')
    screen(page,'#director','선생님별 월간 현황')
    response=page.request.post(base+'/api/students',data={'name':'등록일 정정 학생','grade':'M2','phone':'000-123','school':'보존 학교','effective_date':'2026-09-01'})
    assert response.ok
    sid=response.json()['student']['id']
    page.goto(base+'/#academy/students')
    page.locator(f'[data-action=academy-student-edit][data-id="{sid}"]').click()
    form=page.locator('#academy-student-form')
    field=form.locator('[name=registered_on]')
    playwright.expect(field).to_have_value('2026-09-01')
    assert field.get_attribute('min') is None and field.get_attribute('max') is None
    field.fill('2025-04-01')
    form.locator('[type=submit]').click()
    playwright.expect(field).to_have_value('2025-04-01')
    playwright.expect(page.locator('#app')).to_contain_text('2026-09-01 → 2025-04-01')
    page.reload()
    playwright.expect(field).to_have_value('2025-04-01')
    field.fill('2027-01-01')
    form.locator('[type=submit]').click()
    playwright.expect(field).to_have_value('2027-01-01')
    playwright.expect(form.locator('[name=phone]')).to_have_value('000-123')
    playwright.expect(form.locator('[name=school]')).to_have_value('보존 학교')
    detail=page.request.get(base+f'/api/students/{sid}').json()
    assert len(detail['history'])==1 and len(detail['registration_corrections'])==2


def test_ratio_midmonth_auto_review_and_adjustment_ui(browser_page,tmp_path):
    page,base,_=browser_page
    click(page,'director');screen(page,'#director','원장님 로그인');login_ui(page,'admin')
    screen(page,'#director','선생님별 월간 현황')
    month=page.evaluate('state.month')
    day=month+'-15'
    response=page.request.post(base+'/api/teachers',data={'name':'자동 비율 강사','password':PASSWORD,'pay_type':'ratio','teacher_share_bps':6000,'default_deduction':10000,'effective_date':month+'-01'})
    assert response.ok
    tid=response.json()['teacher']['id']
    response=page.request.post(base+'/api/students',data={'name':'월중 자동 학생','grade':'E1','effective_date':day})
    assert response.ok
    sid=response.json()['student']['id']
    assert page.request.put(base+'/api/tuition',data={'effective_month':month,'rates':{'E1':100000}}).ok
    assert page.request.put(base+f'/api/teachers/{tid}/students',data={'student_ids':[sid],'effective_date':day}).ok
    route=f'#director/teacher/{tid}'
    page.goto(base+'/'+route);screen(page,route,'비율제 월별 정산')
    playwright.expect(page.locator('#settlement-preview')).to_contain_text('100,000원')
    playwright.expect(page.locator('#settlement-preview')).to_contain_text('52,220원')
    playwright.expect(page.locator('#settlement-student-list')).to_contain_text('월중 학생 등록')
    playwright.expect(page.locator('#revenue-mode')).to_have_count(0)
    playwright.expect(page.locator('#manual-reason')).to_have_count(0)
    playwright.expect(page.locator('#settlement-form [name=tax_amount]')).to_be_hidden()
    page.locator('#settlement-form [data-status=completed]').click()
    playwright.expect(page.locator('#toast')).to_contain_text('검토한 뒤 확인')
    page.locator('#settlement-form [name=review_confirmed]').check()
    page.locator('#settlement-form [data-status=completed]').click()
    playwright.expect(page.locator('.settlement-card > .pill')).to_have_text('정산 완료')
    playwright.expect(page.locator('#settlement-saved-summary')).to_contain_text('52,220원')
    page.locator('#settlement-edit > summary').click()
    page.locator('#settlement-adjustments > summary').click()
    page.locator('#settlement-adjusted').check()
    page.locator('#adjustment-reason').fill('월중 등록 할인 합의')
    page.locator('#settlement-form [name=revenue]').fill('90000')
    # No tax input is needed after changing revenue.
    playwright.expect(page.locator('#settlement-preview')).to_contain_text('46,420원')
    page.locator('#settlement-form [name=review_confirmed]').check()
    page.once('dialog',lambda dialog:dialog.accept())
    page.locator('#settlement-form [data-status=completed]').click()
    playwright.expect(page.locator('#settlement-saved-summary')).to_contain_text('46,420원')
    page.screenshot(path=str(tmp_path/'ratio-auto-adjustment.png'),full_page=True)

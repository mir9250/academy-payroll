"use strict";
// Director-only academy screens share the existing session and rendering helpers.
function renderAcademyUtilities(){return `<div class="stack academy-utilities"><div class="card"><h2>학원 정보</h2><form id="settings-form"><div class="form-pair"><div class="field"><label for="academy-name">학원 이름</label><input id="academy-name" name="academy_name" maxlength="100" required value="${escapeHtml(state.boot.settings.academy_name)}"></div>
    <div class="field"><label for="principal-name">급여명세서 하단 발행인 (선택)</label><input id="principal-name" name="principal_name" maxlength="80" value="${escapeHtml(state.boot.settings.principal_name)}" placeholder="원장 이름"></div></div><button class="btn secondary" type="submit">학원 정보 저장</button></form></div>
    <div class="card"><h2>엑셀 백업 · 복원</h2><p class="muted small">등록/수정 시 서버의 data/backups 폴더에 Excel과 SQLite 백업이 자동 생성됩니다. 엑셀에는 학생 이름·전화번호·학교·비고, 강사 개인정보, 담당 학생 및 정산 이력이 포함됩니다. 안전하게 보관해 주세요. 월별급여 시트는 조회용입니다.</p>
      <div class="action-strip"><a class="btn secondary" href="/api/backup/excel" download>엑셀 백업 다운로드</a><button class="btn danger" data-action="restore-pick">엑셀 백업 복원</button></div>
      <input id="restore-file" type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" hidden>
      <div class="warn-banner">복원은 선생님·근무기록뿐 아니라 현재 학생·학원비·담당 배정·정산 이력을 전체 교체합니다. 구버전 백업에 학생 데이터가 없으면 현재 학생 정보는 비워집니다. 복원 직전 원본 SQLite 안전 백업을 만들며, 별도 USB/클라우드에도 정기적으로 백업하세요.</div>
    </div></div>`;
}

function gradeOptions(grades,selected='',all=false){
  return (all?'<option value="">전체 학년</option>':'<option value="">학년 선택</option>')+Object.entries(grades).map(([key,label])=>`<option value="${key}" ${key===selected?'selected':''}>${escapeHtml(label)}</option>`).join('');
}
const tuitionLabel=value=>value===null || value===undefined?'미설정':KRW(value);

async function loadAcademy(route){
  const [students,tuition]=await Promise.all([api('/api/students'),api(`/api/tuition?month=${state.month}`)]);
  const edit=route.studentEditId?await api(`/api/students/${route.studentEditId}`):null;
  return {students:students.students,grades:students.grades,tuition,edit};
}

function renderAcademy(){
  const tab=state.academyTab;
  return titleSection('학원 관리','학생·학년별 기본 학원비·학원 정보·백업을 관리합니다.','director')+
    `<div class="tabs"><button class="tab ${tab==='students'?'active':''}" data-action="academy-students">학생 관리</button><button class="tab ${tab==='tuition'?'active':''}" data-action="academy-tuition">학원비 설정</button></div>`+
    (tab==='students'?renderStudents():tab==='tuition'?renderTuition():'<div class="readonly-hint">위 메뉴에서 학생 관리 또는 학원비 설정을 선택해 주세요.</div>')+renderAcademyUtilities();
}

function renderStudents(){
  const d=state.pageData,t=d.edit || {name:'',grade:'',phone:'',school:'',notes:'',is_active:1};
  const day=d.edit?(d.edit.history.at(-1).effective_date>defaultDay?d.edit.history.at(-1).effective_date:defaultDay):defaultDay;
  return `<section class="card"><h2>${d.edit?'학생 정보 수정 · #'+d.edit.id:'학생 등록'}</h2><form id="academy-student-form">
    <div class="form-pair"><div class="field"><label>학생 이름 *<input name="name" maxlength="80" required value="${escapeHtml(t.name)}"></label></div>
    <div class="field"><label>학년 *<select name="grade" required>${gradeOptions(d.grades,t.grade)}</select></label></div>
    <div class="field"><label>전화번호 (선택)<input name="phone" type="text" maxlength="40" value="${escapeHtml(t.phone)}"></label></div>
    <div class="field"><label>학교 (선택)<input name="school" maxlength="100" value="${escapeHtml(t.school)}"></label></div>
    ${d.edit?`<div class="field"><label>최초 등록일<input name="registered_on" type="date" required value="${t.registered_on}"></label></div>`:''}
    <div class="field"><label>${d.edit?'학생 정보 변경 적용일':'최초 등록일'}<input name="effective_date" type="date" required value="${day}"></label></div>
    <div class="field"><label>활성화 여부<select name="is_active"><option value="1" ${t.is_active?'selected':''}>활성</option><option value="0" ${t.is_active?'':'selected'}>비활성</option></select></label></div></div>
    <div class="field"><label>비고 (선택)<textarea name="notes" maxlength="1000">${escapeHtml(t.notes)}</textarea></label></div>
    <div class="form-actions"><button class="btn" type="submit">${d.edit?'학생 변경 저장':'학생 등록'}</button>${d.edit?'<button class="btn secondary" type="button" data-action="academy-students">신규 등록으로 돌아가기</button>':''}</div></form>
    ${d.edit?`<p class="muted small">최초 등록일 정정은 배정 조회와 미확정 자동 정산에 반영됩니다. 기존 배정 기간과 확정 급여는 유지됩니다.</p><details><summary>최초 등록일 정정 이력 (${t.registration_corrections.length}건)</summary>${t.registration_corrections.map(h=>`<p class="small">${escapeHtml(h.old_date)} → ${escapeHtml(h.new_date)} · ${escapeHtml(h.changed_at)}</p>`).join('')}</details>`:''}
    ${d.edit?`<details><summary>학생 변경 이력 (${t.history.length}건)</summary>${t.history.map(h=>`<p class="small">${h.effective_date} · ${escapeHtml(h.name)} · ${escapeHtml(d.grades[h.grade])} · ${h.is_active?'활성':'비활성'}</p>`).join('')}</details>`:''}</section>
    <section class="card" style="margin-top:18px"><h2>학생 목록</h2><div class="form-pair"><div class="field"><label>학생 이름 검색<input id="student-search" type="search"></label></div><div class="field"><label>학년 필터<select id="student-grade-filter">${gradeOptions(d.grades,'',true)}</select></label></div></div>
    <div class="field"><label>활성화·비활성화 적용일<input id="student-status-date" type="date" value="${defaultDay}" required></label></div>
    <div id="academy-student-list">${studentRows(d.students,d.grades)}</div></section>`;
}

function studentRows(students,grades){
  if(!students.length)return '<div class="empty">조건에 맞는 학생이 없습니다.</div>';
  return `<div class="table-scroll"><table class="data-table"><thead><tr><th>학생 / ID</th><th>학년 / 학교</th><th>전화번호</th><th>이번 달 기본 학원비</th><th>상태</th><th>관리</th></tr></thead><tbody>${students.map(t=>`<tr><td>${escapeHtml(t.name)} <span class="muted small">#${t.id}</span></td><td>${escapeHtml(grades[t.grade])}<br>${escapeHtml(t.school || '학교 미입력')}</td><td>${escapeHtml(t.phone || '미입력')}</td><td>${tuitionLabel(t.tuition)}</td><td>${t.is_active?'활성':'비활성'}</td><td><button class="btn secondary small-btn" data-action="academy-student-edit" data-id="${t.id}">수정</button> <button class="btn secondary small-btn" data-action="academy-student-toggle" data-id="${t.id}">${t.is_active?'비활성화':'재활성화'}</button></td></tr>`).join('')}</tbody></table></div>`;
}

function renderTuition(){
  const d=state.pageData.tuition;
  return `<section class="card"><h2>학년별 기본 월 학원비</h2><p class="muted small">실제 수납액이 아닌 학년별 기본 학원비입니다. 빈칸은 미설정, 0은 실제 0원입니다. 선택한 연월부터 적용하고 기존 이력과 확정 정산은 보존합니다.</p>
    <form id="academy-tuition-form"><div class="field"><label>조회 및 적용 시작 연월<input type="month" id="tuition-month" name="effective_month" required value="${state.month}"></label></div>
    ${[['E','초등부'],['M','중등부'],['H','고등부']].map(([prefix,label])=>`<fieldset class="tuition-group"><legend>${label}</legend><div class="form-pair">${d.rates.filter(r=>r.grade.startsWith(prefix)).map(r=>`<div class="field"><label>${escapeHtml(r.label)} (원)<input name="fee-${r.grade}" type="number" min="0" max="1000000000000" step="1" value="${r.amount ?? ''}"></label></div>`).join('')}</div></fieldset>`).join('')}
    <button type="submit" class="btn">학년별 학원비 저장</button></form>
    <details><summary>학원비 적용 이력 (${d.history.length}건)</summary>${d.history.map(r=>`<p class="small">${r.effective_month} · ${escapeHtml(d.grades[r.grade])} · ${tuitionLabel(r.amount)}</p>`).join('')}</details></section>`;
}

function renderAssignmentSelection(){
  const data=state.assignmentData;
  if(!data)return '<p class="muted">담당 학생 목록을 불러오는 중입니다.</p>';
  return `<section class="assignment-panel"><h3>담당 학생 선택</h3><p class="muted small">학생이 없어도 강사를 등록할 수 있습니다. 같은 기간에 한 학생의 전체 학원비는 한 강사에게만 배정됩니다.</p>
    <div class="field"><label>배정 적용 시작 연월<input id="assignment-month" name="assignment_month" type="month" value="${state.assignmentMonth}" required></label></div>
    <div class="form-pair"><div class="field"><label>학생 이름 검색<input type="search" id="assignment-search"></label></div><div class="field"><label>학년 필터<select id="assignment-grade-filter">${gradeOptions(data.grades,'',true)}</select></label></div></div>
    <div id="assignment-choices">${assignmentChoices()}</div><p class="readonly-hint" id="assignment-count"></p>
    ${data.history.length?`<details><summary>담당 학생 배정 이력 (${data.history.length}건)</summary>${data.history.map(r=>`<p class="small">학생 #${r.student_id} · ${r.start_date} ~ ${r.end_date || '계속'} (종료일 제외)</p>`).join('')}</details>`:''}</section>`;
}

function assignmentChoices(query='',grade=''){
  const d=state.assignmentData;
  const students=d.students.filter(t=>t.name.toLocaleLowerCase().includes(query.toLocaleLowerCase()) && (!grade || t.grade===grade));
  if(!students.length)return '<div class="empty">선택 가능한 학생이 없습니다. 학원 관리에서 학생을 등록해 주세요.</div>';
  return students.map(t=>{const other=t.owners.filter(o=>o.teacher_id!==state.editTeacherId),checked=state.assignmentSelection.has(t.id);return `<label class="manage-row"><span><input class="assignment-student-checkbox" type="checkbox" value="${t.id}" ${checked?'checked':''} ${other.length&&!checked?'disabled':''} data-conflict="${other.length&&!checked?'true':'false'}"> <strong>${escapeHtml(t.name)}</strong> #${t.id} · ${escapeHtml(d.grades[t.grade])} · ${tuitionLabel(t.tuition)} ${t.is_active?'':'· 비활성'}</span><span class="muted small">${other.length?'담당: '+escapeHtml(other.map(o=>o.name).join(', ')):''}</span></label>`;}).join('');
}

function updateAssignmentCount(){
  const el=document.getElementById('assignment-count');if(!el)return;
  const selected=state.assignmentData.students.filter(t=>state.assignmentSelection.has(t.id));
  const sum=selected.reduce((value,t)=>value+BigInt(t.tuition ?? 0),0n),missing=selected.some(t=>t.tuition===null);
  el.textContent=`선택 ${selected.length}명 · 기본 학원비 합계 ${sum.toLocaleString('ko-KR')}원${missing?' · 학원비 미설정 학생 포함: 자동 정산 확정 불가':''}`;
}

function renderSettlementStudents(d,live=false){
  const frozen=d.status==='completed'&&!live;
  const rows=frozen?d.student_snapshot:d.automatic.students;
  const warnings=frozen?[]:d.automatic.warnings;
  return `<section id="settlement-student-list"><h3>${frozen?'확정 당시 학생별 학원비':'정산 대상 월의 담당 학생·학원비'}</h3><p class="muted small">실제 수납·미납·할인·환불을 반영하지 않은 학년별 기본 학원비입니다. 직접 입력 총원비는 이 합계와 다를 수 있습니다.</p>
    ${rows.length?`<div class="table-scroll"><table class="data-table"><thead><tr><th>학생 / ID</th><th>학년</th><th>적용 학원비</th><th>합산 여부</th></tr></thead><tbody>${rows.map(r=>`<tr><td>${escapeHtml(r.name)} #${r.student_id}</td><td>${escapeHtml(state.assignmentData?.grades?.[r.grade] || gradeLabel(r.grade))}</td><td>${tuitionLabel(r.tuition)}</td><td>${d.student_amounts?.[r.student_id]!==undefined?'조정 반영 '+KRW(d.student_amounts[r.student_id]):r.included?'포함':'제외'} ${escapeHtml(r.review_note)}</td></tr>`).join('')}</tbody></table></div>`:'<p class="muted small">포함된 학생 내역이 없습니다. 기존 직접 입력 정산에는 학생을 임의로 연결하지 않습니다.</p>'}
    ${warnings.length?`<div class="warn-banner">자동 정산 확인 필요: ${escapeHtml(warnings.join(' · '))}</div>`:''}
    ${frozen?`<p class="muted small">확정 시각: ${escapeHtml(d.confirmed_at || '')}</p>`:''}</section>`;
}
function gradeLabel(key){return key?.startsWith('E')?'초등학교 '+key.slice(1)+'학년':key?.startsWith('M')?'중학교 '+key.slice(1)+'학년':'고등학교 '+String(key).slice(1)+'학년';}

async function handleAcademyClick(action,target){
  if(action==='academy-open'){await goto('academy',{academyTab:'home',studentEditId:null});return true;}
  if(action==='academy-students' || action==='academy-tuition'){await goto('academy',{academyTab:action==='academy-students'?'students':'tuition',studentEditId:null});return true;}
  if(action==='academy-student-edit'){await goto('academy',{academyTab:'students',studentEditId:Number(target.dataset.id)});return true;}
  if(action==='academy-student-toggle'){
    const sid=Number(target.dataset.id),t=state.pageData.students.find(s=>s.id===sid);
    const day=document.getElementById('student-status-date').value;
    if(!day)throw new Error('상태 변경 적용일을 선택해 주세요.');
    if(!confirm(`${t.name} 학생을 ${day}부터 ${t.is_active?'비활성화':'재활성화'}할까요? 기존 이력과 확정 정산은 보존합니다.`))return true;
    const result=await api(`/api/students/${sid}/status`,json('PATCH',{is_active:t.is_active?0:1,effective_date:day}));
    await refresh();backupToast(result);return true;
  }
  if(action==='academy-reload-auto'){await refresh();return true;}

  return false;
}

function handleAcademyInput(ev){
  if(['student-search','student-grade-filter'].includes(ev.target.id)){
    const query=document.getElementById('student-search').value,grade=document.getElementById('student-grade-filter').value;
    document.getElementById('academy-student-list').innerHTML=studentRows(state.pageData.students.filter(t=>t.name.toLocaleLowerCase().includes(query.toLocaleLowerCase()) && (!grade || t.grade===grade)),state.pageData.grades);return true;
  }
  if(['assignment-search','assignment-grade-filter'].includes(ev.target.id)){
    const query=document.getElementById('assignment-search').value,grade=document.getElementById('assignment-grade-filter').value;
    document.getElementById('assignment-choices').innerHTML=assignmentChoices(query,grade);return true;
  }
  return false;
}

async function handleAcademyChange(ev){
  if(['student-grade-filter','assignment-grade-filter'].includes(ev.target.id))return handleAcademyInput(ev);
  if(ev.target.classList.contains('assignment-student-checkbox')){
    const id=Number(ev.target.value);if(ev.target.checked)state.assignmentSelection.add(id);else state.assignmentSelection.delete(id);
    updateAssignmentCount();return true;
  }
  if(ev.target.id==='assignment-month'){
    if(!ev.target.value)throw new Error('배정 적용 연월을 선택해 주세요.');
    const data=await api(`/api/student-assignments?month=${ev.target.value}&teacher_id=${state.editTeacherId || 0}`);
    state.assignmentMonth=ev.target.value;state.assignmentData=data;state.assignmentSelection=new Set(data.selected_ids);
    document.getElementById('assignment-choices').innerHTML=assignmentChoices();updateAssignmentCount();return true;
  }
  if(ev.target.id==='tuition-month'){
    if(!ev.target.value)return true;
    state.month=ev.target.value;await refresh();return true;
  }
  if(ev.target.id==='settlement-adjusted'){
    const enabled=ev.target.checked;
    document.getElementById('settlement-adjustment-fields').disabled=!enabled;
    document.getElementById('adjustment-reason').required=enabled;
    updateSettlementPreview();return true;
  }

  return false;
}

async function submitAcademy(form,fd){
  if(form.id==='academy-student-form'){
    const body=Object.fromEntries(fd);body.is_active=Number(body.is_active);
    const editing=!!state.studentEditId;
    const result=await api(editing?`/api/students/${state.studentEditId}`:'/api/students',json(editing?'PUT':'POST',body));
    await refresh();backupToast(result);return true;
  }
  if(form.id==='academy-tuition-form'){
    const rates={};for(const [name,value] of fd)if(name.startsWith('fee-'))rates[name.slice(4)]=nullableMoney(value);
    const result=await api('/api/tuition',json('PUT',{effective_month:fd.get('effective_month'),rates}));
    await refresh();backupToast(result);return true;
  }
  return false;
}

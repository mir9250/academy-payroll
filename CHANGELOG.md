# 변경 이력

## Windows x64 배포 검증 — 2026-12-18

기존 기능 코드를 변경하지 않고 PyInstaller 단일 EXE와 세 파일 배포 ZIP을 제작했습니다. 빌드 커밋 `064eda346b65e7e0dc93e8820989175517120d48`, 실제 Windows 성공 실행: https://github.com/mir9250/academy-payroll/actions/runs/50238891076

Windows 전체 회귀 **132개 통과**, EXE 실행 검증 **10개 항목 통과**. 이전 빌드 EXE에서 새 EXE로 교체하여 PIN·개인정보·학생·계약·출퇴근·정산 원본 행 보존을 확인했습니다. 합성 v1.5 DB의 변경 전 안전 백업과 스키마 17 이관도 실제 EXE로 검증했습니다. ZIP 내부 파일·CRC·x64 PE·SHA256·데이터 미포함 검사를 통과했습니다.

수정: `.github/workflows/windows.yml`, `scripts/smoke_executable.py`, `README.md`, `CHANGELOG.md`.
신규: `scripts/package_windows.py`, `tests/test_windows_package.py`.

Windows 해시 파일 줄바꿈 문제는 UTF-8/LF로 고정했습니다. 호스팅 runner의 브라우저 첫 실행/기본 선택에 의존하던 검증은 CI 전용 Edge 지정으로 통제했습니다. 설치·바로가기·오프라인 사용·운영 DB 및 백업·로그 위치·EXE 교체 방법·실제 빌드 결과는 README.md에 기록했습니다. 개발 DB는 삭제하지 않았으며 추가 비율제 정책 변경은 없습니다.

최종 ZIP 바이너리의 새 Windows 프로필 재검증도 성공했습니다: https://github.com/mir9250/academy-payroll/actions/runs/50239885648 (동일 SHA-256, 10개 검사 통과).

최종 EXE SHA-256: `6369f8c16d3c0d89205c66d3033959fa360a5cf116099c760521d21a31e40c36`. 배포 파일은 Actions Artifact와 로컬 `dist`에 보관하며 Git 소스에 EXE·DB·Excel·로그를 커밋하지 않습니다. 서명되지 않은 EXE의 SmartScreen 및 학원 PC 실행 정책은 현장 확인 대상입니다.

## GitHub main 반영 — 2026-12-18

사용자 요청에 따라 앞서 검증한 v1.5 학원 관리 및 v1.6 계정·등록일·비율제 정산·아이디 입력 요소 수정 내용을 GitHub main에 반영합니다. 기존에 main이 없어 현재 저장소 브랜치를 기준으로 main을 만들고 PR로 병합합니다. DB·백업·개인정보 파일은 포함하지 않습니다.

전체 회귀 130개 통과, JavaScript 구문·diff 공백·배포 소스 개인정보 검사 통과. Windows 배포판 생성을 요청하지 않았으므로 이번 커밋/병합의 자동 Windows 빌드는 `[skip ci]`로 건너뜁니다. 기존 워크플로 설정은 변경하지 않습니다. 이전 항목의 Git 작업 미수행 기록은 당시 작업 완료 시점에 해당합니다.

## v1.6 후속 수정 — 일반 선생님 아이디 입력 DOM 제거 (2026-12-18)

일반 선생님의 신규 등록 및 정보 수정 화면에 아이디 요소를 생성한 뒤 숨기던 처리를 제거했습니다. 원장님 역할일 때만 입력 요소와 라벨을 생성하고, 일반 선생님으로 전환하면 DOM에서 제거합니다. 일반 선생님의 PIN 입력란은 전체 너비를 사용합니다. 원장님 아이디/PIN 입력·인증은 유지합니다.

- 일반 선생님 저장 요청에서 `login_id` 속성을 제외했습니다. 백엔드의 아이디 없는 등록·수정, PIN 미입력 수정 시 기존 해시·세션 보존을 확인했습니다. DB 마이그레이션은 없습니다.
- JavaScript URL 버전과 HTML·관련 JS/CSS의 `no-cache` 재검증 헤더를 추가했습니다. 기존 API 인증·`no-store` 설정은 유지합니다.
- 신규: `tests/test_teacher_id_fields.py`.
- 수정: `static/app.js`, `static/styles.css`, `static/index.html`, `app.py`(화면 파일 캐시 헤더), `tests/test_navigation.py`, `README.md`, `CHANGELOG.md`.

검증: 임시 DB 및 실제 Chrome에서 일반 선생님 신규 등록·정보 수정의 아이디 요소/라벨 0개, 역할 전환 시 생성·제거, PIN 배치, 아이디 속성 없는 POST/PUT 및 새로고침 후 저장값을 확인하고 각 화면 스크린샷을 기록했습니다. 원장님 신규 등록 및 아이디/PIN 로그인도 확인했습니다. API 테스트에서 기존 선생님의 PIN·개인정보·계약·학생 배정·근무 기록 행과 세션 보존을 확인했습니다. 화면 자산의 캐시 헤더·버전 URL도 검사했습니다.

최종 전체 회귀 결과: `PLAYWRIGHT_CHANNEL=chrome .venv/bin/python -m pytest -q` — **130개 통과, 실패 0개** (34.12초). 기존 Starlette/TestClient httpx 사용 중단 예정 경고 1개. `node --check static/app.js`, `git diff --check` 통과. 신규·수정 화면 스크린샷도 직접 열어 아이디 요소 부재와 PIN 전체 너비 배치를 확인했습니다.

실행 서버 확인: 기존 서버의 HTML에는 캐시 재검증 헤더가 없었습니다. 동일한 기존 DB 경로를 지정해 최신 서버로 재시작한 후 HTML/JavaScript의 `no-cache`, 버전 URL, 제공된 JavaScript와 소스의 SHA-256 일치를 확인했습니다. Chrome에서 갱신 URL을 열었습니다. 안전 백업과 재시작 전후 전체 테이블 비교로 기존 데이터가 동일함을 확인했습니다(학생 4명, 외래 키 오류 없음).

기존 미커밋 변경사항을 보존했으며 Git commit·push·merge와 Windows 배포는 수행하지 않았습니다. 이미 열려 있는 화면은 새로고침이 필요합니다.

## v1.6 후속 수정 — 비율제 자동 급여 정산 (2026-12-18)

비율제에만 학생별 학원비와 계약상 기본공제액·비율을 불러오는 자동 정산을 적용했습니다. 기본 화면의 총원비 방식 선택·직접 입력 사유·세액 입력을 제거하고 결과를 읽기 전용으로 표시합니다. 예외 금액은 접힌 정산 조정 영역에서 조정 여부·사유를 기록해 수정합니다. 정액제 계산·화면·계약 처리는 유지했습니다.

- 배분 대상 = 총원비 − 기본공제액. 강사 세전 급여는 비율 적용 후 원 미만 절사하고 학원에는 나머지 금액을 배분합니다. 기본공제액 미설정은 0원이며 초과 공제는 확정을 차단합니다.
- 원천징수 = 세전 급여의 3% 소득세(10원 미만 절사) + 소득세의 10% 지방소득세(10원 미만 절사). 인적용역 사업소득의 현행 소액부징수 예외도 반영했습니다. 근거 링크와 금액 예시는 README.md에 기록했습니다.
- 월중 등록·퇴원·학년·계약 변경은 계산 가능한 월 학원비를 표시하고 원장님 확인 후 확정합니다. 임의 일할 계산은 하지 않습니다. 학원비 미설정·배정 기간 중복은 차단합니다.
- 월중 이동 학생은 각 강사의 자동 합계에서 제외하고 학생별 배분액을 명시합니다. 다른 강사의 저장 배분액(진행 중 포함)과 합산하여 학원비를 초과할 수 없습니다. 계산 토큰과 기존 리비전 검증으로 오래된 화면의 저장을 차단합니다.
- 미확정 자동 급여에는 최신 학생·학원비·계약을 반영합니다. 확정 급여·정산 변경 이력·학생 스냅샷은 재계산하거나 덮어쓰지 않습니다. 명시적으로 확정 수정을 확인한 저장에만 새 이력을 추가합니다.
- DB/Excel 버전 17과 기존 테이블·열을 유지하므로 추가 DB 마이그레이션은 없습니다. 기존 계약 저장 형식과 구버전 수동 정산을 보존합니다. 새 계산 정책·세목별 세액·확인 및 조정 정보·학생별 배분액은 기존 JSON 정산 스냅샷에 기록하고 Excel 복원 때 검증합니다.

신규: `ratio_payroll.py`, `tests/test_ratio_auto.py`.
수정: `academy_v15.py`, `payroll_v14.py`(비율제 정산 저장 확인), `app.py`, `static/app.js`, `static/academy.js`, `static/styles.css`, `tests/test_academy.py`, `tests/test_navigation.py`, `tests/test_academy_navigation.py`, `tests/test_v14_compatibility.py`, `README.md`, `CHANGELOG.md`.

검증: 자동 계산·금액 위변조 방지·세목별 절사 경계·소액 세액·0%/100% 비율·공제액 누락/0/초과·학생 배정/학원비/계약 변경·낡은 계산 토큰·월중 변경 확인·이동 학생 한도 및 진행 중 배분 예약·예외 세액·확정 원본 SQL 행 보존·신구 Excel 왕복 및 변조 이력 거부·브라우저 정산/조정/개인정보·정액제/인증/학생/데스크톱 전체 회귀를 임시 테스트 DB와 Chrome으로 실행했습니다.

최종 테스트 결과: `PLAYWRIGHT_CHANNEL=chrome .venv/bin/python -m pytest -q` — **127개 통과, 실패 0개** (33.33초). 기존 Starlette/TestClient httpx 사용 중단 예정 경고 1개. `node --check static/app.js`, `node --check static/academy.js`, `git diff --check` 통과.

남은 작업: 월중 실제 배분액 및 과거 지급·분할 지급의 세액 차이는 원장님이 정산 조정에 기록합니다. 자동 신고·납부 및 Windows 배포 검증은 이번 범위가 아닙니다. 기존 미커밋 변경사항은 보존했으며 Git commit·push·merge, Windows 배포는 수행하지 않았습니다.

## v1.6 후속 수정 — 학생 최초 등록일 정정 (2026-12-18)

학생 수정 화면에 최초 등록일을 분리하여 기존 날짜보다 앞이나 뒤로 정정할 수 있게 했습니다. 등록일 정정에 학생 변경 이력의 시간 순서 제한을 적용하지 않습니다. 등록일만 정정할 때 학생 정보 변경 이력을 추가하지 않으며, 실제 등록일을 갱신하고 전후 날짜·시각을 별도 이력에 기록합니다.

- DB/Excel 리비전 17: 안전 백업 후 `student_registrations`, `student_registration_corrections`를 추가하고 기존 최초 이력 날짜를 이관합니다. 원본 학생 ID·개인정보·학년·시스템 생성 시각·정보 변경 이력·배정 행은 유지합니다.
- 담당 학생 선택·배정 검증·미확정 자동 비율 정산은 정정된 등록일부터 학생 상태를 반영합니다. 기존 배정 기간, 월중 변경 확인 및 수동 정산 규칙은 유지합니다.
- 이미 확정된 급여의 원본 행·금액·리비전·정산 변경 이력·학생 스냅샷은 자동 수정하지 않습니다.
- Excel에 ‘학생등록일’, ‘학생등록일정정이력’을 추가합니다. 참조·날짜·정정 이력 연결 검증과 왕복 복원을 지원합니다. 구버전 파일은 기존 가장 이른 이력 날짜로 초기화하며, 계정 키 및 PIN 연결 보호는 유지합니다.
- 신규: `student_registration.py`, `tests/test_student_registration.py`.
- 수정: `academy_v15.py`, `app.py`, `static/academy.js`, `tests/test_academy_navigation.py`, `tests/test_academy_backup.py`, `tests/test_v14_compatibility.py`, `tests/test_v16.py`, `tests/test_workflow.py`, `README.md`, `CHANGELOG.md`.

테스트: 이전·이후 등록일 정정과 화면 저장·새로고침, 날짜만 수정 시 개인정보·학년 이력·강사 배정 보존, 이후 학년 변경 적용일 보존, 담당 배정 및 미확정 총원비 반영, 확정 급여·정산 이력·학생 스냅샷 원본 보존, 잘못된 날짜 및 변조 백업 거부, 기존 DB 이관의 재실행 안전성, 구버전 Excel 및 신규 Excel 왕복, 전체 브라우저·인증·급여·데스크톱 회귀를 실행했습니다. 모든 DB는 임시 테스트 DB이며 운영 DB를 수정하지 않았습니다.

최종 테스트 결과: `PLAYWRIGHT_CHANNEL=chrome .venv/bin/python -m pytest -q` — **106개 통과, 실패 0개** (28.83초). 기존 Starlette/TestClient httpx 사용 중단 예정 경고 1개. `node --check static/academy.js`, `git diff --check` 통과.

호환성/후속 작업: 구버전 Excel에는 정정 내역이 없어 해당 정정값을 복구할 수 없습니다. 형식 17 파일의 구버전 프로그램 사용은 지원하지 않습니다. 확정 급여를 정정해야 하는 경우 기존 정산 수정 절차를 별도로 사용합니다. 운영 전 백업 및 검토가 필요하며 Git commit·push·merge와 Windows 배포는 수행하지 않았습니다.

## v1.6 — 2026-12-18

### 목적 및 기능

공용 PC에서 이름 선택과 숫자 4자리 PIN으로 인증하는 일반 선생님의 불필요한 개인 로그인 아이디를 제거했습니다. 등록·수정 시 아이디 입력·중복 검사를 요구하지 않으며, 선택·로그인·관리 목록에도 표시하지 않습니다. 원장님 역할에만 아이디 입력란을 표시하고 기존 아이디/PIN 인증을 유지합니다. 동명이인은 원래 이름과 내부 ID 기반 구분 번호로 선택합니다.

### 파일

- 신규: `academy_v16.py`(백업·트랜잭션 마이그레이션), `tests/test_v16.py`(신규 인증·복원·보존 검증), `CHANGELOG.md`.
- 수정: `app.py`(계정 API·인증·Excel), `payroll_v13.py`(공개 표시명·인증 준비 상태·백업 열), `reset_pin.py`(내부 번호로 선생님 PIN 재설정), `static/app.js`, `static/styles.css`(역할별 입력 및 동명이인 표시), `README.md`.
- 테스트 갱신: `tests/helpers.py`, `tests/test_pin.py`, `tests/test_v13.py`, `tests/test_v14_compatibility.py`, `tests/test_navigation.py`, `tests/test_academy_backup.py`, `tests/test_academy_navigation.py`.
- 작업 전 존재하던 미커밋 v1.5 변경사항 및 미추적 파일을 보존했습니다. 그 외 v1.5 수정 파일은 이번 버전 변경 목록에 포함하지 않았습니다.

### DB·인증·호환성

SQLite `user_version=16`. 변경 전 안전 백업 후 일반 선생님의 `login_id`만 NULL로 변경하고 재입력 방지 트리거를 추가합니다. `teachers.id`와 기존 외래 키, PIN 해시, 계정 상태, 출퇴근·급여 계약·담당 학생·정산·변경 이력을 유지합니다. 원장님용 아이디 열·고유 인덱스는 유지합니다.

내부 백업 식별자 `account_key`와 고유 인덱스, 신규 계정 키 생성 트리거를 추가합니다. 일반 API에서는 키를 반환하지 않습니다. 일반 선생님은 PIN 해시만으로 `credentials_set`을 판단하고 원장님은 아이디도 요구합니다. 계정별 실패 제한·쿨다운·세션 무효화·접근 제어를 유지합니다.

Excel 16에는 계정 키를 포함하고 PIN 해시는 포함하지 않습니다. 현재 DB와 내부 ID·역할·계정 키가 같은 계정만 기존 PIN을 유지합니다. 키가 다른 계정은 PIN을 초기화하여 잘못된 연결을 차단합니다. 중복·잘못된 키는 복원을 거부합니다. v1.2~v1.5 Excel은 읽을 수 있으나 일반 선생님 PIN은 원장님이 다시 설정해야 합니다. 현재 원장님 계정 보존과 충돌 차단은 유지합니다. 구버전 DB는 기존 순차 마이그레이션 후 v1.6을 적용합니다. v1.6 파일을 구버전 프로그램으로 여는 것은 지원하지 않습니다.

### 테스트 결과

- `PLAYWRIGHT_CHANNEL=chrome .venv/bin/python -m pytest -q`: **101개 통과**, 실패 0개. 기존 Starlette/TestClient의 httpx 사용 중단 예정 경고 1개.
- 검증 범위: 아이디 없는 등록·수정, 동명이인 선택·PIN 로그인, 잘못된 PIN·비활성 계정 차단, 원장님 인증, 계정별 실패 제한·세션·권한, 로컬 PIN 재설정, v1.5 마이그레이션의 전체 기존 열·관계 보존 및 재실행 안전성, 구버전 DB/Excel 호환, Excel 왕복 및 다른 계정 키의 PIN 연결 차단, 급여·학생·정산·데스크톱·실제 브라우저 전체 회귀.
- 모든 DB는 임시 테스트 디렉터리를 사용했습니다. 운영 DB를 열거나 수정하지 않았습니다.
- `node --check static/app.js`, `git diff --check` 통과.
- 기본 Playwright Chromium이 설치되지 않아 설치된 Chrome 채널로 검증했습니다.

### 남은 문제 및 향후 작업

구버전 Excel 또는 새 DB 복원은 PIN 재설정이 필요합니다. Excel은 PIN 복구용 백업이 아니므로 인증 정보까지 보존하려면 SQLite 안전 백업을 보관해야 합니다. 마이그레이션 전 SQLite 파일에는 기존 아이디가 남아 있습니다.

Windows 환경에서의 검증 및 배포판 재빌드는 후속 작업입니다. Git commit·push·merge, Windows 배포판 생성은 수행하지 않았습니다. 운영 적용은 변경 검토 및 운영 DB 백업 후 진행하세요.

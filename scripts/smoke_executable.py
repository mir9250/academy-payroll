"""Exercise the real Windows EXE with synthetic data in a clean runner profile.

Never run against an operator profile: an existing AcademyPayroll directory aborts
this script. Reports contain check names and counts, never DB rows or PIN hashes.
"""
import argparse
from contextlib import closing
import ctypes
from ctypes import wintypes
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from desktop import read_service


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('executable', type=Path)
    parser.add_argument('--previous-exe', type=Path)
    parser.add_argument('--report', type=Path, default=Path('dist/windows-smoke.json'))
    args = parser.parse_args()
    assert sys.platform == 'win32', 'This is a real Windows executable test'
    folder = Path(os.environ['LOCALAPPDATA']) / 'AcademyPayroll'
    assert not folder.exists(), 'Smoke test requires a clean runner profile; never erase an existing DB'
    original = args.executable.resolve()
    first_build = (args.previous_exe or original).resolve()
    package_dir = Path(tempfile.mkdtemp(prefix='급여관리 실행 경로 '))
    executable = package_dir / '학원 급여관리.exe'
    shutil.copy2(first_build, executable)
    report = {'platform': sys.platform, 'source_commit': os.environ.get('GITHUB_SHA'),
              'checks': [], 'status': 'running', 'prior_build_used': bool(args.previous_exe)}
    process = None
    # The binary must run without Python/pip/Node in PATH. The test driver retains
    # its own Python process solely to automate the EXE and inspect the synthetic DB.
    environment = os.environ.copy()
    windows = Path(os.environ['SystemRoot'])
    environment['PATH'] = os.pathsep.join(str(p) for p in (windows/'System32', windows, windows/'System32'/'Wbem'))
    environment['PAYROLL_DATA_DIR'] = str(package_dir / 'must-not-be-used')
    if os.environ.get('GITHUB_ACTIONS')=='true':
        # Hosted Windows profiles do not guarantee a configured HTTP association
        # or completed browser first-run. Select the installed Edge as this test
        # process's default browser; the shipped application remains unchanged.
        candidates=[Path(os.environ.get(key,''))/'Microsoft/Edge/Application/msedge.exe' for key in ('ProgramFiles(x86)','ProgramFiles')]
        edge=next((p for p in candidates if p.is_file()),None)
        assert edge, 'The Windows test runner must provide Edge'
        environment['BROWSER']=f'"{edge}" --no-first-run --no-default-browser-check --new-window %s &'
        report['test_browser']='installed Edge, selected as test default; first-run suppressed'
    assert shutil.which('python', path=environment['PATH']) is None
    assert shutil.which('pip', path=environment['PATH']) is None
    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

    def checked(name):
        report['checks'].append(name)
        print('PASS:', name, flush=True)

    def connect():
        return closing(sqlite3.connect(folder / 'academy_payroll.sqlite3'))

    def snapshot():
        with connect() as db:
            tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT IN ('sessions','auth_attempts')")]
            return {table: db.execute('SELECT * FROM '+table+' ORDER BY '+','.join(r[1] for r in db.execute(f'PRAGMA table_info({table})'))).fetchall() for table in tables}

    def start(path, headless=False):
        nonlocal process
        process = subprocess.Popen([str(path)] + (['--headless'] if headless else []), env=environment)
        deadline = time.monotonic()+120
        while time.monotonic()<deadline:
            url = read_service(folder)
            if url:
                return url
            assert process.poll() is None, 'Executable exited before readiness'
            time.sleep(.2)
        raise AssertionError('Executable readiness timeout')

    def stop(gui=False):
        if gui:
            window = user32.FindWindowW(None, '학원 급여관리')
            assert window, 'Launcher window missing'
            assert user32.PostMessageW(window, 0x0010, 0, 0), 'Unable to close launcher window'
        else:
            (folder / 'stop.request').touch()
        assert process.wait(timeout=45)==0, 'Executable did not exit cleanly'
        assert read_service(folder) is None

    def browser_window_opened():
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        found = []
        @callback_type
        def visit(hwnd, _):
            text = ctypes.create_unicode_buffer(1024)
            user32.GetWindowTextW(hwnd, text, len(text))
            if '학원 급여 관리' in text.value and user32.IsWindowVisible(hwnd):
                found.append(True)
            return True
        user32.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        user32.EnumWindows(visit, 0)
        return bool(found)

    try:
        url = start(executable)
        with connect() as db:
            for table in ('teachers', 'students', 'contracts', 'work_records', 'teacher_students', 'ratio_settlements'):
                assert db.execute('SELECT count(*) FROM '+table).fetchone()[0]==0
            assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
        assert not (package_dir/'must-not-be-used').exists()
        assert not (package_dir/'academy_payroll.sqlite3').exists()
        checked('first launch creates empty DB only in LocalAppData; packaged environment override ignored')
        deadline = time.monotonic()+30
        while time.monotonic()<deadline:
            window = user32.FindWindowW(None, '학원 급여관리')
            if window and user32.IsWindowVisible(window) and browser_window_opened():
                break
            time.sleep(.2)
        assert window and user32.IsWindowVisible(window), 'Normal launcher window did not open'
        assert browser_window_opened(), 'Default browser did not display the payroll title'
        checked('normal double-click-style launch opens launcher window and default browser')

        from openpyxl import load_workbook
        from playwright.sync_api import sync_playwright, expect
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            context = browser.new_context()
            external = []
            def offline_local_only(route):
                if urlparse(route.request.url).hostname not in ('127.0.0.1', 'localhost'):
                    external.append(route.request.url)
                    route.abort()
                else:
                    route.continue_()
            context.route('**/*', offline_local_only)
            page = context.new_page()
            page.goto(url)
            expect(page.locator('#setup-form')).to_be_visible()
            page.screenshot(path=str(args.report.parent/'first-launch.png'), full_page=True)
            page.locator('#setup-form [name=name]').fill('배포 검증 원장')
            page.locator('#setup-form [name=login_id]').fill('smoke-admin')
            page.locator('#setup-form [name=password]').fill('0123')
            page.locator('#setup-form [type=submit]').click()
            expect(page.locator('#setup-form')).to_have_count(0)
            expect(page.locator('#session-controls')).to_contain_text('배포 검증 원장')
            checked('first-run director setup succeeds through the bundled browser UI')

            def api(method, path, payload=None):
                response = context.request.fetch(url+path, method=method, data=payload)
                assert response.ok, f'{method} {path}: HTTP {response.status}'
                return response.json()
            fixed = api('POST', '/api/teachers', {'name':'검증 정액 강사','password':'0123','amount':16000,'effective_date':'2026-01-01'})['teacher']['id']
            ratio = api('POST', '/api/teachers', {'name':'검증 비율 강사','password':'0123','pay_type':'ratio','teacher_share_bps':6000,'default_deduction':10000,'effective_date':'2026-01-01'})['teacher']['id']
            student = api('POST', '/api/students', {'name':'배포 검증 학생','grade':'E1','effective_date':'2026-01-01'})['student']['id']
            api('PUT','/api/tuition',{'effective_month':'2026-01','rates':{'E1':100000}})
            api('PUT',f'/api/teachers/{ratio}/students',{'student_ids':[student],'effective_date':'2026-01-01'})
            teacher_context = pw.request.new_context(base_url=url)
            response = teacher_context.post('/api/auth/login', data={'teacher_id':fixed,'password':'0123'})
            assert response.ok
            response = teacher_context.put(f'/api/teachers/{fixed}/records/2026-08-03', data={'start_time':'15:00','end_time':'18:00'})
            assert response.ok and response.json()['month']['salary']['gross']==48000
            teacher_context.dispose()
            path = f'/api/teachers/{ratio}/settlements/2026-08'
            current = api('GET',path)
            saved = api('PUT',path,{'calculation_policy':'business_330_v1','calculation_token':current['calculation_token'],'expected_revision':0,'status':'completed'})['settlement']
            assert saved['net']==52220
            checked('packaged fixed/ratio contracts, teacher PIN, attendance, students, assignment and settlement persist')
            page.evaluate("target=>{state.month='2026-08';location.hash=target;}",f'#director/teacher/{ratio}')
            expect(page.locator('.settlement-card > .pill')).to_have_text('정산 완료')
            expect(page.locator('#settlement-saved-summary')).to_contain_text('52,220원')
            page.screenshot(path=str(args.report.parent/'packaged-payroll.png'), full_page=True)
            assert not external, 'The UI requested external resources'
            checked('packaged UI operates with every non-local network request blocked')
            response = context.request.get(url+'/api/backup/excel')
            assert response.ok
            wb = load_workbook(io.BytesIO(response.body()),read_only=True)
            for name in ('선생님정보','근무기록','급여계약','학생정보','담당학생이력','비율정산','정산변경이력','학생등록일'):
                assert name in wb.sheetnames
            assert wb['근무기록'].max_row==2 and wb['학생정보'].max_row==2
            assert not any('scrypt$' in str(cell.value) for ws in wb for row in ws for cell in row)
            wb.close()
            for name in ('급여관리_최신.xlsx','급여관리_최신.sqlite3'):
                assert (folder/'backups'/name).is_file()
            assert (folder/'backups'/date.today().isoformat()).is_dir()
            assert (folder/'logs'/'errors.log').is_file()
            checked('Excel export, automatic Excel/SQLite backups, dated backups and log path work')
            browser.close()

        duplicate = subprocess.run([str(executable),'--headless'],env=environment,timeout=45)
        assert duplicate.returncode==0 and process.poll() is None
        checked('second EXE launch reuses the running service')
        before = snapshot()
        stop(gui=True)
        checked('normal launcher close gracefully stops the EXE and local server')

        # Upgrade to the newly built binary, at a different installation path.
        update_dir = package_dir/'새 버전 설치 폴더'
        update_dir.mkdir()
        replacement = update_dir/'AcademyPayroll.exe'
        shutil.copy2(original, replacement)
        url = start(replacement,headless=True)
        assert snapshot()==before, 'An update changed persisted domain data'
        with sync_playwright() as pw:
            request = pw.request.new_context(base_url=url)
            assert not request.get('/api/bootstrap').json()['setup_required']
            assert request.post('/api/auth/login',data={'login_id':'smoke-admin','password':'0123'}).ok
            assert request.get(path).json()['net']==52220
            assert request.get(f'/api/teachers/{fixed}/months/2026-08').json()['salary']['gross']==48000
            request.dispose()
        checked('EXE replacement/path change preserves accounts, PIN hashes and every persisted domain row')
        stop()

        # Explicitly exercise a real legacy-schema upgrade using synthetic runner
        # data only. Keep all business records while returning schema additions to v15.
        with connect() as db:
            db.execute('DROP TABLE student_registration_corrections')
            db.execute('DROP TABLE student_registrations')
            for name in ('teacher_no_login_insert','teacher_no_login_update','teacher_account_key'):
                db.execute('DROP TRIGGER '+name)
            db.execute('DROP INDEX idx_account_key')
            db.execute('ALTER TABLE teachers DROP COLUMN account_key')
            db.execute("UPDATE teachers SET login_id='legacy-teacher-'||id WHERE role='teacher'")
            db.execute('PRAGMA user_version=15')
            db.commit()
            preserved = {t:db.execute('SELECT * FROM '+t).fetchall() for t in ('students','student_history','contracts','work_records','teacher_students','ratio_settlements','ratio_settlement_history','settlement_students')}
            credentials = db.execute('SELECT id,password_hash FROM teachers ORDER BY id').fetchall()
        start(replacement,headless=True)
        with connect() as db:
            assert db.execute('PRAGMA user_version').fetchone()[0]==17
            assert db.execute('SELECT id,password_hash FROM teachers ORDER BY id').fetchall()==credentials
            assert all(db.execute('SELECT * FROM '+t).fetchall()==rows for t,rows in preserved.items())
            assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
        snapshots=list((folder/'backups').glob('마이그레이션전_v15_*.sqlite3'))
        assert snapshots
        with closing(sqlite3.connect(max(snapshots).as_uri()+'?mode=ro',uri=True)) as backup:
            assert backup.execute('PRAGMA user_version').fetchone()[0]==15
            assert backup.execute('SELECT count(*) FROM students').fetchone()[0]==1
            assert backup.execute('SELECT id,password_hash FROM teachers ORDER BY id').fetchall()==credentials
        assert list((folder/'backups').glob('학생등록일변경전_v16_*.sqlite3'))
        stop()
        checked('real EXE migrates v15 DB with pre-change backups and preserves payroll, accounts and relations')
        report.update(status='passed',exe_sha256=hashlib.sha256(original.read_bytes()).hexdigest(),
                      previous_exe_sha256=hashlib.sha256(first_build.read_bytes()).hexdigest())
        print('Windows EXE verification passed',flush=True)
    except Exception as exc:
        report.update(status='failed', failure_type=type(exc).__name__)
        raise
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        args.report.parent.mkdir(parents=True,exist_ok=True)
        args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        shutil.rmtree(package_dir,ignore_errors=True)


if __name__=='__main__':
    main()

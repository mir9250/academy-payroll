import hashlib
import struct
import zipfile

import pytest

from scripts.package_windows import package


def test_windows_zip_contains_only_exe_and_matching_manifests(tmp_path,monkeypatch):
    binary=bytearray(256)
    binary[:2]=b'MZ'
    struct.pack_into('<I',binary,0x3c,128)
    binary[128:132]=b'PE\0\0'
    struct.pack_into('<H',binary,132,0x8664)
    (tmp_path/'AcademyPayroll.exe').write_bytes(binary)
    # This fixture must never be accidentally included in the distribution ZIP.
    (tmp_path/'academy_payroll.sqlite3').write_bytes(b'private synthetic fixture')
    monkeypatch.setenv('GITHUB_SHA','a'*40)
    monkeypatch.setattr('scripts.package_windows.subprocess.check_output',lambda *a,**k:'pyinstaller==6.22.3\n')
    package(tmp_path)
    with zipfile.ZipFile(tmp_path/'AcademyPayroll-windows-x64-aaaaaaaaaaaa.zip') as archive:
        assert set(archive.namelist())=={'AcademyPayroll.exe','SHA256.txt','build-dependencies.txt'}
        assert archive.read('AcademyPayroll.exe')==binary
        assert archive.read('SHA256.txt').decode()==hashlib.sha256(binary).hexdigest()+'  AcademyPayroll.exe\n'


def test_packager_rejects_non_windows_binary(tmp_path):
    (tmp_path/'AcademyPayroll.exe').write_bytes(b'not a Windows executable')
    with pytest.raises(AssertionError,match='Windows PE'):
        package(tmp_path)

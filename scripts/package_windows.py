"""Create the three-file Windows distribution ZIP and hash manifest."""
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import zipfile


def package(directory):
    exe = directory/'AcademyPayroll.exe'
    binary = exe.read_bytes()
    assert binary[:2]==b'MZ', 'A real Windows PE executable is required'
    pe_offset = struct.unpack_from('<I',binary,0x3c)[0]
    assert binary[pe_offset:pe_offset+4]==b'PE\0\0'
    assert struct.unpack_from('<H',binary,pe_offset+4)[0]==0x8664, 'Windows x64 is required'
    (directory/'SHA256.txt').write_text(hashlib.sha256(binary).hexdigest()+'  AcademyPayroll.exe\n',encoding='utf-8',newline='\n')
    dependencies = subprocess.check_output([sys.executable,'-m','pip','freeze'],text=True)
    (directory/'build-dependencies.txt').write_text(dependencies,encoding='utf-8',newline='\n')
    commit = os.environ.get('GITHUB_SHA','local')[:12]
    target = directory/f'AcademyPayroll-windows-x64-{commit}.zip'
    files = ['AcademyPayroll.exe','SHA256.txt','build-dependencies.txt']
    with zipfile.ZipFile(target,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for name in files:archive.write(directory/name,name)
    with zipfile.ZipFile(target) as archive:
        assert sorted(archive.namelist())==sorted(files)
        assert archive.testzip() is None
    print('Windows x64 three-file ZIP:',target)


if __name__=='__main__':
    package(Path(sys.argv[1] if len(sys.argv)>1 else 'dist'))

"""Build on Windows only. Not required on end-user computers."""
from pathlib import Path
import subprocess
import sys
import hashlib

root=Path(__file__).resolve().parent
if sys.platform!='win32':
    raise SystemExit('Build this package on Windows, or use the included GitHub Windows workflow.')
for name in ['brand_reviewer.py','index.html','windows_launcher.py']:
    if not (root/name).is_file():
        raise SystemExit('Missing '+name+'. Copy the CURRENT tool source files into this folder first.')
source=(root/'brand_reviewer.py').read_text(encoding='utf-8-sig')
# Apply the known locale-read fix to the build copy without altering the source file.
source=source.replace(".with_name('index.html').read_text()", ".with_name('index.html').read_text(encoding='utf-8-sig')")
if ".with_name('index.html').read_text()" in source:
    raise SystemExit('UTF-8 read check failed.')
stage=root/'build-source'
stage.mkdir(exist_ok=True)
(stage/'brand_reviewer.py').write_text(source,encoding='utf-8')
(stage/'index.html').write_bytes((root/'index.html').read_bytes())
(stage/'windows_launcher.py').write_bytes((root/'windows_launcher.py').read_bytes())
args=[sys.executable,'-m','PyInstaller','--noconfirm','--clean','--onefile','--windowed',
      '--name','PitmanBrandReviewer','--distpath',str(root/'dist'),
      '--workpath',str(root/'build'),'--specpath',str(root/'build'),
      '--add-data',str(stage/'index.html')+':.']
if (root/'favicon.ico').is_file():args+=['--icon',str(root/'favicon.ico')]
args+=[str(stage/'windows_launcher.py')]
subprocess.run(args,cwd=stage,check=True)
exe=root/'dist'/'PitmanBrandReviewer.exe'
subprocess.run([str(exe),'--self-test'],timeout=120,check=True)
digest=hashlib.sha256(exe.read_bytes()).hexdigest()
(root/'dist'/'SHA256.txt').write_text(digest+'  PitmanBrandReviewer.exe\n',encoding='ascii')
print('EXE built and local HTTP smoke test passed: '+str(exe))

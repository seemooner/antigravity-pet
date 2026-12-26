from pathlib import Path
import subprocess, time, ctypes as c, json, sys
from check_instance import close,wait_for
root=Path(sys.argv[1]).resolve()
folder=root/'idle-control'
folder.mkdir()
(folder/'idle.ini').write_text('[system]\nstart_hidden=true\n','ascii')
log=folder/'idle.jsonl'
exe=root/'installed/2.0.0-local/AntigravityPet.exe'
proc=subprocess.Popen([str(exe),'--demo-quota','--preferences','idle.ini','--diagnostics',log.name,'--quota-history','history.json'],cwd=folder)
wait_for(log,'window_ready')
handle=c.c_void_p(int(proc._handle))
with (folder/'metrics.jsonl').open('x') as stream:
    try:
        for _ in range(720):
            if proc.poll() is not None: break
            n=c.c_uint()
            if not c.windll.kernel32.GetProcessHandleCount(handle,c.byref(n)): raise c.WinError()
            print(json.dumps(dict(time=time.time(),handles=n.value,gdi=c.windll.user32.GetGuiResources(handle,0),user=c.windll.user32.GetGuiResources(handle,1))),file=stream,flush=True)
            time.sleep(5)
    finally:
        if proc.poll() is None:
            subprocess.run([str(exe),'--demo-quota','--preferences','idle.ini','--diagnostics',
                            'reactivate.jsonl','--quota-history','history.json'],cwd=folder,check=True,timeout=15)
            wait_for(log,'reactivated')
            time.sleep(1)
            close(log)
        proc.wait(15)

"""Fixed launcher for predictions-only candidate protocol."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

MAX_OUTPUT=1024*1024
TIMEOUT=45

def read_bounded_regular(path:Path,limit:int)->bytes:
    flags=os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_NONBLOCK',0)
    fd=os.open(path,flags)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size>limit:
            raise ValueError('output must be a bounded regular file')
        chunks=[]; total=0
        while True:
            chunk=os.read(fd,min(65536,limit+1-total))
            if not chunk: break
            chunks.append(chunk); total+=len(chunk)
            if total>limit: raise ValueError('output exceeds byte limit')
        return b''.join(chunks)
    finally: os.close(fd)

def main()->int:
    if len(sys.argv)!=3:return 10
    candidate,task=Path(sys.argv[1]),Path(sys.argv[2]); out=Path('/out/predictions.json')
    if not candidate.is_file() or not task.is_file():return 11
    env={'HOME':'/tmp','PATH':'/usr/local/bin:/usr/bin:/bin','PYTHONDONTWRITEBYTECODE':'1','PYTHONNOUSERSITE':'1'}
    try:
        run=subprocess.run([sys.executable,'-I',str(candidate),str(task),str(out)],cwd='/tmp',env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=TIMEOUT,check=False)
        if run.returncode:return 12
        raw=read_bounded_regular(out,MAX_OUTPUT); value=json.loads(raw.decode('utf-8'))
        if not isinstance(value,dict) or set(value)!={'predictions'} or not isinstance(value['predictions'],list):return 13
        sys.stdout.buffer.write(raw); return 0
    except (OSError,ValueError,json.JSONDecodeError,subprocess.TimeoutExpired):return 14
if __name__=='__main__':raise SystemExit(main())

"""Bound one subprocess to one lease. Reuse only the checkpoint of this immutable job."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            sha.update(chunk)
    return sha.hexdigest()


def upload(source, destination, binding, root, grant, ca, *, attempts=3, launch=subprocess.Popen, authorized=None):
    if not re.fullmatch('[0-9a-f]{64}', binding) or destination != 'oss://fixture/iso.bin':
        raise PermissionError()
    if source.is_symlink() or not source.is_file() or not 1 <= attempts <= 5:
        raise ValueError()
    content = digest(source)
    work = root/binding
    work.mkdir(mode=0o700,exist_ok=True)
    if work.is_symlink() or work.stat().st_uid != os.getuid() or work.stat().st_mode & 0o077:
        raise PermissionError()
    import fcntl
    with (work/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        meta = work/'identity'
        identity = hashlib.sha256((str(source.resolve())+'\0'+destination+'\0'+content).encode()).hexdigest()
        if not meta.exists():
            with meta.open('x') as stream:
                stream.write(identity)
        if meta.read_text()!=identity:
            raise PermissionError('checkpoint mismatch')
        previous=None
        for attempt in range(attempts):
            if digest(source)!=content:
                raise PermissionError('source changed')
            v=grant('oss:PutObject',binding)
            timeout=min(600,v['until']-time.monotonic()-10)
            if not 0<timeout or not all(v.get(k) for k in ('id','secret','token')) or v['token']==previous:
                raise PermissionError('invalid lease')
            previous=v['token']
            with tempfile.TemporaryDirectory() as home:
                env=dict(HOME=home,PATH='/opt/ee/bin:/usr/bin:/bin',SSL_CERT_FILE=str(ca),
                         ALIBABA_CLOUD_ACCESS_KEY_ID=v['id'],ALIBABA_CLOUD_ACCESS_KEY_SECRET=v['secret'],
                         ALIBABA_CLOUD_SECURITY_TOKEN=v['token'])
                args=['/opt/ee/bin/aliyun','oss','cp',str(source),destination,'-f',
                      '--region','cn-wulanchabu','--parallel=1','--bigfile-threshold=1048576',
                      '--part-size=1048576','--checkpoint-dir='+str(work/'parts')]
                with launch(args,env=env,cwd=home,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL) as child:
                    deadline=time.monotonic()+timeout
                    try:
                        while True:
                            if authorized is not None and not authorized(binding):
                                raise PermissionError('authorization revoked')
                            left=deadline-time.monotonic()
                            if left<=0:
                                rc=-1
                                break
                            try:
                                rc=child.wait(timeout=min(left,0.5))
                                break
                            except subprocess.TimeoutExpired:
                                pass
                    finally:
                        if child.poll() is None:
                            child.kill()
                            child.wait()
                if rc==0 and time.monotonic()<v['until'] and digest(source)==content:
                    return attempt+1
        raise RuntimeError('transfer incomplete')

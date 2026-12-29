"""Short-lived subprocess credentials, never returned to Ansible."""
import os
import subprocess
import tempfile
import time


class Session:
    def __init__(self, provider, now=time.monotonic):
        self.provider, self.now = provider, now
        self.current = None
        self.refreshes = 0

    def invoke(self, command, ca):
        if command not in (['ecs','DescribeRegions','--endpoint','127.0.0.1:9443'],
                            ['oss','ls','oss://fixture/']):
            raise PermissionError('unapproved operation')
        return self.read(command, ca)

    def read(self, command, ca=None):
        if not self.current or self.current['until'] <= self.now()+20:
            value = self.provider()
            if not all(isinstance(value.get(k),str) and 0<len(value[k])<=8192 for k in ('id','secret','token')):
                raise PermissionError('missing credentials')
            if not self.now()+20 < value['until'] <= self.now()+3600:
                raise PermissionError('invalid lease')
            if self.current and value['token']==self.current['token']:
                raise PermissionError('stale lease')
            self.current = value
            self.refreshes += 1
        v=self.current
        with tempfile.TemporaryDirectory() as home:
            env=dict(HOME=home, PATH='/opt/ee/bin:/usr/bin:/bin',
                     ALIBABA_CLOUD_ACCESS_KEY_ID=v['id'],ALIBABA_CLOUD_ACCESS_KEY_SECRET=v['secret'],
                     ALIBABA_CLOUD_SECURITY_TOKEN=v['token'])
            if ca:
                env["SSL_CERT_FILE"]=ca
            result=subprocess.run(['/opt/ee/bin/aliyun',*command,'--region','cn-wulanchabu'],
                                  env=env,cwd=home,capture_output=True,timeout=15)
            if result.returncode or self.now()>=v['until']:
                raise RuntimeError(command[0]+' rejected')
            if any(v[k].encode() in result.stdout for k in ('id','secret','token')):
                raise PermissionError('credential disclosure')
            return result.stdout

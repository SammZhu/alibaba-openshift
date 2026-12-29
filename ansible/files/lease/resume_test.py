import hashlib,os,secrets,socket,sys,tempfile,threading,time,urllib.parse,xml.etree.ElementTree as ET
from pathlib import Path
import soak,subprocess
from resume import upload

parts={}
events=[]
cut=threading.Event()
resume=threading.Event()
def reply(self):
    q=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query,keep_blank_values=True)
    if self.headers.get('x-oss-security-token')!=soak.active['token'] or soak.active['id'] not in self.headers.get('Authorization',''):
        self.send_error(403)
        return
    data=self.rfile.read(int(self.headers.get('Content-Length',0)))
    if 'uploads' in q:
        events.append('init')
        data=b'<InitiateMultipartUploadResult><Bucket>fixture</Bucket><Key>iso.bin</Key><UploadId>test1</UploadId></InitiateMultipartUploadResult>'
    elif q.get('uploadId')!=['test1']:
        print('other',self.command,flush=True)
        self.send_error(404)
        return
    elif self.command=='PUT':
        n=int(q['partNumber'][0])
        if n==3 and not cut.is_set():
            cut.set()
            resume.wait(10)
            return
        events.append(n)
        parts[n]=data
        self.send_response(200)
        self.send_header('ETag','"'+hashlib.md5(data,usedforsecurity=False).hexdigest()+'"')
        self.send_header('Content-Length','0')
        self.end_headers()
        return
    elif self.command=='GET':
        rows=''.join(f'<Part><PartNumber>{n}</PartNumber><ETag>"{hashlib.md5(d,usedforsecurity=False).hexdigest()}"</ETag><Size>{len(d)}</Size></Part>' for n,d in parts.items())
        data=f'<ListPartsResult><IsTruncated>false</IsTruncated>{rows}</ListPartsResult>'.encode()
    elif self.command=='POST':
        assert [int(v.text) for v in ET.fromstring(data).iter('PartNumber')]==list(range(1,7))
        events.append('complete')
        data=b'<CompleteMultipartUploadResult><Bucket>fixture</Bucket><Key>iso.bin</Key><ETag>"ok"</ETag></CompleteMultipartUploadResult>'
    else:
        self.send_error(400)
        return
    self.send_response(200)
    self.send_header('Content-Type','application/xml')
    self.send_header('Content-Length',str(len(data)))
    self.end_headers()
    self.wfile.write(data)

def launch(*args,**kwargs):
    proc=subprocess.Popen(*args,**kwargs)
    if not cut.is_set():
        if not cut.wait(8):
            proc.kill()
            proc.wait()
            raise RuntimeError('no multipart '+str(events))
        proc.kill()
        proc.wait()
        resume.set()
    return proc

def test(grant,binding):
    assert socket.gethostbyname(soak.host)=='127.0.0.1' and socket.if_nameindex()==[(1,'lo')]
    soak.Mock.do_PUT=soak.Mock.do_POST=soak.Mock.do_GET=soak.Mock.do_HEAD=reply
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        ca=soak.start(root)
        src=root/'iso.bin'
        src.write_bytes(secrets.token_bytes(5*1024**2+137))
        def issue(op,key):
            v=grant(op,key)
            soak.active.update(v)
            return v
        try:
            count=upload(src,'oss://fixture/iso.bin',binding,root,issue,ca,launch=launch)
        finally:
            print('events',events,flush=True)
        assert count==2 and events==['init',1,2,3,4,5,6,'complete']
        assert hashlib.sha256(src.read_bytes()).digest()==hashlib.sha256(b''.join(parts.values())).digest()
        print('PASS multipart resume and SHA256')

        src.write_bytes(b'changed')
        denied(upload,src,'oss://fixture/iso.bin',binding,root,issue,ca)

def denied(fn,*args):
    try:
        fn(*args)
    except PermissionError:
        return
    raise AssertionError('unexpected authorization')

if __name__=='__main__':
    if len(sys.argv)==1:
        test(lambda *_:soak.issue(),secrets.token_hex(32))
    else:
        from credential_cli import fetch
        binding,mode=sys.argv[1:]
        if mode=='transfer':
            denied(fetch,'oss:DeleteObject',binding)
            denied(fetch,'oss:PutObject',secrets.token_hex(32))
            test(fetch,binding)
        elif mode=='revoked':
            denied(fetch,'oss:PutObject',binding)
        else:
            raise ValueError()

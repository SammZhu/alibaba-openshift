import datetime as dt
import http.server
import ipaddress
import os
import secrets
import ssl
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from session import Session

host='fixture.oss-cn-wulanchabu.aliyuncs.com'
active={}
seen=[]
def issue():
    active.update(id='offline'+secrets.token_hex(10),secret=secrets.token_hex(24),
                  token=secrets.token_hex(24),until=time.monotonic()+90)
    return active.copy()

class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def respond(self):
        q=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        if self.server.server_port==443:
            valid=(active['token']==self.headers.get('x-oss-security-token') and
                   active['id'] in self.headers.get('Authorization',''))
            data=b'<ListBucketResult><Name>fixture</Name><IsTruncated>false</IsTruncated></ListBucketResult>'
        else:
            valid=q.get('SecurityToken')==[active['token']] and q.get('AccessKeyId')==[active['id']]
            data=b'{"Regions":{"Region":[]}}'
        if not valid or time.monotonic()>=active['until']:
            self.send_error(403)
            return
        seen.append(self.server.server_port)
        self.send_response(200)
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    do_GET=do_POST=respond

def start(folder):
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    name=x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME,'offline')])
    now=dt.datetime.now(dt.timezone.utc)
    cert=(x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now-dt.timedelta(minutes=1))
          .not_valid_after(now+dt.timedelta(hours=5)).add_extension(x509.SubjectAlternativeName(
              [x509.DNSName(host),x509.IPAddress(ipaddress.ip_address('127.0.0.1'))]),False)
          .sign(key,hashes.SHA256()))
    ca=folder/'cert.pem'
    ca.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    private=folder/'key.pem'
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,
                                         serialization.NoEncryption()))
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(ca,private)
    private.unlink()
    for port in (9443,443):
        srv=http.server.ThreadingHTTPServer(('127.0.0.1',port),Mock)
        srv.socket=ctx.wrap_socket(srv.socket,server_side=True)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
    return str(ca)

def run(duration):
    import tempfile,socket
    if socket.if_nameindex()!=[(1,'lo')] or socket.gethostbyname(host)!='127.0.0.1':
        raise RuntimeError('network isolation required')
    with tempfile.TemporaryDirectory() as tmp:
        ca=start(Path(tmp))
        session=Session(issue)
        begin=last=time.monotonic()
        while True:
            seen.clear()
            session.invoke(['ecs','DescribeRegions','--endpoint','127.0.0.1:9443'],ca)
            session.invoke(['oss','ls','oss://fixture/'],ca)
            now=time.monotonic()
            if seen!=[9443,443] or now-last>45:
                raise RuntimeError('continuity failure')
            last=now
            Path('/tmp/lease-progress').write_text(f'{int(now-begin)} {session.refreshes}')
            print('seconds',int(now-begin),'grants',session.refreshes,flush=True)
            if now-begin>=duration:
                break
            time.sleep(min(15,duration-(now-begin)))
        if duration==10800 and session.refreshes<120:
            raise RuntimeError('too few renewals')
if __name__=='__main__':
    run(int(sys.argv[1]))

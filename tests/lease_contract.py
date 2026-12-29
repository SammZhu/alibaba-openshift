"""No external requests; CLI transport checked separately in the isolated EE."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'ansible/files/lease'))
from credential_cli import normalize
from session import Session

def denied(call):
    try:
        call()
    except (PermissionError,RuntimeError,ValueError):
        return
    raise AssertionError()

for args in (['ecs','RunInstances'], ['oss','rm','oss://bucket/key'],
             ['ram','ListRoles','--endpoint','untrusted'],['ecs','DescribeRegions','--profile','--foo'],
             ['oss','ls','oss://bucket/','--endpoint=other']):
    denied(lambda:normalize(args))
assert normalize(['ecs','DescribeRegions','--profile','demo'])==['ecs','DescribeRegions']
assert normalize(['oss','ls','oss://bucket/','--endpoint=oss-cn-wulanchabu.aliyuncs.com'])==['oss','ls','oss://bucket/']
clock=[0]
state=dict(id='sample-id',secret='sample-secret',token='sample-token',until=60)
s=Session(state.copy,lambda:clock[0])
with patch('subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=b'{}')) as cli:
    s.read(['ecs','DescribeRegions'])
    assert all(v not in cli.call_args.args[0] for v in state.values())
    clock[0]=41
    denied(lambda:s.read(['ecs','DescribeRegions']))
    assert cli.call_count==1
    state.update(token='next-token',until=100)
    s.read(['oss','ls'])
    assert cli.call_args.kwargs['env']['ALIBABA_CLOUD_SECURITY_TOKEN']=='next-token'
    cli.return_value.stdout=b'next-token'
    denied(lambda:s.read(['oss','ls']))
    clock[0]=102
    denied(lambda:s.read(['oss','ls']))
print('PASS read scope, rotation, stale and leak rejection')

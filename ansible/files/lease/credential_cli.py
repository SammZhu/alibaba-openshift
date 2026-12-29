#!/opt/ee/bin/python -I
"""Read-only EE adapter. A job-private socket must authorize every invocation."""
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from session import Session


def fetch(operation, binding):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect('/run/aevp-job/sts.sock')
        sock.sendall(json.dumps(dict(operation=operation, binding=binding)).encode()+b'\n')
        with sock.makefile('rb') as stream:
            line=stream.readline(16385)
    if len(line)>16384 or not line.endswith(b'\n'):
        raise PermissionError()
    grant=json.loads(line)
    if grant['binding']!=binding or grant['operation']!=operation:
        raise PermissionError()
    ttl=grant['expires_epoch']-time.time()
    if not 30 < ttl <= 3600:
        raise PermissionError()
    return dict(id=grant['AccessKeyId'],secret=grant['AccessKeySecret'],
                token=grant['SecurityToken'],until=time.monotonic()+ttl)


def normalize(args):
    args=list(args)
    if '--profile' in args:
        i=args.index('--profile')
        if i+1>=len(args) or not re.fullmatch('[A-Za-z0-9_][A-Za-z0-9_-]*',args[i+1]):
            raise ValueError()
        del args[i:i+2]
    if args[:2]==['oss','ls']:
        if len(args)!=4 or not re.fullmatch(r'oss://[a-z0-9-]+/',args[2]) or args[3] not in (
                '--endpoint=oss-cn-wulanchabu.aliyuncs.com','--endpoint=oss-cn-wulanchabu-internal.aliyuncs.com'):
            raise PermissionError()
        if 'internal' in args[3]:
            raise PermissionError('internal routing not verified')
        return args[:3]
    allowed={('ecs','DescribeRegions'),('ecs','DescribeAvailableResource'),('ecs','DescribeImages'),
             ('vpc','DescribeVpcs'),('slb','DescribeLoadBalancers'),('nlb','ListLoadBalancers'),
             ('ram','ListRoles'),('ram','GetRole'),('ros','DescribeRegions'),('pvtz','DescribeZones')}
    if tuple(args[:2]) not in allowed or len(args)%2:
        raise PermissionError()
    for name,value in zip(args[2::2],args[3::2]):
        if name not in ('--RegionId','--RoleName','--ImageName','--ImageOwnerAlias','--ImageId',
                        '--ZoneId','--InstanceType','--InstanceChargeType','--DestinationResource',
                        '--ResourceType','--NetworkCategory','--IoOptimized') or not re.fullmatch('[A-Za-z0-9_][A-Za-z0-9_.-]*',value):
            raise PermissionError()
        if name=='--RegionId' and value!='cn-wulanchabu':
            raise PermissionError()
    return args


def main():
    args=normalize(sys.argv[1:])
    binding=os.environ['AEVP_LEASE_BINDING']
    if not re.fullmatch('[0-9a-f]{64}',binding):
        raise PermissionError()
    operation=':'.join(args[:2])
    client=Session(lambda:fetch(operation,binding))
    sys.stdout.buffer.write(client.read(args))

if __name__=='__main__':
    try:
        main()
    except Exception:
        sys.exit('Scoped read denied or expired')

#!/usr/bin/env python3
"""Run the actual Ansible override tasks against a stateful fake oc, no cluster."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import yaml

ROOT = Path(__file__).resolve().parents[1]
FAKE_OC = r'''#!/usr/bin/env python3
import json,os,sys,pathlib
root=pathlib.Path(os.environ['FAKE_CLUSTER'])
p=root/'state.json';s=json.loads(p.read_text());args=sys.argv[1:]
if 'get' in args and 'clusterversion' in args:
 print(json.dumps(s['cv']))
elif 'get' in args and 'configmap' in args:
 if s.get('backup'):print(json.dumps(s['backup']))
elif 'create' in args:
 assert s.get('backup') is None
 s['backup']=json.load(sys.stdin)
 assert s['backup']['immutable'] is True
 print('created')
elif 'patch' in args:
 patch=json.load(sys.stdin)
 assert patch[0]=={'op':'test','path':'/metadata/resourceVersion','value':s['cv']['metadata']['resourceVersion']}
 if os.environ.get('CONFLICT')=='yes':sys.exit('simulated concurrent writer')
 s['cv']['spec']['overrides']=patch[1]['value']
 s['cv']['metadata']['resourceVersion']=str(int(s['cv']['metadata']['resourceVersion'])+1)
 s['writes']=s.get('writes',0)+1
 print('patched')
else:sys.exit('unexpected argv: '+repr(args))
p.write_text(json.dumps(s))
'''


def main():
    with tempfile.TemporaryDirectory() as td:
        folder=Path(td);oc=folder/'oc';oc.write_text(FAKE_OC);oc.chmod(0o755)
        other={'group':'apps','kind':'Deployment','namespace':'other','name':'keep','unmanaged':True}
        prior={'group':'apiextensions.k8s.io','kind':'CustomResourceDefinition','name':'machines.cluster.x-k8s.io','unmanaged':False}
        path=folder/'state.json'
        path.write_text(json.dumps({'cv':{'metadata':{'uid':'cluster-a','resourceVersion':'1'},'spec':{'overrides':[other,prior]}}}))
        cfg=folder/'ansible.cfg';cfg.write_text('[defaults]\n')
        env=dict(os.environ,PATH=td+os.pathsep+os.environ['PATH'],FAKE_CLUSTER=td,
                 ANSIBLE_FILTER_PLUGINS=str(ROOT/'ansible/playbooks/filter_plugins'),
                 ANSIBLE_REMOTE_TMP=td+'/remote-tmp',ANSIBLE_LOCAL_TEMP=td+'/ansible-tmp',ANSIBLE_LOG_PATH=td+'/ansible.log',
                 ANSIBLE_CONFIG=str(cfg))
        def run(mode='apply',fail=False,**extra):
            variables={'kubeconfig_file':'/fake kubeconfig','_capi_core_crds':['machines.cluster.x-k8s.io'],
                       'capi_override_mode':mode,'capi_override_restore_compatible':mode=='restore',**extra}
            if mode == 'restore':
                variables.pop('_capi_core_crds')  # standalone restoration only has the durable backup
            play=[{'hosts':'localhost','connection':'local','gather_facts':False,'vars':variables,
                   'tasks':[{'ansible.builtin.include_tasks':str(ROOT/'ansible/tasks/capi_cvo_overrides.yml')}]}]
            pb=folder/'test.yml';pb.write_text(yaml.safe_dump(play))
            p=subprocess.run(['ansible-playbook','-i','localhost,',str(pb)],env=env,capture_output=True,text=True)
            if (p.returncode!=0)!=fail:raise AssertionError(p.stdout+p.stderr)
            return json.loads(path.read_text())
        s=run();assert other in s['cv']['spec']['overrides'];assert s['writes']==1
        assert json.loads(s['backup']['data']['backup.json'])['overrides']==[other,prior]
        assert run()['writes']==1,'idempotent apply wrote again'
        unrelated={'group':'','kind':'ConfigMap','namespace':'new','name':'later','unmanaged':True}
        s=json.loads(path.read_text());s['cv']['spec']['overrides'].append(unrelated);path.write_text(json.dumps(s))
        s=run('restore');assert s['cv']['spec']['overrides']==[other,unrelated,prior]
        assert run('restore')['writes']==2,'idempotent restore wrote again'
        env['CONFLICT']='yes';run(fail=True);assert json.loads(path.read_text())['writes']==2
        del env['CONFLICT']
        s=json.loads(path.read_text());s['cv']['metadata']['uid']='different-cluster';path.write_text(json.dumps(s));run(fail=True)
        print('PASS: real Ansible tasks preserve unrelated overrides, baseline, idempotency, restore and concurrency guards')

if __name__=='__main__':main()

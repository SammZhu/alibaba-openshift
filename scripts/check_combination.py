"""Validate rendered installation contracts. No network, Git operations or cluster access."""
import json
from pathlib import Path
import sys

from jsonschema import Draft4Validator
import yaml

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def docs(text):
    return [obj for obj in yaml.load_all(text, Loader=getattr(yaml, 'CSafeLoader', yaml.SafeLoader)) if obj]


def strict(schema):
    # Kubernetes prunes undeclared fields. Fail the review before that happens.
    if schema.get('x-kubernetes-int-or-string'):
        schema['type'] = ['string', 'integer']
    if 'properties' in schema and not schema.get('x-kubernetes-preserve-unknown-fields'):
        schema.setdefault('additionalProperties', False)
        for child in schema['properties'].values():
            strict(child)
    if 'items' in schema:
        strict(schema['items'])


def manager(objects, repo, tag, name, namespace, group, resource):
    pod, = [o['spec']['template']['spec'] for o in objects if o['kind'] == 'Deployment'
            and o['metadata']['name'] == name and o['metadata']['namespace'] == namespace]
    container, = [c for c in pod['containers'] if c['name'] == 'manager']
    require(container['image'] == repo + '@' + tag, 'Unexpected manager image for ' + name)
    sa = pod['serviceAccountName']
    require(any(o['kind'] == 'ServiceAccount' and o['metadata']['name'] == sa and
                o['metadata']['namespace'] == namespace for o in objects), 'Missing service account')
    roles = {o['roleRef']['name'] for o in objects if o['kind'] == 'ClusterRoleBinding'
             and o['roleRef']['kind'] == 'ClusterRole' and any(
                 s['kind'] == 'ServiceAccount' and s['name'] == sa and s.get('namespace') == namespace
                 for s in o['subjects'])}
    rules = [r for o in objects if o['kind'] == 'ClusterRole' and o['metadata']['name'] in roles for r in o['rules']]
    for suffix, verb in [('', 'watch'), ('/status', 'patch'), ('/finalizers', 'update')]:
        require(any(group in r.get('apiGroups', []) and resource+suffix in r['resources'] and
                    verb in r['verbs'] for r in rules), f'Missing bound permission {verb} {resource}{suffix}')
    return container


def check(data):
    lock = yaml.safe_load((ROOT/'ansible/vars/images.yml').read_text())
    platform = data['platform']
    core = (ROOT/'custom_manifests/cluster-api-core.yaml').read_text()
    require('image: registry.k8s.io/cluster-api/cluster-api-controller:'+lock['capi_core_tag']+'\n' in core, 'Core version')
    capa, csi = map(docs, data['components'])
    container = manager(capa, lock['capa_image_repo'], ('sha256:'+'b'*64 if platform=='apsara' else lock['capa_release_digest']), 'capa-controller-manager',
                        'capa-system', 'infrastructure.cluster.x-k8s.io', 'alibabacloudmachines')
    require(any(e.get('secretRef', {}).get('name') == 'alibaba-creds' for e in container['envFrom']), 'CAPA secret')
    manager(csi, lock['csi_operator_image_repo'], ('sha256:'+'c'*64 if platform=='apsara' else lock['csi_release_digest']),
            'alibaba-cloud-csi-operator-controller-manager', 'alibaba-cloud-csi-operator-system',
            'csi.alibabacloud.com', 'alibabacloudcsidrivers')
    schemas = {}
    for obj in capa + csi + docs(core):
        if obj['kind'] != 'CustomResourceDefinition':
            continue
        spec = obj['spec']
        for v in spec['versions']:
            if v['served']:
                key = (spec['group']+'/'+v['name'], spec['names']['kind'])
                schemas[key] = spec['scope'], v['schema']['openAPIV3Schema']['properties']['spec']
    workers = docs(data['workers'])
    require(all(o['metadata']['namespace'] == 'capa-workers' for o in workers), 'Worker namespace')
    storage, = docs(data['storage'])
    require({'Cluster', 'AlibabaCloudCluster', 'AlibabaCloudMachineTemplate', 'AlibabaCloudControlPlane',
             'MachineDeployment', 'MachineHealthCheck'} == {obj['kind'] for obj in workers}, 'Worker template kinds')
    for obj in workers+[storage]:
        key = obj['apiVersion'], obj['kind']
        require(key in schemas, f'No served CRD for {key}')
        scope, schema = schemas[key]
        require((scope == 'Namespaced') == bool(obj['metadata'].get('namespace')), f'Scope mismatch {key}')
        strict(schema)
        for error in Draft4Validator(schema).iter_errors(obj['spec']):
            raise ValueError(f'{key} {error.json_path}: {error.message}')
        if obj['kind'] == 'MachineDeployment':
            require(obj['spec']['template']['spec']['bootstrap']['dataSecretName'] == 'test-bootstrap', 'Bootstrap reference')
    ccm, = [obj for obj in docs(data['ccm']) if obj['kind'] == 'Deployment']
    cloud, = [c for c in ccm['spec']['template']['spec']['containers'] if c['name'] == 'cloud-controller-manager']
    pin = 'sha256:'+'a'*64 if platform == 'apsara' else lock['ccm_release_digest']
    require(cloud['image'] == 'registry-cn-hangzhou.ack.aliyuncs.com/acs/cloud-controller-manager@'+pin, 'CCM pin')
    if platform == 'apsara':
        names = [e['valueFrom']['secretKeyRef']['name'] for e in cloud['env'] if 'secretKeyRef' in e.get('valueFrom', {})]
        require(names == ['alibaba-ccm-creds']*2, 'CCM credentials')
    case = data['case']
    pools = {o['metadata']['name']:o['spec']['template']['spec']['failureDomain'] for o in workers if o['kind']=='MachineDeployment'}
    infra, = [o for o in workers if o['kind']=='AlibabaCloudCluster']
    zones = 'abc'[:case['zones']]
    require(pools == {'caworkers-'+z:'cn-test-'+z for z in zones}, 'Zone assignments')
    require(infra['spec']['failureDomains']==[dict(zoneID='cn-test-'+z,vSwitchID='vsw-'+z) for z in zones], 'Zone mapping')
    spec = storage['spec']
    require(spec['disk']['enabled'] is case['disk'] and
            spec['nas']['enabled'] is (case['nas'] and case['available']), 'Unexpected CSI backend')
    revisions = [e.get('value') for e in spec.get('extraEnv', []) if e['name']=='CSI_CREDENTIALS_REVISION']
    require(revisions == ([case['revision']] if platform=='apsara' else []), 'Credential revision')
    catalog, = docs((ROOT/'custom_manifests/04-csi-catalogsource.yaml').read_text())
    subscription, = docs((ROOT/'custom_manifests/04-csi-subscription.yaml').read_text())
    group, = docs((ROOT/'custom_manifests/04-csi-operatorgroup.yaml').read_text())
    require(subscription['spec']['installPlanApproval']=='Manual'
            and group['metadata']['namespace']==subscription['metadata']['namespace']
            and group['spec']['targetNamespaces']==[subscription['metadata']['namespace']]
            and not group['spec'].get('selector'), 'Review standalone OLM scope and approval')
    require(catalog['spec']['image'] == lock['csi_operator_image_repo']+'-catalog@'+lock['csi_catalog_release_digest']
            and subscription['spec']['source']==catalog['metadata']['name']
            and subscription['spec']['sourceNamespace']==catalog['metadata']['namespace']
            and subscription['spec']['channel']=='stable', 'OLM source drift')
    require(spec['imageTag'] == lock['csi_driver_tag'], 'CSI driver version')
    refs = {e['name']: e['secretKeyRef'] for e in spec.get('extraEnv', []) if 'secretKeyRef' in e}
    expected = {'ALIBABA_CLOUD_'+k.upper(): dict(name='alibaba-csi-creds', key=k)
                for k in ('access_key_id', 'access_key_secret')} if platform == 'apsara' else {}
    require(refs == expected, 'CSI credential references')
    install = (ROOT/'ansible/playbooks/08-deploy-post-install.yml').read_text()
    mirror = (ROOT/'scripts/build-mirror-tarball.sh').read_text()
    for name, tag in lock['csi_mirror_sidecars'].items():
        require('acs/'+name+':'+tag in install and 'acs/'+name+':'+tag in mirror, 'Sidecar mismatch '+name)
    return dict(platform=platform, case=case, installer=data['installer'], crs=len(workers)+1, baseline=lock['platform_ocp_baseline'],
                acceptance=lock[platform+'_acceptance'], core=lock['capi_core_tag'], driver=spec['imageTag'],
                **{k:v for k,v in lock.items() if k.endswith(('_release_digest', '_image_tag', '_sha'))})


if __name__ == '__main__':
    print(json.dumps(check(json.load(sys.stdin)), sort_keys=True))

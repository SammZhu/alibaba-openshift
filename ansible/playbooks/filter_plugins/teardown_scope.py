"""Reduce complete Kubernetes lists to stable deletion preconditions and storage evidence."""


def teardown_scope(lists):
    resources = {}
    kinds = ('pv', 'contents', 'pvc', 'services', 'pods')
    if len(lists) != len(kinds):
        raise ValueError('missing inventory')
    for name, response in zip(kinds, lists):
        if (not isinstance(response.get('items'), list) or response.get('metadata', {}).get('continue')
                or response.get('metadata', {}).get('remainingItemCount')):
            raise ValueError('incomplete inventory for ' + name)
        resources[name] = response['items']

    def identity(obj):
        meta = obj['metadata']
        keys = ('name', 'uid', 'namespace') if 'namespace' in meta else ('name', 'uid')
        if not all(isinstance(meta[key], str) and meta[key] for key in keys):
            raise ValueError('missing resource identity')
        return {key: meta[key] for key in keys}

    def volume(obj, snapshot):
        spec = obj['spec']
        source = spec if snapshot else spec.get('csi', {})
        handle = (obj.get('status', {}).get('snapshotHandle') or spec.get('source', {}).get('snapshotHandle', '')
                  if snapshot else source.get('volumeHandle', ''))
        return dict(identity(obj), driver=source.get('driver', ''), handle=handle,
                    policy=spec.get('deletionPolicy' if snapshot else 'persistentVolumeReclaimPolicy', ''),
                    disk=spec.get('source', {}).get('volumeHandle', '') if snapshot else '',
                    claim=spec.get('claimRef', {}).get('uid', '') if not snapshot else '')

    def objects(rows):
        return sorted(rows, key=lambda row: row['uid'])

    claims = objects(identity(obj) for obj in resources['pvc'])
    keys = {(c['namespace'], c['name']) for c in claims}
    return dict(
        pv=objects(volume(obj, False) for obj in resources['pv']),
        contents=objects(volume(obj, True) for obj in resources['contents']),
        persistentvolumeclaims=claims,
        services=objects(identity(obj) for obj in resources['services'] if obj['spec'].get('type') == 'LoadBalancer'),
        pods=objects(identity(obj) for obj in resources['pods'] if any(
            (obj['metadata']['namespace'], v.get('persistentVolumeClaim', {}).get('claimName')) in keys
            for v in obj['spec'].get('volumes', []))))


class FilterModule:
    def filters(self):
        return dict(teardown_scope=teardown_scope)

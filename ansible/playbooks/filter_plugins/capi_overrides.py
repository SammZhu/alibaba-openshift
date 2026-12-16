"""Pure list transformation; Ansible owns API calls and durable backups."""

def is_managed(entry, names):
    return (entry.get('group') == 'apiextensions.k8s.io'
            and entry.get('kind') == 'CustomResourceDefinition'
            and entry.get('namespace', '') == '' and entry.get('name') in names)


def capi_overrides(current, names, original=None):
    if not names or len(set(names)) != len(names):
        raise ValueError('CAPI CRD names must be non-empty and unique')
    preserved = [e for e in current if not is_managed(e, names)]
    if original is None:
        owned = [dict(group='apiextensions.k8s.io', kind='CustomResourceDefinition',
                      namespace='', name=n, unmanaged=True) for n in names]
    else:
        owned = [e for e in original if is_managed(e, names)]
    return preserved + owned


class FilterModule:
    def filters(self):
        return {'capi_overrides': capi_overrides}

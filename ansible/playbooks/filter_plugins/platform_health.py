"""Allow-list aggregate fields. Never forward arbitrary cluster text into a report."""


def controller_health(objects):
    result = {}
    for key, obj in zip(('core', 'capa', 'operator'), objects[:3]):
        count = obj['spec']['replicas']
        status = obj.get('status', {})
        result[key] = (type(count) is int and count > 0 and not obj['metadata'].get('deletionTimestamp')
                       and status.get('observedGeneration') == obj['metadata']['generation']
                       and all(status.get(field) == count for field in
                               ('replicas', 'updatedReplicas', 'availableReplicas', 'readyReplicas')))
    driver = objects[3]
    status = driver.get('status', {})
    conditions = status.get('conditions', [])
    result['csi'] = (not driver['metadata'].get('deletionTimestamp')
                     and status.get('observedGeneration') == driver['metadata']['generation']
                     and 'csi.alibabacloud.com/storage-protection' in driver['metadata'].get('finalizers', [])
                     and all([c.get('status') for c in conditions if c['type'] == key] == [value]
                             for key, value in [('Available', 'True'), ('Progressing', 'False'), ('Degraded', 'False')])
                     and [c.get('reason') for c in conditions if c['type'] == 'Available'] == ['Enabled'])
    result['healthy'] = all(result.values())
    return result


class FilterModule:
    def filters(self):
        return dict(controller_health=controller_health)

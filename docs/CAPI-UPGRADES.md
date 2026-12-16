# CAPI ownership, upgrade and override recovery

The current self-hosted path installs upstream CAPI core v1.12.7. On affected
OpenShift releases its CRDs overlap with release-managed CRDs. Phase 08a still
uses CVO unmanaged overrides: this maintenance change prevents destructive list
replacement; it does not remove the architectural overlap or certify upgrades.
Do not describe this path as upgrade-ready merely because installation passed.

## Current ownership contract

Phase 08a reads current ClusterVersion overrides and changes only the exact CAPI
CRD identities from its rendered manifest. Other components' entries survive.
Before its first change it creates immutable ConfigMap
`capi-system/capi-cvo-override-backup`, recording ClusterVersion UID, managed CRD
names and original overrides. It never overwrites that baseline. A changed CRD
set or different cluster UID fails for review. Writes test resourceVersion so a
concurrent operator's change cannot be silently overwritten; rerun after conflict.

For an already installed cluster the first backup reflects the CURRENT state,
which may already contain unmanaged entries. It cannot reconstruct entries lost
by earlier versions. Export and audit that baseline before upgrading CAPI; do not
assume that restoring it removes every unmanaged entry.

## Upgrade decision and acceptance

Keep the existing deployment topology for this patch release. Before an OCP or
CAPI version upgrade, record OCP payload, CAPI core/provider versions, CRD served
and stored versions and all existing overrides. Validate a matching version
combination on a disposable cluster, including worker join, scaling, replacement
and deletion. Back up CAPI objects, Secrets and CRDs through the established
cluster backup procedure before changing schemas.

The next architecture decision must choose either a compatible self-hosted core
that leaves OCP resource ownership intact, or an external CAPI management cluster.
External management also requires remote clients for Node/CSR operations; moving
only controller Deployments is insufficient. Namespace changes do not isolate
cluster-scoped CRDs. No automatic CRD downgrade or management-cluster migration is
performed by this maintenance release.

## Restore original override entries

First inspect the backup and current overrides:

```sh
oc -n capi-system get configmap capi-cvo-override-backup -o yaml
oc get clusterversion version -o yaml
```

Stop the self-hosted CAPI writers and complete the chosen CRD compatibility or
migration procedure. Check storedVersions and release-managed schemas; removing
an override alone is NOT a CRD migration. Only after confirming compatibility,
run from the same operator host and inventory as site-post:

```sh
cd ansible
ansible-playbook -i inventory.yml playbooks/capi-restore-cvo-overrides.yml \
  -e capi_override_restore_compatible=true
```

Restoration changes only this CRD set to its recorded baseline and preserves
unrelated entries added since installation. The immutable backup is retained.
Review ClusterVersion/ClusterOperator status and perform the target upgrade
acceptance before declaring upgrade support.

## Offline regression

Run `python3 scripts/capi_overrides_test.py` with PyYAML and Ansible installed.
It executes the real tasks with a fake oc, covering unrelated entries, existing
owned entries, repeat apply/restore, a concurrent writer and cluster-UID mismatch.
No cloud resources are touched.

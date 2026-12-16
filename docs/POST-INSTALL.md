# Post-install components: CAPI / CSI / optional OADP

> Existing installations must [register their verified identity](TEARDOWN.md)
> before rerunning Phase 12 or 09. New split installs bind the cluster in Phase 07.
> Pause other writers. Phase 12 reconciles in place, checks ownership and saves
> the converged worker identities. Investigate conflicts before retrying.
> Verify rollout of v0.1.26 and the original infrastructure identity before
> reducing a pool. If `ECSDeletionBlocked` appears, keep the finalizer in place.

> **当前组合为 CAPA v0.1.26 和 CSI Operator v0.1.15**，CSI 插件仍为 v1.35.3。
> 部署前按[操作指南](PLATFORM-VERSIONS.md)准备两个固定版本的同级仓库。
> 在 `ansible/` 目录用 `ansible-playbook -i inventory.yml playbooks/platform-versions.yml` 离线核对。
> 安装后按[组合实机验收指南](PLATFORM-REGRESSION.md)执行检查。默认只读，实测仅限隔离集群。
> 变更存储类请使用新名称。停用和卸载前必须确认已升级到带保护机制的 CSI Operator。

Run on the same operator host and configuration used for cluster installation:

```sh
cd ansible
ansible-playbook -i inventory.yml playbooks/site-post.yml
```

The wrapper enforces `08a → 08 → 10 → 12`: upstream CAPI core, infrastructure
provider + CSI operator, worker boot image, then declarative worker pools.
It resolves the deploy host from state and runs cluster commands there; do not
SSH into the jump host and start another copy of the installation workflow.
Phase 08 alone is only for existing clusters whose CAPI prerequisites already
exist. The optional smoke playbooks are not required deployment steps.

## Upgrade an existing installation

Complete the [pre-upgrade checks and mirror refresh](PLATFORM-VERSIONS.md) first.
For Apsara, also rebuild both images using [08b and 08c](apsara/DEPLOY.md#4b-upgrade-an-existing-apsara-cluster).
From `ansible/` on the configured operator host with the original state and 08a already complete, run

```sh
ansible-playbook -i inventory.yml playbooks/platform-versions.yml
ansible-playbook -i inventory.yml playbooks/08-deploy-post-install.yml
ansible-playbook -i inventory.yml playbooks/csi-lifecycle.yml
```

The final command inspects a managed CSI instance. Omit it if CSI is unmanaged.
Check rollout and the protection finalizer before any disable or uninstall operation.

## Deployment sources

CAPA and CSI are rendered from their sibling repositories' config/default
kustomize bases. The full-platform flow does NOT use OLM to install these two
operators. Standalone OLM remains a separate entry point in their repositories;
do not enable both managers over the same resources.

Image versions come from ansible/vars/images.yml, with recorded Apsara build
versions/digests taking precedence when applicable. Do not use historical
v0.1.0 or CSI-driver version tags as operator version overrides. Controller
Secrets are serialized to oc apply stdin with no_log, never interpolated into
shell arguments. Do not copy earlier --from-literal examples for automation.

Phase 08 also handles OADP when oadp_enabled is configured, using the subscription,
credentials and DPA templates. Provide the bucket, endpoint and credentials in
configuration; do not apply placeholder credential YAML from old guides.
The default post-install scope depends on those feature flags.

## Check after installation

Use the target cluster kubeconfig on the deploy host. Skip the CSI commands
when CSI is unmanaged. Compare the manager images with the selected tags or
the recorded mirror digests.

```sh
oc -n capi-system get deployment capi-controller-manager
oc -n capa-system rollout status deployment/capa-controller-manager --timeout=180s
oc -n capa-system get deployment capa-controller-manager -o jsonpath='{.spec.template.spec.containers[*].image}{"\n"}'
oc -n alibaba-cloud-csi-operator-system rollout status deployment/alibaba-cloud-csi-operator-controller-manager --timeout=180s
oc -n alibaba-cloud-csi-operator-system get deployment alibaba-cloud-csi-operator-controller-manager -o jsonpath='{.spec.template.spec.containers[*].image}{"\n"}'
oc get alibabacloudcsidriver cluster -o yaml
oc get machines.cluster.x-k8s.io -A
oc get nodes
```

Check workload rollout status and observedGeneration as well as pod presence.
The sibling CSI maintenance release reports actual workload readiness, so a
newly created CR can remain Progressing while drivers start. Run
playbooks/13-csi-smoke.yml separately for real PVC/snapshot/NAS acceptance;
playbooks/14-ccm-smoke.yml and 15-ccm-dataplane.yml cover LB control/data paths.
These tests create cloud resources; follow their cleanup output.

## Upgrade and recovery

[CAPI-UPGRADES](CAPI-UPGRADES.md) describes the retained CVO override limitation,
original override backup, concurrency checks and guarded restoration playbook.
Do not delete CAPI objects or CSI CRs to force an upgrade. Use the sibling
RESOURCE-IDENTITY and OPERATIONS guides for their component-specific acceptance.

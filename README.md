## Dormouse-k8s-operator

A Kubernetes operator that puts old preview namespaces to sleep before deleting them.

Written in Python with [Kopf](https://kopf.readthedocs.io). 

### How it works

![Dormouse lifecycle](docs/lifecycle.svg)

Sleeping scales Deployments and StatefulSets to zero and remembers the replica counts. Before deleting, Dormouse saves the namespace's manifests.

### Demo

#### Sleep and wake

Dormouse scales an old preview namespace to zero, then restores its replicas when the owner wakes it.

![Replicas going to zero and back](docs/sleep-wake.png)

#### Policy denial

The admission policy stops the operator's account from deleting a namespace that has not opted in.

![API server refusing to delete the payments namespace](docs/policy-denial.png)

### Safety

- **Opt-in:** only namespaces that match the policy and have `dormouse.internal/enabled=true`.
- **Dry run by default:** it logs what it would do and changes nothing.
- **Least-privilege RBAC:** no wildcards and no access to Secrets.
- **Admission policies:** the API server blocks the operator from changing namespaces that have not opted in.
- **Volumes:** a namespace with persistent volume claims is never deleted.
- **Container:** non-root, read-only root filesystem, no added capabilities.

### Requirements

Kubernetes 1.30 or newer, Docker, kind, kubectl and Python 3.

### Quick start

```bash
kind create cluster --name dormouse
kubectl apply -f crd.yaml
kubectl apply -f rule.yaml
docker build -t dormouse:0.1 .
kind load docker-image dormouse:0.1 --name dormouse
kubectl apply -f rbac.yaml -f policy.yaml -f deploy.yaml
kubectl -n dormouse-system logs deploy/dormouse -f
```

### Try it

```bash
kubectl create ns pr-101
kubectl label ns pr-101 env=preview dormouse.internal/enabled=true
kubectl -n pr-101 create deployment web --image=nginx --replicas=3

# Short timings, for a demo only
kubectl patch hp previews --type=merge -p '{"spec":{"warnAfterHours":0,"sleepAfterWarnHours":0,"deleteAfterSleepHours":1,"dryRun":false}}'
kubectl -n pr-101 get deploy web -w

# Bring it back
kubectl annotate ns pr-101 dormouse.internal/wake=true
```

### Settings

| Field | Default | Meaning |
|---|---|---|
| `selector.matchLabels` | required | Which namespaces the policy covers |
| `warnAfterHours` | 48 | Age, or time since waking, before the warning |
| `sleepAfterWarnHours` | 24 | Time between warning and sleep |
| `deleteAfterSleepHours` | 336 | Time asleep before deletion |
| `dryRun` | true | Log only |

### Limits (a learning project)

- Age triggers the warning. Real activity is not detected.
- The warning is only an annotation, event and log line.
- DaemonSets, CronJobs and Jobs are not put to sleep.
- A GitOps tool with self-healing may undo the sleep.
- Backups hold manifests only, without Secrets or volume data, and there is no restore script.
- ConfigMaps in backups may contain sensitive values, so protect the backup volume.
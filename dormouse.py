import json
import os
from datetime import datetime, timezone
from pathlib import Path

import kopf
from kubernetes import client, config

PREFIX = "dormouse.internal/"
ENABLED = PREFIX + "enabled"
WARNED = PREFIX + "warned-at"
SLEPT = PREFIX + "slept-at"
WOKE = PREFIX + "woke-at"
WAKE = PREFIX + "wake"
REPLICAS = PREFIX + "replicas"
PROTECTED = {"default", "kube-system", "kube-public", "kube-node-lease",
             "dormouse-system"}
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "backups"))


@kopf.on.startup()
def connect(**_):
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()


def now():
    return datetime.now(timezone.utc)


def hours_since(stamp):
    if isinstance(stamp, str):
        stamp = datetime.fromisoformat(stamp)
    return (now() - stamp).total_seconds() / 3600


def annotate(name, changes):
    """A value of None removes the annotation."""
    client.CoreV1Api().patch_namespace(name, {"metadata": {"annotations": changes}})


def workloads(namespace):
    apps = client.AppsV1Api()
    for item in apps.list_namespaced_deployment(namespace).items:
        yield item, apps.patch_namespaced_deployment
    for item in apps.list_namespaced_stateful_set(namespace).items:
        yield item, apps.patch_namespaced_stateful_set


def sleep(namespace):
    for item, patch in workloads(namespace):
        if item.spec.replicas == 0:
            continue  # already asleep, so keep the saved count
        patch(item.metadata.name, namespace, {
            "metadata": {"annotations": {REPLICAS: str(item.spec.replicas)}},
            "spec": {"replicas": 0},
        })


def wake(namespace):
    for item, patch in workloads(namespace):
        saved = (item.metadata.annotations or {}).get(REPLICAS)
        if saved is None:
            continue
        patch(item.metadata.name, namespace, {
            "metadata": {"annotations": {REPLICAS: None}},
            "spec": {"replicas": int(saved)},
        })


def in_use(namespace):
    return any(item.spec.replicas for item, _ in workloads(namespace))


def has_volumes(namespace):
    claims = client.CoreV1Api().list_namespaced_persistent_volume_claim(namespace)
    return bool(claims.items)


def backup(namespace):
    """Saves manifests only: no Secrets and no volume data."""
    core, apps = client.CoreV1Api(), client.AppsV1Api()
    objects = {
        "deployments": apps.list_namespaced_deployment(namespace),
        "statefulsets": apps.list_namespaced_stateful_set(namespace),
        "services": core.list_namespaced_service(namespace),
        "configmaps": core.list_namespaced_config_map(namespace),
    }
    data = {k: client.ApiClient().sanitize_for_serialization(v)
            for k, v in objects.items()}
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    path = BACKUP_DIR / f"{namespace}-{now():%Y%m%d%H%M%S}.json"
    path.write_text(json.dumps(data, indent=2))
    return path


def next_action(annotations, created, spec):
    if WAKE in annotations:
        return "wake"
    if SLEPT in annotations:
        due = hours_since(annotations[SLEPT]) >= spec["deleteAfterSleepHours"]
        return "delete" if due else None
    if WARNED in annotations:
        due = hours_since(annotations[WARNED]) >= spec["sleepAfterWarnHours"]
        return "sleep" if due else None
    started = annotations.get(WOKE, created)
    return "warn" if hours_since(started) >= spec["warnAfterHours"] else None


def process(ns, spec, rule, logger):
    name = ns.metadata.name
    labels = ns.metadata.labels or {}
    if name in PROTECTED or labels.get(ENABLED) != "true":
        return
    if ns.status.phase == "Terminating":
        return
    annotations = ns.metadata.annotations or {}
    action = next_action(annotations, ns.metadata.creation_timestamp, spec)
    if action == "delete" and in_use(name):
        action = "reset"  # someone started it again while it was asleep
    if action is None:
        return
    if spec["dryRun"]:
        logger.info(f"[dry run] would {action} {name}")
        return

    stamp = now().isoformat()
    if action == "warn":
        annotate(name, {WARNED: stamp})
    elif action == "sleep":
        sleep(name)
        annotate(name, {SLEPT: stamp})
    elif action == "wake":
        wake(name)
        annotate(name, {WAKE: None, WARNED: None, SLEPT: None, WOKE: stamp})
    elif action == "reset":
        annotate(name, {WARNED: None, SLEPT: None, WOKE: stamp})
    elif action == "delete":
        if has_volumes(name):
            logger.warning(f"holding {name}: it has volume claims")
            return
        path = backup(name)  # if this fails, nothing is deleted
        logger.info(f"backed up {name} to {path}")
        client.CoreV1Api().delete_namespace(name)
    kopf.info(rule, reason="Dormouse", message=f"{action}: {name}")
    logger.info(f"{action}: {name}")


@kopf.timer("dormouse.internal", "v1", "hibernationpolicies", interval=60)
def reconcile(spec, body, logger, **_):
    selector = ",".join(f"{k}={v}" for k, v in spec["selector"]["matchLabels"].items())
    namespaces = client.CoreV1Api().list_namespace(label_selector=selector)
    for ns in namespaces.items:
        try:
            process(ns, spec, body, logger)
        except client.ApiException as error:
            logger.error(f"{ns.metadata.name}: {error.status} {error.reason}")
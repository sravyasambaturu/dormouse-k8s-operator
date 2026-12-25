from datetime import timedelta

import importlib.util

spec_ = importlib.util.spec_from_file_location("dormouse_operator", "dormouse.py")
op = importlib.util.module_from_spec(spec_)
spec_.loader.exec_module(op)

RULE = {"warnAfterHours": 48, "sleepAfterWarnHours": 24, "deleteAfterSleepHours": 336}


def ago(hours):
    return (op.now() - timedelta(hours=hours)).isoformat()


def test_new_namespace_is_left_alone():
    assert op.next_action({}, ago(1), RULE) is None


def test_old_namespace_is_warned_first():
    assert op.next_action({}, ago(72), RULE) == "warn"


def test_sleeps_only_after_warning_period():
    assert op.next_action({op.WARNED: ago(1)}, ago(72), RULE) is None
    assert op.next_action({op.WARNED: ago(25)}, ago(99), RULE) == "sleep"


def test_deletes_only_after_long_sleep():
    assert op.next_action({op.SLEPT: ago(24)}, ago(99), RULE) is None
    assert op.next_action({op.SLEPT: ago(400)}, ago(500), RULE) == "delete"


def test_wake_wins_over_delete():
    notes = {op.SLEPT: ago(400), op.WAKE: "true"}
    assert op.next_action(notes, ago(500), RULE) == "wake"


def test_waking_restarts_the_clock():
    assert op.next_action({op.WOKE: ago(1)}, ago(500), RULE) is None


def test_restarted_namespace_is_not_deleted(monkeypatch):
    from types import SimpleNamespace as Obj

    calls = []
    monkeypatch.setattr(op, "in_use", lambda name: True)
    monkeypatch.setattr(op, "annotate", lambda name, changes: calls.append(changes))
    monkeypatch.setattr(op.kopf, "info", lambda *a, **k: None)
    ns = Obj(metadata=Obj(name="pr-1", labels={op.ENABLED: "true"},
                          annotations={op.SLEPT: ago(400)},
                          creation_timestamp=ago(500)),
             status=Obj(phase="Active"))
    log = Obj(info=lambda message: None)
    op.process(ns, dict(RULE, dryRun=False), {}, log)
    assert calls[0][op.SLEPT] is None

from concurrent.futures import ThreadPoolExecutor
from secrets import token_hex
from threading import Barrier, Event

import pytest

from app.core import Candidate
from app.store import Approval, Detect, Failure, Patch, Reply, Settings, Store


class Names:
    def detect(self, text, language):
        return [Candidate("PERSON", 0, len(text))]


def config(**kw):
    return Settings((token_hex(), token_hex()), **kw)


def race(*calls):
    barrier = Barrier(len(calls))

    def run(call):
        barrier.wait()
        try:
            return call()
        except Failure as e:
            return e.code

    with ThreadPoolExecutor(len(calls)) as pool:
        return list(pool.map(run, calls))


def test_races():
    store = Store(config(), Names())
    for i in range(20):
        r = store.detect("a", Detect(text="Test"))
        sid = r.session_id

        def approve():
            return store.approve("a", Approval(session_id=sid, version=1, approved=True))

        patch = Patch(version=1, decisions=[dict(entity_id="e1", action="redact")])
        a, p = race(approve, lambda: store.patch("a", sid, patch))
        if a == "STALE_VERSION":
            assert p.version == 2
            store.approve("a", Approval(session_id=sid, version=2, approved=True))
            version = 2
        else:
            assert a.text == r.preview and p == "INVALID_STATE"
            version = 1
        reply = Reply(session_id=sid, version=version, text="")
        result, _ = race(lambda: store.reply("a", reply), lambda: store.delete("a", sid))
        assert result == "SESSION_NOT_FOUND" or result.text == ""
        assert not store.sessions


def test_expiry_capacity():
    now = 0
    store = Store(config(max_active_sessions=2, max_sessions_per_owner=1), Names(), lambda: now)

    def create(owner):
        return store.detect(owner, Detect(text="Test"))

    sid = create("a").session_id
    with pytest.raises(Failure, match="CAPACITY"):
        create("a")
    create("b")
    with pytest.raises(Failure, match="CAPACITY"):
        create("c")
    now = 599.1
    assert store.patch("a", sid, Patch(version=1)).expires_in == 1
    now = 600
    with pytest.raises(Failure, match="SESSION_NOT_FOUND"):
        store.delete("a", sid)
    assert not store.sessions
    sid = create("a").session_id
    store.clock = iter([1199, 1200]).__next__
    with pytest.raises(Failure, match="SESSION_NOT_FOUND"):
        store.patch("a", sid, Patch(version=1))
    assert not store.sessions


def test_gate():
    started, release = Event(), Event()

    class Slow:
        def detect(self, *args):
            started.set()
            release.wait(5)
            return []

    store = Store(config(max_concurrent_detections=1), Slow())
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(store.detect, "a", Detect(text="Test"))
        assert started.wait(3)
        with pytest.raises(Failure, match="CAPACITY"):
            store.detect("b", Detect(text="Test"))
        release.set()
        task.result()


def test_capacity_rechecked_at_commit():
    both = Barrier(2)

    class Paired:
        def detect(self, *args):
            both.wait(timeout=4)
            return []

    store = Store(config(max_active_sessions=1), Paired())
    result = race(*(lambda: store.detect("a", Detect(text="Test")) for _ in range(2)))
    assert result.count("CAPACITY_EXCEEDED") == 1
    assert len(store.sessions) == 1


def test_purge_does_not_extend_live_records():
    now = 0
    store = Store(config(), Names(), lambda: now)
    first = store.detect("a", Detect(text="Test"))
    now = 10
    second = store.detect("a", Detect(text="Test"))
    now = 600
    store.cleanup()
    assert first.session_id not in store.sessions
    assert list(store.sessions) == [second.session_id]

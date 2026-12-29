"""Offene Verbindungen fuer API-Anfragen, paralleles Laden (plan_many) und Aufraeumen des Caches."""
import gzip
import http.client
import json
import os
import threading
import time
import unittest
from unittest import mock

import wfa_base
import wfa_core as core
import wfa_http
from helpers import OfflineCase, make_wow, write


class FakeResponse:
    def __init__(self, status=200, body=b"{}", headers=None, will_close=False):
        self.status, self._body, self._headers, self.will_close = status, body, headers or {}, will_close

    def read(self):
        return self._body

    def getheader(self, name, default=None):
        return self._headers.get(name, default)


class FakeConn:
    """Ersatz fuer HTTPSConnection: liefert vorbereitete Antworten oder Ausnahmen der Reihe nach."""
    made = []
    script = []

    def __init__(self, host, timeout=None, context=None):
        self.host, self.requests, self.closed = host, [], False
        FakeConn.made.append(self)

    def request(self, method, path, body=None, headers=None):
        self.requests.append((method, path, body, dict(headers or {})))
        step = FakeConn.script.pop(0)
        if isinstance(step, BaseException):
            raise step
        self._next = step

    def getresponse(self):
        return self._next

    def close(self):
        self.closed = True


class KeepAliveTests(OfflineCase):
    def setUp(self):
        super().setUp()
        wfa_http.close_connections()
        FakeConn.made, FakeConn.script = [], []
        for k in ("https_proxy", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
            os.environ.pop(k, None)     # OfflineCase stellt die Umgebung danach wieder her
        p = mock.patch.object(http.client, "HTTPSConnection", FakeConn)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(wfa_http.close_connections)

    def test_connection_is_reused(self):
        FakeConn.script = [FakeResponse(body=b'{"a": 1}'), FakeResponse(body=b'{"a": 2}')]
        self.assertEqual(wfa_http.http_json("https://api.curseforge.com/v1/x?y=1"), {"a": 1})
        self.assertEqual(wfa_http.http_json("https://api.curseforge.com/v1/z", body={"ids": [1]}), {"a": 2})
        self.assertEqual(len(FakeConn.made), 1)
        (m1, p1, b1, h1), (m2, p2, b2, h2) = FakeConn.made[0].requests
        self.assertEqual((m1, p1, b1), ("GET", "/v1/x?y=1", None))
        self.assertEqual((m2, p2, json.loads(b2)), ("POST", "/v1/z", {"ids": [1]}))
        self.assertEqual(h1["Accept-Encoding"], "gzip")
        self.assertEqual(h2["Content-Type"], "application/json")
        self.assertIn("User-Agent", h1)

    def test_gzip_response(self):
        FakeConn.script = [FakeResponse(body=gzip.compress(b'{"ok": true}'), headers={"Content-Encoding": "gzip"})]
        self.assertEqual(wfa_http.http_json("https://api.curseforge.com/v1/x"), {"ok": True})

    def test_stale_connection_is_retried_once(self):
        FakeConn.script = [FakeResponse(), http.client.RemoteDisconnected("weg"), FakeResponse(body=b'{"n": 2}')]
        wfa_http.http_json("https://api.curseforge.com/a")
        self.assertEqual(wfa_http.http_json("https://api.curseforge.com/b"), {"n": 2})
        self.assertEqual(len(FakeConn.made), 2)
        self.assertTrue(FakeConn.made[0].closed)

    def test_fresh_connection_error_is_not_retried(self):
        FakeConn.script = [ConnectionResetError("weg")]
        with self.assertRaises(core.ApiError) as cm:
            wfa_http.http_json("https://api.curseforge.com/a")
        self.assertEqual(cm.exception.kind, "net")
        self.assertEqual(len(FakeConn.made), 1)

    def test_will_close_is_not_pooled(self):
        FakeConn.script = [FakeResponse(will_close=True), FakeResponse()]
        wfa_http.http_json("https://api.curseforge.com/a")
        wfa_http.http_json("https://api.curseforge.com/b")
        self.assertEqual(len(FakeConn.made), 2)
        self.assertTrue(FakeConn.made[0].closed)

    def test_http_errors_are_mapped(self):
        FakeConn.script = [FakeResponse(status=403), FakeResponse(status=404), FakeResponse(status=403)]
        with self.assertRaises(core.ApiError) as cm:
            wfa_http.http_json("https://api.curseforge.com/a")
        self.assertEqual(cm.exception.kind, "forbidden")
        with self.assertRaises(core.ApiError) as cm:
            wfa_http.http_json("https://api.curseforge.com/b")
        self.assertEqual((cm.exception.kind, cm.exception.code), ("http", 404))
        with self.assertRaises(core.ApiError) as cm:
            wfa_http.http_json("https://api.github.com/c")
        self.assertEqual(cm.exception.kind, "rate")

    def test_redirect_falls_back_to_urllib(self):
        FakeConn.script = [FakeResponse(status=302)]
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b'{"via": "urllib"}'
        with mock.patch.object(wfa_http, "_open", return_value=resp) as op:
            self.assertEqual(wfa_http.http_json("https://github.com/x/y/releases/download/v1/release.json"),
                             {"via": "urllib"})
        op.assert_called_once()

    def test_proxy_uses_urllib(self):
        os.environ["https_proxy"] = "http://proxy.invalid:3128"
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b"{}"
        with mock.patch.object(wfa_http, "_open", return_value=resp) as op:
            wfa_http.http_json("https://api.curseforge.com/a")
        op.assert_called_once()
        self.assertEqual(FakeConn.made, [])

    def test_idle_connections_expire(self):
        FakeConn.script = [FakeResponse(), FakeResponse()]
        wfa_http.http_json("https://api.curseforge.com/a")
        with mock.patch.object(wfa_http.time, "monotonic", return_value=time.monotonic() + wfa_http._POOL_IDLE + 1):
            wfa_http.http_json("https://api.curseforge.com/b")
        self.assertEqual(len(FakeConn.made), 2)
        self.assertTrue(FakeConn.made[0].closed)


class PlanManyTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.mgr = core.Manager(addons_dir=make_wow(self.tmp))

    def test_order_errors_and_parallelism(self):
        lock, running, peak = threading.Lock(), [0], [0]

        def job(i):
            def fn():
                with lock:
                    running[0] += 1
                    peak[0] = max(peak[0], running[0])
                time.sleep(0.05)
                with lock:
                    running[0] -= 1
                if i == 2:
                    raise core.ApiError("kaputt", "download")
                return f"plan{i}"
            return fn
        planners = [(f"P{i}", job(i), i) for i in range(6)]
        with mock.patch.object(self.mgr, "discard"):
            plans, errs = self.mgr.plan_many(planners, workers=3)
        self.assertEqual(plans, ["plan0", "plan1", "plan3", "plan4", "plan5"])
        self.assertEqual([(n, c) for n, _e, c in errs], [("P2", 2)])
        self.assertEqual(errs[0][1].kind, "download")
        self.assertEqual(peak[0], 3)

    def test_cancel_skips_unstarted(self):
        started = []

        def fn(i):
            def run():
                started.append(i)
                self.mgr.dl_cancel.set()
                return i
            return run
        plans, errs = self.mgr.plan_many([(str(i), fn(i), None) for i in range(4)], workers=1)
        self.assertEqual(plans, [0])
        self.assertEqual(started, [0])
        self.assertEqual([e.kind for _n, e, _c in errs], ["cancel"] * 3)

    def test_before_after_hooks_run_in_worker(self):
        seen = []
        main = threading.get_ident()
        plans, _errs = self.mgr.plan_many([("a", lambda: 1, None)],
                                          before=lambda i: seen.append(("before", i, threading.get_ident() != main)),
                                          after=lambda i: seen.append(("after", i, threading.get_ident() != main)))
        self.assertEqual(plans, [1])
        self.assertEqual(seen, [("before", 0, True), ("after", 0, True)])

    def test_empty(self):
        self.assertEqual(self.mgr.plan_many([]), ([], []))

    def test_interrupt_discards_finished_plans(self):
        class Plan:
            pass
        done = Plan()
        discarded = []
        with mock.patch.object(self.mgr, "discard", side_effect=discarded.append), \
                mock.patch("concurrent.futures.Future.result", side_effect=[None, KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                self.mgr.plan_many([("ok", lambda: done, None), ("x", lambda: 2, None)], workers=1)
        self.assertIn(done, discarded)
        self.assertFalse(self.mgr.dl_cancel.is_set())


class CleanupCacheTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.mgr = core.Manager(addons_dir=make_wow(self.tmp))
        self.cache = self.mgr.paths.cache

    @staticmethod
    def age(path, seconds):
        t = time.time() - seconds
        os.utime(path, (t, t))

    def test_old_staging_removed_fresh_kept(self):
        old = self.cache / "stage-alt"
        new = self.cache / "stage-neu"
        write(old / "download.zip", "x")
        write(new / "download.zip", "x")
        other = write(self.cache / "filehash.json", "{}")
        self.age(old, wfa_base.STAGE_MAX_AGE + 60)
        self.age(other, wfa_base.STAGE_MAX_AGE + 60)
        self.mgr.cleanup_cache()
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
        self.assertTrue(other.exists())

    def test_images_pruned_by_age_and_size(self):
        img = self.cache / "img"
        stale = write(img / "alt.png", b"x")
        self.age(stale, wfa_base.IMAGE_CACHE_DAYS * 86400 + 60)
        tmp = write(img / "halb.png.tmp", b"x")
        self.age(tmp, 7200)
        a = write(img / "a.png", b"x" * 600)
        b = write(img / "b.png", b"x" * 600)
        self.age(a, 3000)     # am laengsten nicht gebraucht
        self.age(b, 10)
        with mock.patch("wfa_plan.IMAGE_CACHE_MAX", 1000):
            self.mgr.cleanup_cache()
        self.assertEqual(sorted(p.name for p in img.iterdir()), ["b.png"])

    def test_cache_hit_marks_image_used(self):
        url = "https://media.forgecdn.net/avatars/1/logo.png"
        import hashlib
        dest = write(self.cache / "img" / (hashlib.sha1(url.encode()).hexdigest() + ".png"), b"png")
        self.age(dest, 5000)
        self.assertEqual(self.mgr.fetch_image(url), dest)
        self.assertLess(time.time() - dest.stat().st_mtime, 100)

    def test_missing_cache_is_fine(self):
        self.assertEqual(self.mgr.cleanup_cache(), 0)


class SnapshotCompressionTests(OfflineCase):
    def test_fast_compression_level(self):
        import tarfile
        import wfa_snapshot
        src = self.tmp / "src"
        write(src / "A" / "a.lua", "x" * 1000)
        with mock.patch.object(tarfile, "open", wraps=tarfile.open) as op:
            wfa_snapshot._pack(src, self.tmp / "out.tar.gz")
        self.assertEqual(op.call_args.kwargs.get("compresslevel"), 1)
        with tarfile.open(self.tmp / "out.tar.gz") as tf:
            self.assertIn("A/a.lua", tf.getnames())


if __name__ == "__main__":
    unittest.main()

"""Addon-Pakete: Lesen, Quellen (gemockt), Abgleich, Anwenden, Stash-Rundlauf, Starterpakete, Veroeffentlichen."""
import json
import os
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import wfa_packs as P
import wfa_wago as W
from helpers import OfflineCase, make_addon, make_wow, write
from test_wago import REMOTE, SV, FakeHttp
from wfa_base import ApiError
from wfa_bugs import parse_lua_assignments

PACK = {
    "format": "wfa-pack-1", "id": "Gilde-Test", "name": "Gilde Test", "description": "Für alle", "author": "Leitung",
    "updated": "2026-12-01", "roles": ["raid", "unbekannt"], "zusatz": {"egal": 1},
    "addons": [
        {"id": "cf:3358", "name": "DBM", "why": "Bosswarnungen"},
        {"id": "wowi:24165", "name": "TSM", "optional": True},
        {"id": "gh:Owner/Repo", "name": "Repo", "channel": "beta", "optional": True},
    ],
    "weakauras": [{"wago": "https://wago.io/NeueAura1/4", "name": "Neue Aura", "why": "Pflicht"},
                  {"wago": "Opt0001", "name": "Optional", "optional": True}],
}


def text(**over):
    d = dict(PACK)
    d.update(over)
    return json.dumps(d)


class FakePackHttp:
    def __init__(self, body, etag='"e1"'):
        self.body, self.etag, self.calls, self.fail = body, etag, [], None

    def get(self, url, etag=None):
        self.calls.append((url, etag))
        if self.fail:
            raise self.fail
        if etag and etag == self.etag:
            return 304, "", etag
        return 200, self.body, self.etag


class FakeMgr:
    """Nur die Teile des Managers, die wfa_packs braucht."""

    def __init__(self, addons, wtf, home):
        self.addons_dir, self._wtf = addons, wtf
        self.paths = SimpleNamespace(config_dir=home, cache=home / "cache")
        self._installed_ids, self._installed_wi, self._installed_gh = set(), set(), set()
        self.running, self.strong = False, set()
        self.applied, self.discarded, self.scans, self.fail_plan = [], [], 0, set()

    def wtf_dir(self):
        return self._wtf

    def log(self, s):
        pass

    def scan(self):
        self.scans += 1

    def wow_running(self):
        return self.running

    def import_candidate(self, it):
        return SimpleNamespace(**it)

    def plan_candidate(self, cand, channel=None):
        if cand.source in self.fail_plan:
            raise ApiError("kein Download", "http")
        return SimpleNamespace(key=cand.source, name=cand.name, channel=channel,
                               needs_strong_confirm=cand.source in self.strong)

    def plan_many(self, planners):
        plans, errs = [], []
        for name, fn, it in planners:
            try:
                plans.append(fn())
            except Exception as e:  # noqa: BLE001
                errs.append((name, e, it))
        return plans, errs

    def resolve_deps(self, plans, cf_only=False):
        return []

    def apply(self, plans):
        out = []
        for p in plans:
            self.applied.append(p.key)
            kind, ident = p.key.split(":", 1)
            {"cf": lambda: self._installed_ids.add(int(ident)), "wi": lambda: self._installed_wi.add(ident),
             "gh": lambda: self._installed_gh.add(ident.lower())}[kind]()
            out.append(SimpleNamespace(key=p.key, name=p.name, ok=True, message="installiert"))
        return out

    def discard(self, plan):
        self.discarded.append(plan.key)

    def export_data(self, pkgs):
        return dict(packages=[dict(source=s, name=n) for s, n in pkgs])


class PackCase(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.wtf = self.addons.parent.parent / "WTF"
        self.mgr = FakeMgr(self.addons, self.wtf, self.wfa_home)

    def with_fork(self):
        make_addon(self.addons, "WeakAuras")
        write(self.wtf / "Account" / "ACC1" / "SavedVariables" / "WeakAuras.lua", SV)


class ParserTests(PackCase):
    def test_valid_and_normalized(self):
        p = P.parse_pack(text(), "x")
        self.assertEqual((p.id, p.name, p.author, p.updated, p.roles), ("gilde-test", "Gilde Test", "Leitung", "2026-12-01", ["raid"]))
        self.assertEqual([a.source for a in p.addons], ["cf:3358", "wi:24165", "gh:Owner/Repo"])
        self.assertEqual([a.optional for a in p.addons], [False, True, True])
        self.assertEqual(p.addons[2].channel, "beta")
        self.assertEqual([a.wago for a in p.auras], ["NeueAura1", "Opt0001"])
        self.assertEqual(p.auras[0].ident, "wa:NeueAura1")
        self.assertEqual(p.origin, "x")

    def test_broken_inputs(self):
        for bad in ("", "   ", "{kaputt", "[1,2]", "Hallo Welt", json.dumps({"format": "x"}),
                    text(addons=[], weakauras=[]), text(addons="cf:1"), text(addons=[{"id": "cf:abc"}]),
                    text(addons=[{"id": "cf:1", "optional": "ja"}]), text(addons=[5]), text(name=5), text(name=""),
                    text(weakauras=[{"wago": "http://evil.example/x y"}]), text(addons=[{"id": "cf:1", "channel": "x"}]),
                    text(roles="raid")):
            with self.assertRaises(ApiError, msg=bad):
                P.parse_pack(bad)

    def test_newer_format_and_size(self):
        with self.assertRaises(ApiError) as c:
            P.parse_pack(text(format="wfa-pack-2"))
        self.assertIn("aktualisiere", str(c.exception))
        with self.assertRaises(ApiError) as c:
            P.parse_pack(text(description="x" * (256 * 1024)))
        self.assertIn("zu groß", str(c.exception))

    def test_wfa1_and_export_json(self):
        p = P.parse_pack("WFA1 cf:18808 cf:4646@beta gh:o/r wowi:5")
        self.assertEqual([a.source for a in p.addons], ["cf:18808", "cf:4646", "gh:o/r", "wi:5"])
        self.assertTrue(all(not a.optional for a in p.addons))
        self.assertEqual((p.addons[1].channel, p.auras), ("beta", []))
        q = P.parse_pack(json.dumps({"format": 1, "packages": [{"source": "cf:1", "name": "A"}]}))
        self.assertEqual(q.addons[0].source, "cf:1")

    def test_duplicates_required_wins(self):
        p = P.parse_pack(text(addons=[{"id": "cf:1", "optional": True}, {"id": "CF:1"}]))
        self.assertEqual([(a.source, a.optional) for a in p.addons], [("cf:1", False)])

    def test_wago_forms(self):
        self.assertEqual(P.norm_wago("https://wago.io/AbC123/9"), "AbC123")
        self.assertEqual(P.norm_wago("wago.io/weakauras/AbC123"), "AbC123")
        self.assertEqual(P.norm_wago("AbC123"), "AbC123")
        self.assertIsNone(P.norm_wago("https://example.com/AbC123"))
        self.assertIsNone(P.norm_wago(""))


class SourceTests(PackCase):
    def test_http_rejected_https_ok(self):
        with self.assertRaises(ApiError) as c:
            P.normalize_source("http://example.com/p.json")
        self.assertIn("https", str(c.exception))
        self.assertEqual(P.normalize_source("https://example.com/p.json"), ("url", "https://example.com/p.json"))
        with self.assertRaises(ApiError):
            P.normalize_source("ftp://example.com/p.json")

    def test_conversions(self):
        gid = "0123456789abcdef0123"
        self.assertEqual(P.normalize_source(f"https://gist.github.com/user/{gid}")[1],
                         f"https://gist.githubusercontent.com/user/{gid}/raw")
        self.assertEqual(P.normalize_source("gist.github.com/user/" + gid)[1], f"https://gist.githubusercontent.com/user/{gid}/raw")
        self.assertEqual(P.normalize_source("https://github.com/o/r/blob/main/packs/a.json?plain=1")[1],
                         "https://raw.githubusercontent.com/o/r/main/packs/a.json")
        self.assertEqual(P.normalize_source("https://github.com/o/r/raw/main/a.json")[1],
                         "https://raw.githubusercontent.com/o/r/main/a.json")
        with self.assertRaises(ApiError):
            P.normalize_source("https://github.com/o/r")

    def test_local_file_and_missing(self):
        f = write(self.tmp / "pack.json", text())
        self.assertEqual(P.normalize_source(str(f)), ("path", str(f)))
        self.assertEqual(P.normalize_source(f.as_uri())[0], "path")
        with self.assertRaises(ApiError):
            P.normalize_source(str(self.tmp / "nichts.json"))

    def test_redirect_to_http_refused(self):
        h = P._HttpsOnly()
        req = urllib.request.Request("https://example.com/a")
        with self.assertRaises(ApiError):
            h.redirect_request(req, None, 302, "x", {}, "http://example.com/b")
        self.assertIsNotNone(h.redirect_request(req, None, 302, "x", {}, "https://example.com/b"))


class FetchTests(PackCase):
    def test_etag_cache_and_six_hours(self):
        http = FakePackHttp(text())
        sub = P.add_sub(self.mgr, "https://example.com/p.json", http=http)
        self.assertEqual((len(http.calls), sub["name"], sub["etag"]), (1, "Gilde Test", '"e1"'))
        cur = P.get_sub(self.mgr, "https://example.com/p.json")
        t0 = cur["last_fetch"]
        # innerhalb von 6 h: kein Abruf
        f = P.fetch_sub(self.mgr, cur, http=http, now=t0 + 3600)
        self.assertEqual((len(http.calls), f.fetched, f.pack.name), (1, False, "Gilde Test"))
        # danach: bedingter Abruf mit ETag, 304 -> Zwischenspeicher
        f = P.fetch_sub(self.mgr, cur, http=http, now=t0 + P.REFRESH_S + 1)
        self.assertEqual(http.calls[-1], ("https://example.com/p.json", '"e1"'))
        self.assertEqual((f.fetched, f.changed, f.pack.name), (False, False, "Gilde Test"))
        # manuell jederzeit
        P.fetch_sub(self.mgr, cur, force=True, http=http, now=t0 + 5)
        self.assertEqual(len(http.calls), 3)

    def test_change_detected_and_bad_update_keeps_last_good(self):
        http = FakePackHttp(text())
        P.add_sub(self.mgr, "https://example.com/p.json", http=http)
        key = "https://example.com/p.json"
        http.body, http.etag = text(name="Neu"), '"e2"'
        f = P.fetch_sub(self.mgr, P.get_sub(self.mgr, key), force=True, http=http)
        self.assertTrue(f.changed)
        self.assertEqual(f.pack.name, "Neu")
        http.body, http.etag = "{kaputt", '"e3"'
        f = P.fetch_sub(self.mgr, P.get_sub(self.mgr, key), force=True, http=http)
        self.assertEqual((f.pack.name, bool(f.error)), ("Neu", True))

    def test_network_error_uses_cache_or_raises(self):
        http = FakePackHttp(text())
        P.add_sub(self.mgr, "https://example.com/p.json", http=http)
        http.fail = ApiError("Netzwerkfehler", "net")
        f = P.fetch_sub(self.mgr, P.get_sub(self.mgr, "https://example.com/p.json"), force=True, http=http)
        self.assertEqual((f.pack.name, bool(f.error)), ("Gilde Test", True))
        with self.assertRaises(ApiError):
            P.add_sub(self.mgr, "https://example.com/zwei.json", http=http)

    def test_add_rejects_invalid_and_http(self):
        with self.assertRaises(ApiError):
            P.add_sub(self.mgr, "https://example.com/p.json", http=FakePackHttp("Quatsch"))
        self.assertEqual(P.list_subs(self.mgr), [])
        with self.assertRaises(ApiError):
            P.add_sub(self.mgr, "http://example.com/p.json", http=FakePackHttp(text()))

    def test_local_file_sub_and_settings_roundtrip(self):
        f = write(self.tmp / "sync" / "pack.json", text())
        sub = P.add_sub(self.mgr, str(f))
        self.assertEqual((sub["path"], sub["mode"], sub["approved"]), (str(f), "notify", []))
        self.assertEqual(P.add_sub(self.mgr, str(f))["path"], str(f))            # kein Doppel
        self.assertEqual(len(P.list_subs(self.mgr)), 1)
        # unbekannte Felder bleiben
        path = self.wfa_home / "packs.json"
        data = json.loads(path.read_text())
        data["zukunft"] = {"x": 1}
        data["subs"][0]["extra"] = 7
        path.write_text(json.dumps(data))
        P.set_mode(self.mgr, str(f), "notify")
        P.set_declined(self.mgr, str(f), ["wa:Opt0001", "cf:1"])
        data = json.loads(path.read_text())
        self.assertEqual((data["zukunft"], data["subs"][0]["extra"], data["subs"][0]["mode"]), ({"x": 1}, 7, "notify"))
        self.assertEqual(data["subs"][0]["declined"], ["cf:1", "wa:Opt0001"])
        write(f, text(name="Geändert"))
        f2 = P.fetch_sub(self.mgr, P.get_sub(self.mgr, str(f)))
        self.assertEqual((f2.pack.name, f2.changed), ("Geändert", True))
        P.remove_sub(self.mgr, str(f))
        self.assertEqual(P.list_subs(self.mgr), [])
        self.assertTrue(f.is_file())                                                # die Datei selbst bleibt


class StatusApplyTests(PackCase):
    def setUp(self):
        super().setUp()
        self.pack = P.parse_pack(text(), "https://example.com/p.json")
        P.add_sub(self.mgr, self.pack.origin, http=FakePackHttp(text()))

    def states(self, pack=None):
        return {r.ident: r.state for r in P.status(self.mgr, pack or self.pack).rows}

    def test_status_states(self):
        self.mgr._installed_ids.add(3358)
        P.set_declined(self.mgr, self.pack.origin, ["wi:24165"])
        s = self.states()
        self.assertEqual((s["cf:3358"], s["wi:24165"], s["gh:Owner/Repo"]), ("installed", "declined", "missing"))
        self.assertEqual(s["wa:NeueAura1"], "fork_missing")                      # kein Fork
        self.with_fork()
        s = self.states()
        self.assertEqual((s["wa:NeueAura1"], s["wa:Opt0001"]), ("missing", "missing"))
        st = P.status(self.mgr, self.pack)
        self.assertEqual([r.ident for r in st.missing_required], ["wa:NeueAura1"])

    def test_not_listed_anymore_is_only_shown(self):
        self.mgr._installed_ids.update({3358, 99})
        P.update_state(self.wfa_home, lambda d: d["subs"][0].__setitem__("installed", [{"id": "cf:99", "name": "Alt"}, {"id": "cf:3358", "name": "DBM"}]))
        st = P.status(self.mgr, self.pack)
        self.assertEqual([(r.ident, r.name) for r in st.unlisted], [("cf:99", "Alt")])
        self.mgr._installed_ids.discard(99)                                       # inzwischen weg: keine Zeile mehr
        self.assertEqual(P.status(self.mgr, self.pack).unlisted, [])

    def test_apply_installs_required_only_and_records(self):
        r = P.apply(self.mgr, self.pack, log=lambda s: None)
        self.assertEqual(self.mgr.applied, ["cf:3358"])                           # optional nur auf Wunsch
        self.assertEqual(sorted(self.mgr.discarded), ["cf:3358"])
        self.assertEqual([(i.ident, i.status) for i in r.items if i.kind == "addon"], [("cf:3358", "ok")])
        self.assertIn("cf:3358", [x["id"] for x in P.get_sub(self.mgr, self.pack.origin)["installed"]])
        r = P.apply(self.mgr, self.pack, include_optional={"wi:24165"})
        self.assertEqual(self.mgr.applied, ["cf:3358", "wi:24165"])
        self.assertEqual(r.count("error"), 0)
        self.assertEqual([i.status for i in r.items if i.kind == "aura"], ["skipped"])      # kein Fork, kein Netz

    def test_apply_never_while_wow_runs(self):
        self.mgr.running = True
        r = P.apply(self.mgr, self.pack)
        self.assertEqual((self.mgr.applied, self.mgr.discarded), ([], []))
        self.assertEqual([i.status for i in r.items if i.kind == "addon"], ["skipped"])
        self.assertIn("WoW läuft", next(i for i in r.items if i.kind == "addon").message)

    def test_apply_starts_midway_wow_check(self):
        calls = iter([False, True, True])
        self.mgr.wow_running = lambda: next(calls, True)
        P.apply(self.mgr, self.pack)
        self.assertEqual(self.mgr.applied, [])
        self.assertEqual(self.mgr.discarded, ["cf:3358"])                         # Plan wird trotzdem verworfen

    def test_strong_confirm_and_errors_skip(self):
        self.mgr.strong.add("cf:3358")
        r = P.apply(self.mgr, self.pack, include_optional={"gh:Owner/Repo"})
        self.mgr.fail_plan.add("gh:Owner/Repo")
        self.assertEqual(self.mgr.applied, ["gh:Owner/Repo"])
        self.assertTrue(any(i.status == "skipped" and "Bestätigung" in i.message for i in r.items))
        self.mgr.fail_plan.add("wi:24165")
        r = P.apply(self.mgr, self.pack, include_optional={"wi:24165"})
        self.assertTrue(any(i.status == "error" and i.ident == "wi:24165" for i in r.items))

    def test_never_deletes(self):
        make_addon(self.addons, "Altes", version="1")
        before = sorted(p.name for p in self.addons.iterdir())
        P.apply(self.mgr, self.pack, include_optional={"wi:24165"})
        P.update_state(self.wfa_home, lambda d: d["subs"][0].__setitem__("installed", [{"id": "cf:99", "name": "Altes"}]))
        P.apply(self.mgr, P.parse_pack(text(addons=[{"id": "cf:3358"}], weakauras=[]), self.pack.origin))
        self.assertEqual(sorted(p.name for p in self.addons.iterdir()), before)


class StashTests(PackCase):
    REMOTE = dict(REMOTE, NeueAura1={"name": "Neue Aura", "username": "Autor", "version": 4, "versionString": "2.0"})
    STRINGS = {"AbCdEf123": "!WA:2!abc", "NeueAura1": "!WA:2!neu"}

    def setUp(self):
        super().setUp()
        self.with_fork()
        self.pack = P.parse_pack(text(addons=[{"id": "cf:1"}]), "https://example.com/p.json")
        self.mgr._installed_ids.add(1)
        self.http = FakeHttp(self.REMOTE, self.STRINGS)

    def stash_in_lua(self):
        data, ok = parse_lua_assignments((self.addons / "WeakAurasCompanion" / "data.lua").read_text("utf-8"))
        self.assertTrue(ok)
        return data["WeakAurasCompanionData"]["WeakAuras"]["stash"]

    def test_apply_writes_stash_and_later_run_keeps_it(self):
        r = P.apply(self.mgr, self.pack, wago_http=self.http)
        a = [i for i in r.items if i.kind == "aura"]
        self.assertEqual([(i.ident, i.status) for i in a], [("wa:NeueAura1", "ok")])
        e = self.stash_in_lua()["NeueAura1"]
        self.assertEqual((e["name"], e["author"], e["encoded"], e["wagoVersion"], e["wagoSemver"], e["source"]),
                         ("Neue Aura", "Autor", "!WA:2!neu", "4", "2.0", "Wago"))
        self.assertEqual(self.states_of("wa:NeueAura1"), "queued")
        # spaeterer Lauf (Update-Pruefung) behaelt den Stash, Updates kommen dazu
        res = W.run(self.mgr, apply=True, http=FakeHttp(self.REMOTE, self.STRINGS))
        self.assertTrue(res.wrote)
        text_ = (self.addons / "WeakAurasCompanion" / "data.lua").read_text("utf-8")
        self.assertIn("NeueAura1", self.stash_in_lua())
        self.assertIn('["AbCdEf123"] = {', text_)
        # eine Aufruferin ohne Stash-Wissen (write_companion ohne stash) laesst ihn ebenfalls stehen
        p = W.detect(self.addons, self.wtf)[0]
        W.write_companion(p, [], self.addons, 16001)
        self.assertIn("NeueAura1", self.stash_in_lua())

    def states_of(self, ident):
        return {r.ident: r.state for r in P.status(self.mgr, self.pack).rows}[ident]

    def test_installed_aura_falls_out(self):
        P.apply(self.mgr, self.pack, wago_http=self.http)
        sv = self.wtf / "Account" / "ACC1" / "SavedVariables" / "WeakAuras.lua"
        write(sv, SV.replace('["Ohne URL"]', '["Neu"] = { ["id"] = "Neu", ["url"] = "https://wago.io/NeueAura1/4" },\n\t\t["Ohne URL"]'))
        res = W.run(self.mgr, apply=True, http=FakeHttp(self.REMOTE, self.STRINGS))
        self.assertTrue(res.wrote)
        self.assertEqual(self.stash_in_lua(), {})
        self.assertEqual(W.load_stash(self.wfa_home), {})
        self.assertEqual(self.states_of("wa:NeueAura1"), "installed")

    def test_wago_settings_keep_stash(self):
        P.apply(self.mgr, self.pack, wago_http=self.http)
        W.save_settings(self.wfa_home, {"auto_apply": True, "ignored": ["x"]})
        self.assertIn("NeueAura1", W.load_stash(self.wfa_home))
        self.assertEqual(W.load_settings(self.wfa_home), {"auto_apply": True, "ignored": ["x"]})

    def test_missing_aura_on_wago_is_error_not_crash(self):
        r = P.apply(self.mgr, self.pack, wago_http=FakeHttp({}, {}))
        a = [i for i in r.items if i.kind == "aura"]
        self.assertEqual([i.status for i in a], ["error"])
        self.assertFalse((self.addons / "WeakAurasCompanion" / "data.lua").exists())

    def test_no_fork_is_skipped(self):
        (self.wtf / "Account" / "ACC1" / "SavedVariables" / "WeakAuras.lua").unlink()
        r = P.apply(self.mgr, self.pack, wago_http=self.http)
        self.assertEqual([i.status for i in r.items if i.kind == "aura"], ["skipped"])


class BackgroundTests(PackCase):
    def test_check_subscriptions(self):
        http = FakePackHttp(text())
        P.add_sub(self.mgr, "https://example.com/p.json", http=http)
        ch = P.check_subscriptions(self.mgr, http=http)
        self.assertEqual([c.kind for c in ch], ["missing"])                       # 6-h-Takt: kein neuer Abruf
        self.assertEqual(len(http.calls), 1)
        self.assertIn("DBM", ch[0].names)
        http.body, http.etag = text(name="Gilde Test 2"), '"e2"'
        ch = P.check_subscriptions(self.mgr, force=True, http=http)
        self.assertEqual({c.kind for c in ch}, {"changed", "missing"})
        self.mgr._installed_ids.add(3358)
        self.assertEqual([c.kind for c in P.check_subscriptions(self.mgr, force=True, http=http)], [])   # ohne Fork keine Aura-Meldung

    def test_builtin_hint_only_after_first_time(self):
        self.assertEqual(P.new_builtin(self.mgr), [])
        data = json.loads((self.wfa_home / "packs.json").read_text())
        data["seen_builtin"].remove("starter-tank")
        (self.wfa_home / "packs.json").write_text(json.dumps(data))
        self.assertEqual([p.id for p in P.new_builtin(self.mgr)], ["starter-tank"])
        ch = P.check_subscriptions(self.mgr)
        self.assertEqual([c.kind for c in ch], ["builtin"])
        P.mark_builtin_seen(self.mgr)
        self.assertEqual(P.new_builtin(self.mgr), [])

    def test_check_reports_network_error(self):
        http = FakePackHttp(text())
        P.add_sub(self.mgr, "https://example.com/p.json", http=http)
        os.remove(P._cache_file(self.mgr, "https://example.com/p.json"))
        http.fail = ApiError("Netzwerkfehler (x)", "net")
        ch = P.check_subscriptions(self.mgr, force=True, http=http)
        self.assertEqual([c.kind for c in ch], ["error"])

    def test_auto_apply_only_required_only_when_wow_off(self):
        http = FakePackHttp(text())
        P.add_sub(self.mgr, "https://example.com/p.json", http=http)
        P.set_mode(self.mgr, "https://example.com/p.json", "auto")
        P.approve(self.mgr, P.parse_pack(text(), "https://example.com/p.json"), ["cf:3358@"])
        P.add_sub(self.mgr, "https://example.com/zwei.json", http=FakePackHttp(text(addons=[{"id": "cf:77"}], weakauras=[])))
        self.mgr.running = True
        self.assertEqual(P.auto_apply(self.mgr), [])
        self.assertEqual(self.mgr.applied, [])
        self.mgr.running = None                                                    # nicht feststellbar: nichts tun
        self.assertEqual(P.auto_apply(self.mgr), [])
        self.mgr.running = False
        done = P.auto_apply(self.mgr, wago_http=FakeHttp({}, {}))
        self.assertEqual(self.mgr.applied, ["cf:3358"])                            # nur Pflicht, nur das Abo mit „auto“
        self.assertEqual(done[0][0], "Gilde Test")

    def test_auto_apply_never_raises(self):
        self.mgr.paths = None
        self.assertEqual(P.auto_apply(self.mgr), [])


class StarterTests(OfflineCase):
    ALLOWED = {94855, 5422, 295182, 24541, 99982, 446096, 6273, 17809, 3358, 16442, 61284, 20697, 39928, 79879, 2154,
               1707971, 15226, 15564, 4558, 8025, 43975, 100547, 355497, 398385, 27470, 91970, 398735, 649417, 4646,
               6124, 26120, 350035, 1705762, 1711528, 498475, 20338, 14599, 334372, 1696795, 18808, 14154, 298842,
               327139, 2489, 13501, 1592, 13592, 15936, 7473, 14911, 489, 646134}

    def test_all_load(self):
        files = sorted((Path(__file__).resolve().parent.parent / "assets" / "packs").glob("*.json"))
        packs = P.starter_packs()
        self.assertEqual(len(files), 8)
        self.assertEqual(len(packs), len(files))               # keine Datei still uebersprungen
        for p in packs:
            self.assertTrue(4 <= len(p.addons) <= 8, p.id)
            self.assertTrue(any(not a.optional for a in p.addons), p.id)
            self.assertTrue(p.description and p.roles, p.id)
            for a in p.addons:
                self.assertTrue(a.source.startswith("cf:"), a.source)
                self.assertIn(int(a.source[3:]), self.ALLOWED, a.source)
                self.assertNotIn(int(a.source[3:]), (13376, 14320, 13344))     # keine Bibliotheken
        self.assertEqual(len({p.id for p in packs}), 8)

    def test_dbm_forever_is_required_next_to_core(self):
        raid = next(p for p in P.starter_packs() if p.id == "starter-gruppe-raid")
        req = {a.source for a in raid.addons if not a.optional}
        self.assertTrue({"cf:3358", "cf:16442"} <= req)

    def test_suggest_by_roles(self):
        packs = P.starter_packs()
        self.assertEqual([p.id for p in P.suggest(packs)], [p.id for p in packs])
        self.assertEqual(packs[0].id, "starter-einsteiger")
        self.assertEqual(P.suggest(packs, ["tank"])[0].id, "starter-tank")
        self.assertEqual(P.suggest(packs, ["prof"])[0].id, "starter-beruf-handel")
        self.assertEqual(P.suggest(packs, ["gibtsnicht"])[0].id, packs[0].id)


class BuildTests(PackCase):
    def test_roundtrip(self):
        out = P.build_pack(self.mgr, "Meine Gilde", "Alles für Raids", "Ich",
                           [dict(id="cf:3358", name="DBM", why="Bosswarnungen", optional=False),
                            dict(id="gh:o/r", name="Repo", why="", optional=True, channel="beta")],
                           [dict(wago="https://wago.io/Abc123/2", name="Aura", why="Pflicht", optional=False)])
        p = P.parse_pack(out)
        self.assertEqual((p.name, p.author, p.id), ("Meine Gilde", "Ich", "meine-gilde"))
        self.assertEqual([(a.source, a.optional, a.channel) for a in p.addons], [("cf:3358", False, ""), ("gh:o/r", True, "beta")])
        self.assertEqual([(a.wago, a.why) for a in p.auras], [("Abc123", "Pflicht")])
        self.assertLess(len(out.encode()), P.MAX_BYTES)

    def test_empty_or_bad_is_refused(self):
        with self.assertRaises(ApiError):
            P.build_pack(self.mgr, "X", "", "", [], [])
        with self.assertRaises(ApiError):
            P.build_pack(self.mgr, "", "", "", [dict(id="cf:1")], [])

    def test_choices(self):
        self.with_fork()
        self.assertEqual(P.installed_choices(self.mgr, [("cf:1", "A")]), [dict(id="cf:1", name="A", channel="")])
        self.assertEqual({a["wago"] for a in P.installed_auras(self.mgr)}, {"AbCdEf123", "Grp0001", "Ign00001", "Skip0001"})


class RefuterFixTests(PackCase):
    def test_auto_apply_only_approved_cf_wi(self):
        body = text(addons=[{"id": "cf:3358"}, {"id": "gh:o/r"}], weakauras=[])
        P.add_sub(self.mgr, "https://example.com/p.json", http=FakePackHttp(body))
        key = "https://example.com/p.json"
        P.set_mode(self.mgr, key, "auto")
        P.auto_apply(self.mgr)
        self.assertEqual(self.mgr.applied, [])                       # nichts freigegeben: nur melden
        P.apply(self.mgr, P.cached_pack(self.mgr, P.get_sub(self.mgr, key)))
        self.mgr._installed_ids.discard(3358)
        self.mgr.applied = []
        P.auto_apply(self.mgr)
        self.assertEqual(self.mgr.applied, ["cf:3358"])
        # neue ID in der Liste: nur melden
        new = text(addons=[{"id": "cf:3358"}, {"id": "gh:o/r"}, {"id": "cf:555"}], weakauras=[])
        f = FakePackHttp(new, '"e9"')
        P.fetch_sub(self.mgr, P.get_sub(self.mgr, key), force=True, http=f)
        P.auto_apply(self.mgr)
        self.assertEqual(self.mgr.applied, ["cf:3358"])
        kinds = [c.kind for c in P.check_subscriptions(self.mgr, http=f)]
        self.assertIn("confirm", kinds)
        # Nutzer bestaetigt per Klick (apply mit Standard): danach erlaubt auto_apply cf:555 (gh bleibt ausgenommen)
        P.apply(self.mgr, P.cached_pack(self.mgr, P.get_sub(self.mgr, key)))
        self.assertIn("cf:555", self.mgr.applied)

    def test_deep_json_is_apierror(self):
        for bad in ('{"a":' * 5000 + "1" + "}" * 5000, "[" * 100000 + "]" * 100000,
                    '{"format":"wfa-pack-1","name":"x","addons":[{"id":"cf:1","x":' + "[" * 50 + "]" * 50 + "}]}"):
            with self.assertRaises(ApiError):
                P.parse_pack(bad)

    def test_broken_state_is_saved_as_bad(self):
        path = self.wfa_home / "packs.json"
        write(path, '{"subs": [{"url": "https://a/b"')
        logs = []
        P.update_state(self.wfa_home, lambda d: d.__setitem__("seen_builtin", []), log=logs.append)
        self.assertEqual((self.wfa_home / "packs.json.bad").read_text(), '{"subs": [{"url": "https://a/b"')
        self.assertTrue(logs and "packs.json.bad" in logs[0])
        self.assertEqual(json.loads(path.read_text())["subs"], [])

    def test_state_is_locked_between_processes(self):
        P.update_state(self.wfa_home, lambda d: None)
        self.assertTrue((self.wfa_home / "packs.json.lock").exists())
        import fcntl
        with open(self.wfa_home / "packs.json.lock", "a") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            import threading
            done = threading.Event()
            threading.Thread(target=lambda: (P.update_state(self.wfa_home, lambda d: None), done.set()), daemon=True).start()
            self.assertFalse(done.wait(0.4))                  # wartet auf die fremde Sperre
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        self.assertTrue(done.wait(3))

    def test_lua_key_escapes(self):
        self.assertEqual(W._lua_key('a\nb"\x01'), '["a\\nb\\"\\001"]')
        data, ok = parse_lua_assignments("v = {" + W._lua_key("x\ny") + " = 1}")
        self.assertTrue(ok)

    def test_apply_wow_unknown_needs_confirmation(self):
        pack = P.parse_pack(text(addons=[{"id": "cf:3358"}], weakauras=[]), "https://example.com/p.json")
        self.mgr.running = None
        r = P.apply(self.mgr, pack)
        self.assertEqual(self.mgr.applied, [])
        self.assertEqual([i.status for i in r.items], ["skipped"])
        P.apply(self.mgr, pack, wow_ok=True)
        self.assertEqual(self.mgr.applied, ["cf:3358"])
        self.mgr.running, self.mgr.applied = True, []
        P.apply(self.mgr, P.parse_pack(text(addons=[{"id": "cf:9"}], weakauras=[])), wow_ok=True)
        self.assertEqual(self.mgr.applied, [])

    def test_stash_pruned_per_fork(self):
        self.with_fork()
        W.save_stash(self.wfa_home, {"AbCdEf123": dict(name="A", author="", encoded="!x", version=1, semver="", aliases=[]),
                                     "Frei1": dict(name="F", author="", encoded="!y", version=1, semver="", aliases=[])})
        res = W.run(self.mgr, apply=True, http=FakeHttp(REMOTE, {}))
        self.assertTrue(res.wrote)
        self.assertEqual(set(W.load_stash(self.wfa_home)), {"Frei1"})       # AbCdEf123 ist installiert


class ApprovalTests(PackCase):
    KEY = "https://example.com/p.json"

    def setUp(self):
        super().setUp()
        self.body = text(addons=[{"id": "cf:1"}, {"id": "cf:2", "optional": True}, {"id": "cf:3", "optional": True},
                                 {"id": "cf:4", "channel": "beta"}], weakauras=[])
        P.add_sub(self.mgr, self.KEY, http=FakePackHttp(self.body))
        self.pack = P.cached_pack(self.mgr, P.get_sub(self.mgr, self.KEY))

    def approved(self):
        return P.get_sub(self.mgr, self.KEY)["approved"]

    def test_new_sub_is_notify_and_unapproved(self):
        s = P.get_sub(self.mgr, self.KEY)
        self.assertEqual((s["mode"], s["approved"]), ("notify", []))

    def test_only_chosen_and_shown_are_approved(self):
        P.apply(self.mgr, self.pack, include_optional={"cf:2"}, shown=["cf:1", "cf:2", "cf:3"])
        # cf:4 war Pflicht, aber nicht in der gezeigten Liste; cf:3 optional und nicht gewaehlt
        self.assertEqual(self.approved(), ["cf:1@", "cf:2@"])

    def test_already_installed_counts_as_seen(self):
        self.mgr._installed_ids.add(3)
        P.apply(self.mgr, self.pack, shown=["cf:3"])
        self.assertEqual(self.approved(), ["cf:3@"])

    def test_channel_change_needs_new_confirmation(self):
        P.set_mode(self.mgr, self.KEY, "auto")
        P.apply(self.mgr, self.pack)
        self.assertIn("cf:4@beta", self.approved())
        for i in (1, 2, 3, 4):
            self.mgr._installed_ids.discard(i)
        self.mgr.applied = []
        new = text(addons=[{"id": "cf:1"}, {"id": "cf:4", "channel": "alpha"}], weakauras=[])
        P.fetch_sub(self.mgr, P.get_sub(self.mgr, self.KEY), force=True, http=FakePackHttp(new, '"n"'))
        P.auto_apply(self.mgr)
        self.assertEqual(self.mgr.applied, ["cf:1"])
        kinds = [c.kind for c in P.check_subscriptions(self.mgr, http=FakePackHttp(new, '"n"'))]
        self.assertIn("confirm", kinds)

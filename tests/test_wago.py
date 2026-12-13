"""WeakAuras-Updates von wago.io: Erkennung, Einlesen, Pruefen (gemockt), Companion-Ordner schreiben."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

import wfa_wago as W
from helpers import OfflineCase, make_addon, make_wow, write
from wfa_base import ApiError
from wfa_bugs import parse_lua_assignments

SV = r'''
WeakAurasSaved = {
	["displays"] = {
		["Mein Icon"] = {
			["id"] = "Mein Icon",
			["uid"] = "u1",
			["url"] = "https://wago.io/AbCdEf123/3",
			["version"] = 3,
			["semver"] = "1.0.2",
		},
		["Gruppe"] = {
			["id"] = "Gruppe",
			["url"] = "https://wago.io/Grp0001/2",
			["version"] = 2,
			["controlledChildren"] = { "Kind" },
		},
		["Kind"] = {
			["id"] = "Kind",
			["parent"] = "Gruppe",
			["url"] = "https://wago.io/Grp0001/2",
			["version"] = 2,
		},
		["Ignoriert"] = {
			["id"] = "Ignoriert",
			["url"] = "https://wago.io/Ign00001",
			["ignoreWagoUpdate"] = true,
		},
		["Uebersprungen"] = {
			["id"] = "Uebersprungen",
			["url"] = "https://wago.io/Skip0001/1",
			["version"] = 1,
			["skipWagoUpdate"] = 4,
		},
		["Ohne URL"] = { ["id"] = "Ohne URL" },
	},
	["lastArchiveClear"] = 5,
}
'''


class FakeHttp:
    def __init__(self, remote, strings=None, fail_check=False):
        self.remote, self.strings = remote, strings or {}
        self.posts, self.gets, self.fail_check = [], [], fail_check

    def post_json(self, url, body):
        self.posts.append((url, body))
        if self.fail_check:
            raise ApiError("kaputt", "net")
        return [dict(self.remote[s], _id=s, slug=s) for s in body["ids"] if s in self.remote]

    def get_text(self, url):
        self.gets.append(url)
        i = url.split("id=")[1]
        if i not in self.strings:
            raise ApiError("HTTP 401", "http", 401)
        return self.strings[i]


REMOTE = {
    "AbCdEf123": {"name": "Mein Icon", "username": "Autor", "version": 5, "versionString": "1.1.0",
                  "changelog": {"text": "- Neu [b]fett[/b]\n- ]=] Test", "format": "bbcode"}},
    "Grp0001": {"name": "Gruppe", "username": "A", "version": 2, "versionString": "1.0"},
    "Skip0001": {"name": "Skip", "username": "A", "version": 4, "versionString": "1.0"},
}


class WagoCase(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.wtf = self.addons.parent.parent / "WTF"
        make_addon(self.addons, "WeakAuras")
        self.sv = write(self.wtf / "Account" / "ACC1" / "SavedVariables" / "WeakAuras.lua", SV)
        self.mgr = SimpleNamespace(addons_dir=self.addons, wtf_dir=lambda: self.wtf, log=lambda s: None,
                                   paths=SimpleNamespace(config_dir=self.wfa_home, cache=self.wfa_home / "cache"))

    def auras(self):
        p = W.detect(self.addons, self.wtf)[0]
        return p, W.load_auras(p)


class DetectParseTests(WagoCase):
    def test_detect_needs_folder_and_savedvars(self):
        self.assertEqual(len(W.detect(self.addons, self.wtf)), 1)
        self.sv.unlink()
        self.assertEqual(W.detect(self.addons, self.wtf), [])
        write(self.sv, SV)
        import shutil
        shutil.rmtree(self.addons / "WeakAuras")
        self.assertEqual(W.detect(self.addons, self.wtf), [])

    def test_two_accounts(self):
        write(self.wtf / "Account" / "ACC2" / "SavedVariables" / "WeakAuras.lua", SV)
        self.assertEqual(len(W.detect(self.addons, self.wtf)[0].sv_files), 2)

    def test_auras_groups_ignore_skip(self):
        _p, auras = self.auras()
        by = {a.slug: a for a in auras}
        self.assertEqual(set(by), {"AbCdEf123", "Grp0001", "Ign00001", "Skip0001"})
        self.assertEqual(by["Grp0001"].name, "Gruppe")          # nur der Elterneintrag
        self.assertEqual(by["AbCdEf123"].version, 3)
        self.assertEqual(by["AbCdEf123"].semver, "1.0.2")
        self.assertTrue(by["Ign00001"].ignored)
        self.assertEqual(by["Ign00001"].version, 1)             # URL ohne Nummer = Version 1
        self.assertEqual(by["Skip0001"].skipped, "4")

    def test_manager_ignore_and_broken_file(self):
        p = W.detect(self.addons, self.wtf)[0]
        self.assertTrue({a.slug: a for a in W.load_auras(p, ["AbCdEf123"])}["AbCdEf123"].ignored)
        write(self.sv, SV[:300])    # abgeschnitten: lesen, was geht, nie abstuerzen
        W.load_auras(p)


class CheckTests(WagoCase):
    def test_blocks_of_200_and_status(self):
        _p, auras = self.auras()
        many = [W.Aura(f"a{i}", f"s{i:04d}") for i in range(450)]
        http = FakeHttp({})
        W.check(many, http)
        self.assertEqual([len(b["ids"]) for _u, b in http.posts], [200, 200, 50])
        self.assertTrue(all(u == W.CHECK_URL for u, _b in http.posts))
        ups = {u.aura.slug: u for u in W.check(auras, FakeHttp(REMOTE))}
        self.assertEqual(ups["AbCdEf123"].status, "newer")
        self.assertEqual(ups["Grp0001"].status, "current")
        self.assertEqual(ups["Ign00001"].status, "ignored")
        self.assertEqual(ups["Skip0001"].status, "skipped")

    def test_missing_and_error(self):
        _p, auras = self.auras()
        errs = []
        ups = {u.aura.slug: u for u in W.check(auras, FakeHttp({}))}
        self.assertEqual(ups["AbCdEf123"].status, "missing")
        ups = W.check(auras, FakeHttp({}, fail_check=True), errs)
        self.assertEqual(errs, ["kaputt"])
        self.assertTrue(any(u.status == "error" for u in ups))

    def test_fetch_strings_parallel_cache_and_failure(self):
        _p, auras = self.auras()
        http = FakeHttp(REMOTE, {"AbCdEf123": "!WA:2!abc\n"})
        ups = W.check(auras, http)
        cache = self.tmp / "c"
        W.fetch_strings(ups, http, cache_dir=cache)
        u = next(x for x in ups if x.aura.slug == "AbCdEf123")
        self.assertEqual(u.encoded, "!WA:2!abc")
        self.assertEqual(http.gets, [W.RAW_URL + "AbCdEf123"])
        W.fetch_strings(ups, http, cache_dir=cache)
        u.encoded = ""
        W.fetch_strings(ups, http, cache_dir=cache)          # aus dem Cache, kein zweiter Abruf
        self.assertEqual(len(http.gets), 1)
        # Fehlschlag
        ups = W.check(auras, http)
        errs = []
        W.fetch_strings(ups, FakeHttp(REMOTE), cache_dir=None, errors=errs)
        self.assertEqual(next(x for x in ups if x.aura.slug == "AbCdEf123").status, "error")
        self.assertEqual(len(errs), 1)


class WriteTests(WagoCase):
    def make(self):
        p, auras = self.auras()
        http = FakeHttp(REMOTE, {"AbCdEf123": "!WA:2!abc"})
        ups = W.check(auras, http)
        W.fetch_strings(ups, http)
        return p, ups

    def test_files_and_format(self):
        p, ups = self.make()
        folder = W.write_companion(p, ups, self.addons, 16001, self.tmp / "cache")
        self.assertEqual(folder, self.addons / "WeakAurasCompanion")
        names = {f.name for f in folder.iterdir()}
        self.assertEqual(names, {"WeakAurasCompanion.toc", "WeakAurasCompanion-Vanilla.toc",
                                 "WeakAurasCompanion-Mainline.toc", "WeakAurasCompanion-Cata.toc",
                                 "WeakAurasCompanion-Mists.toc", "data.lua", "init.lua"})
        toc = (folder / "WeakAurasCompanion.toc").read_text()
        self.assertTrue(toc.startswith("## Interface: 16001\n## Title: WeakAuras Companion\n## Author: The WeakAuras Team\n"))
        self.assertTrue(toc.endswith("\n\ndata.lua\ninit.lua"))
        text = (folder / "data.lua").read_text()
        self.assertTrue(text.startswith("-- file generated automatically\nWeakAurasCompanionData = {\n  WeakAuras = {\n    slugs = {\n"))
        self.assertIn('["AbCdEf123"] = {', text)
        self.assertIn("encoded = [=[!WA:2!abc]=],", text)
        self.assertIn("wagoVersion = [=[5]=],", text)
        self.assertIn("wagoSemver = [=[1.1.0]=],", text)
        self.assertIn("source = [=[Wago]=],", text)
        self.assertIn("stash = {", text)
        self.assertIn("stopmotionFiles = {", text)
        # nur bereitgestellte Updates: aktuelle, uebersprungene und ignorierte Auras fehlen
        self.assertNotIn("Ign00001", text)
        self.assertNotIn("Grp0001", text)
        self.assertNotIn("Skip0001", text)
        data, complete = parse_lua_assignments(text)
        self.assertTrue(complete)
        slugs = data["WeakAurasCompanionData"]["WeakAuras"]["slugs"]
        self.assertEqual(slugs["AbCdEf123"]["encoded"], "!WA:2!abc")
        self.assertEqual(set(slugs), {"AbCdEf123"})
        self.assertIn("]=] Test", slugs["AbCdEf123"]["versionNote"])   # Lua-Langstring bleibt dicht
        self.assertNotIn("[b]", slugs["AbCdEf123"]["versionNote"])
        self.assertIn("ADDON_LOADED", (folder / "init.lua").read_text())

    def test_update_without_string_is_left_out(self):
        p, auras = self.auras()
        ups = W.check(auras, FakeHttp(REMOTE))
        text = W.data_lua("WeakAuras", "WeakAurasCompanionData", ups)
        self.assertNotIn("AbCdEf123", text)

    def test_atomic_and_backup(self):
        p, ups = self.make()
        cache = self.tmp / "cache"
        folder = self.addons / "WeakAurasCompanion"
        write(folder / "data.lua", "ALT")
        write(folder / "fremd.txt", "bleibt")
        W.write_companion(p, ups, self.addons, 16001, cache)
        self.assertEqual([f.name for f in folder.glob("*.tmp")], [])
        self.assertEqual((folder / "fremd.txt").read_text(), "bleibt")
        saved = list((cache / "wago_backup" / "WeakAurasCompanion").iterdir())
        self.assertEqual(len(saved), 1)
        self.assertEqual((saved[0] / "data.lua").read_text(), "ALT")
        for _i in range(5):
            W.write_companion(p, ups, self.addons, 16001, cache)
        self.assertLessEqual(len(list((cache / "wago_backup" / "WeakAurasCompanion").iterdir())), W.BACKUPS_KEEP)

    def test_lua_long_safe(self):
        for t in ("a]=]b", "x]=", "\nlead", "]==]"):
            data, ok = parse_lua_assignments("v = " + W.lua_long(t))
            self.assertTrue(ok)
            self.assertEqual(data["v"], t)


class FindingTests(WagoCase):
    def test_version_scale_is_url_version(self):
        # version=5, URL 3, wago 4 -> Spiel vergleicht 4 mit 3 -> Update
        write(self.sv, SV.replace('["version"] = 3,', '["version"] = 5,'))
        p, auras = self.auras()
        a = next(x for x in auras if x.slug == "AbCdEf123")
        self.assertEqual(a.version, 3)
        remote = {"AbCdEf123": dict(REMOTE["AbCdEf123"], version=4)}
        http = FakeHttp(remote, {"AbCdEf123": "!WA:2!abc"})
        ups = W.check(auras, http)
        u = next(x for x in ups if x.aura.slug == "AbCdEf123")
        self.assertEqual(u.status, "newer")
        W.fetch_strings(ups, http)
        text = W.data_lua("WeakAuras", "WeakAurasCompanionData", ups)
        self.assertIn("encoded = [=[!WA:2!abc]=],", text)
        # ohne Text kein Eintrag, "current"/"skipped" nie ohne encoded
        text = W.data_lua("WeakAuras", "WeakAurasCompanionData", W.check(auras, FakeHttp(REMOTE)))
        self.assertNotIn("wagoVersion", text)

    def test_read_errors_become_api_errors(self):
        # Fehler beim Lesen des Rumpfs duerfen nicht durchschlagen
        import http.client
        import wfa_http
        for exc in (http.client.IncompleteRead(b"ab"), TimeoutError("zu langsam")):
            class R:
                def read(self, n=-1, _e=exc):
                    raise _e

                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False
            orig = wfa_http._open
            wfa_http._open = lambda *a, **k: R()
            try:
                with self.assertRaises(ApiError) as cm:
                    W.WagoHttp().get_text(W.RAW_URL + "x")
                self.assertEqual(cm.exception.kind, "net")
                _p, auras = self.auras()
                ups = W.check(auras, FakeHttp(REMOTE))
                errs = []
                W.fetch_strings(ups, W.WagoHttp(), errors=errs)
                self.assertEqual(next(x for x in ups if x.aura.slug == "AbCdEf123").status, "error")
                self.assertEqual(len(errs), 1)
            finally:
                wfa_http._open = orig

    def test_fetch_survives_raw_exceptions(self):
        _p, auras = self.auras()

        class Bad(FakeHttp):
            def get_text(self, url):
                raise TimeoutError("t")
        ups = W.check(auras, Bad(REMOTE))
        W.fetch_strings(ups, Bad(REMOTE))
        self.assertEqual(next(x for x in ups if x.aura.slug == "AbCdEf123").status, "error")

    def test_cache_name_unique(self):
        a = W.Update(W.Aura("x", "a.b"), version=1)
        b = W.Update(W.Aura("y", "a_b"), version=1)
        self.assertNotEqual(W._cache_file("c", a), W._cache_file("c", b))

    def test_slug_like_game(self):
        cases = {"http://wago.io/q/2": ("q", 2), "wago.io/Zz9": ("Zz9", 1), "https://wago.io/AbC/7": ("AbC", 7),
                 "https://wago.io/x/0": ("x", 0), "https://wago.io/x/": None, "https://wago.io/x/v5": None,
                 "https://wago.io/x?y": ("x?y", 1), "https://example.com/": None}
        for url, want in cases.items():
            self.assertEqual(W.slug_version(url), want, url)

    def test_safe_to_write_shared(self):
        bad = W.Update(W.Aura("a", "a"), status="error")
        ok = W.Update(W.Aura("b", "b"), status="error", wago_id="b")
        self.assertFalse(W.safe_to_write([ok, bad]))
        self.assertTrue(W.safe_to_write([ok]))
        import inspect
        from pathlib import Path
        # Quelltext statt Import: der Dialog braucht GTK, das in der CI fehlt
        ui = (Path(__file__).resolve().parent.parent / "wfa_wago_ui.py").read_text("utf-8")
        on_apply = ui[ui.index("def on_apply"):]
        self.assertIn("safe_to_write", on_apply[:on_apply.find("\n    def ", 1)])
        self.assertIn("safe_to_write", inspect.getsource(W.run))

    def test_lua_long_leading_cr(self):
        # Lua-Lexer (llex.c): nach der Klammer faellt ein Zeilenende weg; \n\r und \r\n zaehlen als EIN Zeilenende
        def lex(src):
            i = src.index("[", 1) + 1
            close = "]" + "=" * (i - 2) + "]"

            def nl(i):
                old = src[i]
                i += 1
                return i + 1 if i < len(src) and src[i] in "\r\n" and src[i] != old else i
            if src[i] in "\r\n":
                i = nl(i)
            out = []
            while not src.startswith(close, i):
                if src[i] in "\r\n":
                    out.append("\n")
                    i = nl(i)
                else:
                    out.append(src[i])
                    i += 1
            return "".join(out)
        for t in ("\rabc", "\r\nabc", "\nabc", "\n\rabc", "\r\rabc", "\n\nx"):
            want = t.replace("\r\n", "\n").replace("\n\r", "\n").replace("\r", "\n")
            self.assertEqual(lex(W.lua_long(t)), want, repr(t))
            data, ok = parse_lua_assignments("v = " + W.lua_long(t))
            self.assertTrue(ok)

    def test_gzip_error_is_net(self):
        import zlib
        import wfa_http
        orig = wfa_http.http_json
        wfa_http.http_json = lambda *a, **k: (_ for _ in ()).throw(zlib.error("kaputt"))
        try:
            with self.assertRaises(ApiError) as cm:
                W.WagoHttp().post_json(W.CHECK_URL, {"ids": []})
            self.assertEqual(cm.exception.kind, "net")
        finally:
            wfa_http.http_json = orig

    def test_id_quoted_and_any_exception_contained(self):
        _p, auras = self.auras()
        ups = W.check(auras, FakeHttp(REMOTE))
        u = next(x for x in ups if x.aura.slug == "AbCdEf123")
        u.wago_id = "ä/x"
        seen = []

        class H(FakeHttp):
            def get_text(self, url):
                seen.append(url)
                url.encode("ascii")
                raise ValueError("komisch")
        W.fetch_strings(ups, H(REMOTE))
        self.assertEqual(seen, [W.RAW_URL + "%C3%A4%2Fx"])
        self.assertEqual(u.status, "error")

    def test_non_import_text_is_error(self):
        _p, auras = self.auras()
        http = FakeHttp(REMOTE, {"AbCdEf123": '{"error":"x"}'})
        ups = W.check(auras, http)
        W.fetch_strings(ups, http)
        self.assertEqual(next(x for x in ups if x.aura.slug == "AbCdEf123").status, "error")

    def test_fallback_to_cached_older_text(self):
        _p, auras = self.auras()
        cache = self.tmp / "c"
        http = FakeHttp(REMOTE, {"AbCdEf123": "!WA:2!v5"})
        ups = W.check(auras, http)
        W.fetch_strings(ups, http, cache_dir=cache)                  # v5 im Cache
        remote6 = {"AbCdEf123": dict(REMOTE["AbCdEf123"], version=6)}
        ups = W.check(auras, FakeHttp(remote6))
        W.fetch_strings(ups, FakeHttp(remote6), cache_dir=cache)     # Abruf scheitert (401)
        u = next(x for x in ups if x.aura.slug == "AbCdEf123")
        self.assertEqual((u.status, u.encoded, u.version), ("newer", "!WA:2!v5", 5))
        # ohne neueren Cache-Text bleibt es ein Fehler
        u2 = W.Update(W.Aura("z", "AbCdEf123", 5), status="newer", wago_id="AbCdEf123", version=6)
        W.fetch_strings([u2], FakeHttp(remote6), cache_dir=cache)
        self.assertEqual(u2.status, "error")

    def test_init_lua_case_insensitive(self):
        self.assertIn('addonName:lower() ~= "weakaurascompanion"', W.init_lua(W.PROFILES[0]))

    def test_toc_names_follow_real_folder(self):
        p, ups = WriteTests.make(self)
        real = self.addons / "weakaurascompanion"
        real.mkdir()
        folder = W.write_companion(p, ups, self.addons, 16001)
        self.assertEqual(folder.name, "weakaurascompanion")
        self.assertTrue((folder / "weakaurascompanion.toc").is_file())
        self.assertFalse((folder / "WeakAurasCompanion.toc").exists())


class RunTests(WagoCase):
    def test_run_apply_cli_settings(self):
        http = FakeHttp(REMOTE, {"AbCdEf123": "!WA:2!abc"})
        res = W.run(self.mgr, apply=True, http=http)
        self.assertEqual((res.newer, res.written, res.wrote), (1, 1, True))
        self.assertTrue((self.addons / "WeakAurasCompanion" / "data.lua").is_file())
        # apply=False schreibt nichts
        (self.addons / "WeakAurasCompanion" / "data.lua").unlink()
        res = W.run(self.mgr, apply=False, http=http)
        self.assertFalse(res.wrote)
        self.assertFalse((self.addons / "WeakAurasCompanion" / "data.lua").exists())

    def test_failed_check_keeps_old_state(self):
        folder = self.addons / "WeakAurasCompanion"
        write(folder / "data.lua", "ALT")
        res = W.run(self.mgr, apply=True, http=FakeHttp({}, fail_check=True))
        self.assertTrue(res.errors)
        self.assertEqual((folder / "data.lua").read_text(), "ALT")

    def test_no_fork(self):
        (self.sv).unlink()
        res = W.run(self.mgr, apply=True, http=FakeHttp({}))
        self.assertTrue(res.no_fork)

    def test_settings_and_unattended(self):
        cfg = self.wfa_home
        self.assertEqual(W.load_settings(cfg), {"auto_apply": False, "ignored": []})
        W.save_settings(cfg, {"auto_apply": True, "ignored": ["b", "a", "a"]})
        self.assertEqual(json.loads((cfg / "wago.json").read_text()), {"auto_apply": True, "ignored": ["a", "b"]})
        logs = []
        orig = W.default_http
        W.default_http = lambda: FakeHttp(REMOTE, {"AbCdEf123": "!WA:2!abc"})
        try:
            W.run_unattended(self.mgr, logs.append)
            self.assertTrue((self.addons / "WeakAurasCompanion" / "data.lua").is_file())
            W.default_http = lambda: (_ for _ in ()).throw(RuntimeError("boom"))
            self.assertIsNone(W.run_unattended(self.mgr, logs.append))   # wirft nie
        finally:
            W.default_http = orig
        W.save_settings(cfg, {"auto_apply": False})
        self.assertIsNone(W.run_unattended(self.mgr, logs.append))

    def test_cli(self):
        import contextlib
        import io
        orig = W.default_http
        W.default_http = lambda: FakeHttp(REMOTE, {"AbCdEf123": "!WA:2!abc"})
        try:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(W.cli_weakauras(self.mgr, apply=True), 0)
            self.assertIn("Mein Icon", buf.getvalue())
            self.assertIn("bereitgestellt", buf.getvalue())
        finally:
            W.default_http = orig


if __name__ == "__main__":
    unittest.main()

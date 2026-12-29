"""WoWInterface als dritte Quelle: Katalog, Zuordnung, Pruefung, Download-Pruefung, Kurzformen."""
import json
import shutil
import time
import unittest
from unittest import mock

import wfa_core as core
import wfa_plan
import wfa_wowi as wi
from helpers import OfflineCase, make_addon, make_wow, make_zip

# gekuerzte Eintraege im Format der echten v3-Feeds (TomTom nach einem echten Abruf)
FILELIST = [
    {"UID": "7032", "UICATID": "24", "UIVersion": "v4.5.0-release", "UIDate": 1796197293000, "UIName": "TomTom",
     "UIAuthorName": "Cladhaire", "UIFileInfoURL": "https://www.wowinterface.com/downloads/info7032-TomTom.html",
     "UIDownloadTotal": "3556501", "UICompatibility": [{"version": "1.60.1", "name": "WoW Forever"},
                                                        {"version": "12.1.7", "name": "Midnight Patch"}],
     "UIDir": ["TomTomWI"]},   # Ordner absichtlich umbenannt: "TomTom" gehoert zum festen Katalog
    {"UID": "100", "UIVersion": "1.0", "UIDate": 1700000000000, "UIName": "ForkA", "UIAuthorName": "A",
     "UIDownloadTotal": "5", "UICompatibility": [{"version": "1.60.1", "name": "WoW Forever"}], "UIDir": ["Shared"]},
    {"UID": "101", "UIVersion": "2.0", "UIDate": 1700000001000, "UIName": "ForkB", "UIAuthorName": "B",
     "UIDownloadTotal": "9", "UICompatibility": [{"version": "1.60.2", "name": "irgendwas"}], "UIDir": ["Shared"]},
    {"UID": "200", "UIVersion": "3.1", "UIDate": 1600000000000, "UIName": "OnlyRetail", "UIAuthorName": "R",
     "UIDownloadTotal": "1", "UICompatibility": [{"version": "12.1.7", "name": "Midnight Patch"}],
     "UIDir": ["OnlyRetail"]},
    {"UID": "300", "UIVersion": "7", "UIDate": 1700000002000, "UIName": "Suite", "UIAuthorName": "S",
     "UIDownloadTotal": "2", "UICompatibility": [{"version": "1.60.1", "name": "WoW Forever"}],
     "UIDir": ["Suite", "Suite_Options"]},
    {"UID": "400", "UIVersion": "1", "UIDate": 1, "UIName": "Ohne Ordner", "UIDir": None},
    "kaputt",
]


def detail(uid="7032", ver="v4.5.0-release", date=1796197293000, name="TomTom", log="# Changelog\n- neu"):
    return {"UID": uid, "UIVersion": ver, "UIDate": date, "UIName": name, "UIAuthorName": "Cladhaire",
            "UIFileName": f"{name}-{ver}.zip", "UIMD5": "x",
            "UIDownload": f"https://cdn.wowinterface.com/downloads/getfile.php?id={uid}&d={date}&minion",
            "UIChangeLog": log, "UIHitCount": "3556501"}


class FakeApi:
    """Ersatz fuer wfa_wowi.http_json; zaehlt Aufrufe."""

    def __init__(self, details=None, filelist=None, fail=None):
        self.details = details if details is not None else {"7032": detail()}
        self.filelist = FILELIST if filelist is None else filelist
        self.fail = fail
        self.calls = []

    def __call__(self, url, headers=None, body=None):
        self.calls.append(url)
        if self.fail:
            raise self.fail
        if url.endswith("/filelist.json"):
            return self.filelist
        ids = url.rsplit("/", 1)[1][:-5].split(",")
        return [self.details[i] for i in ids if i in self.details]


class WiCase(OfflineCase):
    def setUp(self):
        super().setUp()
        self.api = FakeApi()
        p = mock.patch.object(wi, "http_json", self.api)
        p.start()
        self.addCleanup(p.stop)


class ParserTests(unittest.TestCase):
    def test_short_forms_and_urls(self):
        for text in ("wi:7032", "WI: 7032", "wowi:7032", "https://www.wowinterface.com/downloads/info7032-TomTom.html",
                     "wowinterface.com/downloads/info7032", "https://www.wowinterface.com/downloads/fileinfo.php?id=7032",
                     "https://www.wowinterface.com/downloads/fileinfo.php?s=abc&id=7032",
                     "https://cdn.wowinterface.com/downloads/getfile.php?id=7032&d=1&minion"):
            self.assertEqual(wi.parse_wowi(text), "7032", text)

    def test_rejects_others(self):
        for text in ("", "7032", "cf:7032", "gh:a/b", "https://www.curseforge.com/wow/addons/x",
                     "https://evil.example/wowinterface.com/downloads/info7032",
                     "https://www.wowinterface.com/forums/index.php", "https://notwowinterface.com/downloads/info1"):
            self.assertIsNone(wi.parse_wowi(text), text)

    def test_page_url(self):
        self.assertEqual(wi.page_url("7032"), "https://www.wowinterface.com/downloads/info7032")


class RemoteTests(unittest.TestCase):
    def test_remote_of(self):
        r = wi.remote_of(detail())
        self.assertEqual((r.source, r.ident, r.filename), ("WI", "7032:v4.5.0-release", "TomTom-v4.5.0-release.zip"))
        self.assertEqual(r.file_date[:10], "2026-12-02")
        self.assertTrue(r.url.startswith("https://cdn.wowinterface.com/"))
        self.assertEqual(r.page_url, "https://www.wowinterface.com/downloads/info7032")
        self.assertEqual(r.notes, "# Changelog\n- neu")
        self.assertEqual(r.rtype, 1)

    def test_changelog_html_and_missing(self):
        self.assertEqual(wi.remote_of(detail(log="<ul><li>Eins</li><li>Zwei</li></ul>")).notes, "• Eins\n\n• Zwei")
        d = detail()
        del d["UIChangeLog"]
        self.assertEqual(wi.remote_of(d).notes, "")

    def test_insecure_download_url_dropped(self):
        d = detail()
        d["UIDownload"] = "http://cdn.wowinterface.com/x.zip"
        self.assertIsNone(wi.remote_of(d).url)


class DetailTests(WiCase):
    def test_bundling_in_blocks(self):
        self.api.details = {str(i): detail(str(i)) for i in range(120)}
        found, errs = wi.fetch_details(list(range(120)) + [5])
        self.assertEqual((len(found), errs), (120, {}))
        self.assertEqual(len(self.api.calls), 3)
        for url in self.api.calls:
            self.assertLessEqual(len(url.rsplit("/", 1)[1][:-5].split(",")), wi.DETAIL_BLOCK)

    def test_block_error_hits_only_its_ids(self):
        calls = []

        def fake(url, headers=None, body=None):
            calls.append(url)
            if "/filedetails/0," in url:
                raise core.ApiError("weg", "net")
            return [detail(i) for i in url.rsplit("/", 1)[1][:-5].split(",")]
        with mock.patch.object(wi, "http_json", fake):
            found, errs = wi.fetch_details(range(60))
        self.assertEqual(sorted(errs, key=int), [str(i) for i in range(50)])
        self.assertEqual(sorted(found, key=int), [str(i) for i in range(50, 60)])


class CatalogTests(WiCase):
    def test_parse_cache_and_ttl(self):
        cache = self.tmp / "cache"
        cat, at = wi.load_catalog(cache, now=1000.0)
        self.assertEqual(len(cat.entries), 5)   # ohne Ordner und Kaputtes
        self.assertTrue(cat.by_id["7032"]["fv"])
        self.assertTrue(cat.by_id["101"]["fv"])        # Versionsnummer 1.6x genuegt
        self.assertFalse(cat.by_id["200"]["fv"])
        self.assertEqual(len(self.api.calls), 1)
        cat2, at2 = wi.load_catalog(cache, now=1000.0 + wi.CATALOG_TTL - 5)
        self.assertEqual((len(self.api.calls), at2, len(cat2.entries)), (1, 1000.0, 5))
        wi.load_catalog(cache, now=1000.0 + wi.CATALOG_TTL + 5)
        self.assertEqual(len(self.api.calls), 2)

    def test_never_more_often_than_hourly(self):
        cache = self.tmp / "cache"
        wi.load_catalog(cache, now=1000.0)
        wi.load_catalog(cache, now=1000.0 + wi.CATALOG_MIN - 5, force=True)
        self.assertEqual(len(self.api.calls), 1)
        wi.load_catalog(cache, now=1000.0 + wi.CATALOG_MIN + 5, force=True)
        self.assertEqual(len(self.api.calls), 2)

    def test_stale_cache_survives_failure(self):
        cache = self.tmp / "cache"
        wi.load_catalog(cache, now=1000.0)
        self.api.fail = core.ApiError("weg", "net")
        cat, at = wi.load_catalog(cache, now=1000.0 + wi.CATALOG_TTL * 3)
        self.assertEqual((len(cat.entries), at), (5, 1000.0))
        with self.assertRaises(core.ApiError):
            wi.load_catalog(self.tmp / "leer", now=1.0)

    def test_suggest(self):
        cat, _at = wi.load_catalog(self.tmp / "cache")
        local = ["TomTomWI", "Shared", "OnlyRetail", "Suite", "Suite_Options"]
        one = cat.suggest("tomtomwi", local)
        self.assertEqual([(e["id"], s) for e, s in one], [("7032", True)])
        both = cat.suggest("Shared", local)                       # zwei Forever-Eintraege: mehrdeutig
        self.assertEqual(sorted(e["id"] for e, _s in both), ["100", "101"])
        self.assertFalse(any(s for _e, s in both))
        retail = cat.suggest("OnlyRetail", local)                 # nicht Forever: nur Vorschlag
        self.assertEqual([(e["id"], s) for e, s in retail], [("200", False)])
        self.assertEqual([e["id"] for e, s in cat.suggest("Suite", local) if s], ["300"])
        self.assertEqual(cat.suggest("Suite", ["Suite"]), [])     # Ordnermenge unvollstaendig
        self.assertEqual(cat.suggest("Nix", local), [])

    def test_suggest_toc_id(self):
        cat, _at = wi.load_catalog(self.tmp / "cache")
        self.assertEqual([(e["id"], s) for e, s in cat.suggest("Egal", ["Egal"], "7032")], [("7032", True)])
        self.assertEqual([(e["id"], s) for e, s in cat.suggest("Egal", ["Egal"], "200")], [("200", False)])

    def test_search_name(self):
        cat, _at = wi.load_catalog(self.tmp / "cache")
        self.assertEqual([e["id"] for e in cat.search("tom tom")], ["7032"])
        self.assertEqual([e["id"] for e in cat.search("fork")], ["101", "100"])
        self.assertEqual(cat.search("onlyretail"), [])            # nicht Forever
        self.assertEqual(cat.search("to"), [])


class ManagerCase(WiCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.mgr = core.Manager(addons_dir=self.addons)
        p = mock.patch.object(self.mgr, "wow_running", return_value=False)
        p.start()
        self.addCleanup(p.stop)

    def zip_of(self, name, interface, uid="7032", version="4.5.0"):
        toc = f"## Interface: {interface}\n## Title: {name}\n## Version: {version}\n{name}.lua\n"
        z = self.tmp / f"{name}-{interface}.zip"
        make_zip(z, {f"{name}/{name}.toc": toc, f"{name}/{name}.lua": "-- x"})
        return z

    def download_from(self, zpath):
        def fake(url, dest, **kw):
            shutil.copy(zpath, dest)
            return dest.stat().st_size
        return mock.patch.object(wfa_plan, "download_file", fake)


class AssignTests(ManagerCase):
    def test_assign_folders_wi(self):
        make_addon(self.addons, "TomTomWI")
        key = self.mgr.assign_folders(["TomTomWI"], "TomTom", wi="7032")
        self.assertEqual(key, "wi-7032")
        pkg = next(p for p in self.mgr.scan() if p.key == "wi-7032")
        self.assertEqual((pkg.meta["wi"], pkg.folders), ("7032", ["TomTomWI"]))
        self.assertEqual(pkg.page_url, "https://www.wowinterface.com/downloads/info7032")
        self.assertEqual(self.mgr._installed_wi, {"7032"})

    def test_assign_target_free_text(self):
        for text in ("wi:7032", "wowi:7032", "https://www.wowinterface.com/downloads/info7032-TomTom.html"):
            c = self.mgr.assign_target(text)
            self.assertEqual((c.source, c.ident, c.name), ("WI", "7032", "TomTom"), text)

    def test_unknown_id(self):
        with self.assertRaises(core.ApiError) as cm:
            self.mgr.assign_target("wi:99999")
        self.assertEqual(cm.exception.kind, "nofile")

    def wid(self, uid):
        return f"## X-WoWI-ID: {uid}"

    def test_auto_assign_during_check(self):
        make_addon(self.addons, "TomTomWI", extra_toc=self.wid(7032))
        make_addon(self.addons, "Shared")
        make_addon(self.addons, "Suite", extra_toc="## x-wowi-id: 300")
        make_addon(self.addons, "Suite_Options", extra_toc=self.wid(300))
        make_addon(self.addons, "Eigenes")
        self.api.details["300"] = dict(detail("300", "7", 1700000002000, "Suite"), UIDir=["Suite", "Suite_Options"])
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        by = {p.key: p for p in pkgs}
        self.assertEqual(sorted(by["wi-7032"].folders), ["TomTomWI"])
        self.assertEqual(sorted(by["wi-300"].folders), ["Suite", "Suite_Options"])
        for f in ("Shared", "Eigenes"):
            self.assertTrue(by[f"folder:{f}"].meta.get("unassigned"), f)
        self.assertEqual(self.mgr.cfg["packages"]["wi-7032"]["wi"], "7032")
        self.assertFalse([u for u in self.api.calls if "filelist" in u])

    def test_no_auto_assign_by_folder_name_and_no_catalog(self):
        make_addon(self.addons, "TomTomWI")
        make_addon(self.addons, "Suite")
        make_addon(self.addons, "Suite_Options")
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        self.assertEqual([p.key for p in pkgs if not p.meta.get("unassigned")], [])
        self.assertEqual(self.api.calls, [])

    def test_partial_set_without_uidir_is_blocked_at_install(self):
        # filedetails nennt keine Ordner: die Zuordnung entsteht, der Installationsweg schuetzt Fremdes
        make_addon(self.addons, "Suite", extra_toc=self.wid(300))
        make_addon(self.addons, "Suite_Options")
        (self.addons / "Suite_Options" / "FREMD.txt").write_text("x")
        self.mgr.assign_folders(["Suite_Options"], "Fremd", cf_id=5)
        self.api.details["300"] = detail("300", "7", 1700000002000, "Suite")
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        p = next(x for x in pkgs if x.key == "wi-300")
        self.assertEqual(p.folders, ["Suite"])
        z = self.tmp / "suite.zip"
        toc = "## Interface: 16001\n## Title: X\n"
        make_zip(z, {"Suite/Suite.toc": toc, "Suite/a.lua": "-", "Suite_Options/Suite_Options.toc": toc})
        with self.download_from(z):
            with self.assertRaises(core.ApiError) as cm:
                self.mgr.plan_update(p)
        self.assertEqual(cm.exception.kind, "conflict")
        self.assertIn("gehört bereits zu", str(cm.exception))
        self.assertTrue((self.addons / "Suite_Options" / "FREMD.txt").exists())
        self.assertEqual(list(self.mgr.paths.cache.glob("stage-*")), [])

    def test_ignored_folder_in_zip_blocks_install(self):
        make_addon(self.addons, "Suite", extra_toc=self.wid(300))
        make_addon(self.addons, "Suite_Options")
        self.mgr.set_ignored("folder:Suite_Options", True)
        self.api.details["300"] = detail("300", "7", 1700000002000, "Suite")
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        p = next(x for x in pkgs if x.key == "wi-300")
        z = self.tmp / "suite.zip"
        toc = "## Interface: 16001\n## Title: X\n"
        make_zip(z, {"Suite/Suite.toc": toc, "Suite_Options/Suite_Options.toc": toc})
        with self.download_from(z):
            with self.assertRaises(core.ApiError) as cm:
                self.mgr.plan_update(p)
        self.assertEqual(cm.exception.kind, "conflict")

    def test_uidir_ignored_folder_not_pulled_in(self):
        make_addon(self.addons, "Suite", extra_toc=self.wid(300))
        make_addon(self.addons, "Suite_Options")
        self.mgr.set_ignored("folder:Suite_Options", True)
        self.api.details["300"] = dict(detail("300", "7", 1700000002000, "Suite"), UIDir=["Suite", "Suite_Options"])
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        self.assertNotIn("wi-300", {p.key for p in pkgs})

    def test_ignored_folder_stays_ignored(self):
        make_addon(self.addons, "TomTomWI", extra_toc=self.wid(7032))
        self.mgr.set_ignored("folder:TomTomWI", True)
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        self.assertTrue(pkgs[0].meta.get("unassigned"))
        self.assertNotIn("wi-7032", self.mgr.cfg["packages"])
        self.assertEqual(self.api.calls, [])

    def test_catalog_not_loaded_without_unassigned(self):
        make_addon(self.addons, "TomTomWI")
        self.mgr.assign_folders(["TomTomWI"], "TomTom", wi="7032")
        self.mgr.check(self.mgr.scan())
        self.assertFalse([u for u in self.api.calls if "filelist" in u])

    def test_suggestions_in_dialog(self):
        make_addon(self.addons, "TomTomWI")
        make_addon(self.addons, "Shared")
        pkgs = {p.folders[0]: p for p in self.mgr.scan()}
        sug = self.mgr.suggest_assignments(pkgs["TomTomWI"], verify=True)
        self.assertEqual([(s.cand.source, s.cand.ident, s.strong) for s in sug], [("WI", "7032", False)])
        sug = self.mgr.suggest_assignments(pkgs["TomTomWI"])
        self.assertFalse(sug[0].strong)
        sug = self.mgr.suggest_assignments(pkgs["Shared"], verify=True)
        self.assertEqual(sorted(s.cand.ident for s in sug), ["100", "101"])
        self.assertFalse(any(s.strong for s in sug))

    def test_toc_id_with_network_error_is_a_note(self):
        make_addon(self.addons, "TomTomWI", extra_toc="## X-WoWI-ID: 7032")
        self.api.fail = core.ApiError("weg", "net")
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        self.assertTrue(any("WoWInterface" in n for n in self.mgr.notes))
        self.assertNotIn("wi:TomTomWI", self.mgr.cfg["assign_failed"])

    def test_stale_cache_and_dead_server_one_attempt(self):
        self.mgr._wi_catalog()
        doc = json.loads((self.mgr.paths.cache / wi.CATALOG_FILE).read_text("utf-8"))
        doc["fetched"] -= wi.CATALOG_TTL * 2
        (self.mgr.paths.cache / wi.CATALOG_FILE).write_text(json.dumps(doc), "utf-8")
        self.mgr.__dict__.pop("_wi_state")
        self.api.calls.clear()
        self.api.fail = core.ApiError("weg", "net")
        for _i in range(3):
            self.assertEqual(len(self.mgr._wi_catalog().entries), 5)
        self.assertEqual(len(self.api.calls), 1)


class CheckTests(ManagerCase):
    def setup_pkg(self, rec=None, version="4.5.0"):
        make_addon(self.addons, "TomTomWI", version=version)
        self.mgr.assign_folders(["TomTomWI"], "TomTom", wi="7032")
        if rec:
            self.mgr.cfg["installed"]["wi-7032"] = rec
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        return next(p for p in pkgs if p.key == "wi-7032")

    def test_fresh_check_uses_one_bundled_request(self):
        p = self.setup_pkg()
        self.assertEqual([u for u in self.api.calls if "filedetails" in u],
                         ["https://api.mmoui.com/v3/game/WOW/filedetails/7032.json"])
        self.assertEqual((p.source, p.remote.ident), ("WI", "7032:v4.5.0-release"))

    def test_empty_uiversion_newer_date_is_update(self):
        self.api.details["7032"] = detail(ver="", date=1796197293000)
        p = self.setup_pkg(dict(source="WI", version="4.5.0", wi_ident="7032:", wi_date="2020-01-01T00:00:00Z"))
        self.assertEqual(p.status, core.UPDATE)
        p = self.setup_pkg(dict(source="WI", version="4.5.0", wi_ident="7032:", wi_date="2099-01-01T00:00:00Z"))
        self.assertEqual(p.status, core.NEWER)

    def test_same_version_is_current(self):
        p = self.setup_pkg(dict(source="WI", version="4.5.0", wi_ident="7032:v4.5.0-release", wi_date="x"))
        self.assertEqual(p.status, core.CURRENT)

    def test_new_version_and_newer_date_is_update(self):
        p = self.setup_pkg(dict(source="WI", version="4.4", wi_ident="7032:v4.4.0", wi_date="2026-01-01T00:00:00Z"))
        self.assertEqual(p.status, core.UPDATE)

    def test_new_version_without_known_date_is_update(self):
        p = self.setup_pkg(dict(source="WI", version="4.4", wi_ident="7032:v4.4.0"))
        self.assertEqual(p.status, core.UPDATE)

    def test_same_version_newer_date_stays_current(self):
        p = self.setup_pkg(dict(source="WI", version="4.5", wi_ident="7032:v4.5.0-release", wi_date="2020-01-01T00:00:00Z"))
        self.assertEqual(p.status, core.CURRENT)

    def test_other_version_older_date_is_local_newer(self):
        p = self.setup_pkg(dict(source="WI", version="9", wi_ident="7032:v9.0", wi_date="2030-01-01T00:00:00Z"))
        self.assertEqual(p.status, core.NEWER)

    def test_without_record_compares_toc_version(self):
        self.assertEqual(self.setup_pkg(version="4.0.0").status, core.UPDATE)

    def test_unknown_file(self):
        self.api.details = {}
        p = self.setup_pkg()
        self.assertEqual(p.status, core.NO_FOREVER)
        self.assertIn("WoWInterface:", p.note)

    def test_api_error_is_reported(self):
        make_addon(self.addons, "TomTomWI")
        self.mgr.assign_folders(["TomTomWI"], "TomTom", wi="7032")
        pkgs = self.mgr.scan()
        self.api.fail = core.ApiError("weg", "net")
        self.mgr.check(pkgs)
        self.assertEqual(pkgs[0].status, core.ERROR)

    def test_pin_skip_uses_date(self):
        p = self.setup_pkg(dict(source="WI", version="4.4", wi_ident="7032:v4.4.0"))
        self.mgr.skip_newer(p.key, p.remote)
        self.mgr.recheck(p)
        self.assertEqual(p.status, core.SKIPPED)
        newer = detail(ver="v4.6.0", date=1796197293000 + 86400000)
        self.api.details["7032"] = newer
        self.mgr._wi_pre.clear()
        self.mgr.recheck(p)
        self.assertEqual(p.status, core.UPDATE)

    def test_changelog_and_versions(self):
        p = self.setup_pkg()
        self.assertEqual(self.mgr.changelog(p), "# Changelog\n- neu")
        vers, more = self.mgr.versions(p)
        self.assertEqual(([v.ident for v in vers], more), (["7032:v4.5.0-release"], False))


class DownloadTests(ManagerCase):
    def setUp(self):
        super().setUp()
        # Die Testdatei 7032 liefert absichtlich fremde Ordnernamen; ohne Zuordnung bleibt die Identitaetspruefung aussen vor
        patch = mock.patch("wfa_plan.source_entry", lambda *_a: None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_retail_only_zip_is_refused(self):
        cand = self.mgr.wi_candidate("7032")
        with self.download_from(self.zip_of("TomTomWI", 110000)):
            with self.assertRaises(core.ApiError) as cm:
                self.mgr.plan_candidate(cand)
        self.assertIn("nicht für WoW: Forever", str(cm.exception))
        self.assertEqual(list(self.mgr.paths.cache.glob("stage-*")), [])
        self.assertFalse((self.addons / "TomTomWI").exists())

    def test_forever_zip_installs_and_is_remembered(self):
        cand = self.mgr.wi_candidate("7032")
        with self.download_from(self.zip_of("TomTomWI", 16001)):
            plan = self.mgr.plan_candidate(cand)
        self.assertEqual((plan.key, plan.source, plan.install_folders), ("wi-7032", "WI", ["TomTomWI"]))
        res = self.mgr.apply([plan])
        self.assertTrue(res[0].ok, res[0].message)
        rec = self.mgr.cfg["installed"]["wi-7032"]
        self.assertEqual((rec["wi_ident"], rec["source"]), ("7032:v4.5.0-release", "WI"))
        self.assertTrue(rec["wi_date"].startswith("2026-12-02"))
        self.assertEqual(self.mgr.cfg["packages"]["wi-7032"]["wi"], "7032")
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        p = next(x for x in pkgs if x.key == "wi-7032")
        self.assertEqual((p.status, self.mgr.installed_ident(p)), (core.CURRENT, "7032:v4.5.0-release"))
        self.assertFalse([u for u in self.api.calls if "filelist" in u])   # Katalog nicht noetig

    def test_update_of_assigned_package(self):
        make_addon(self.addons, "TomTomWI", version="4.4.0")
        self.mgr.assign_folders(["TomTomWI"], "TomTom", wi="7032")
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        p = pkgs[0]
        self.assertEqual(p.status, core.UPDATE)
        with self.download_from(self.zip_of("TomTomWI", 16001)):
            plan = self.mgr.plan_update(p)
        self.assertTrue(self.mgr.apply([plan])[0].ok)

    def test_download_way_and_missing_url(self):
        r = wi.remote_of(detail())
        self.assertEqual(self.mgr._download_ways(r), [("WoWInterface", r.url, None, False)])
        r.url = None
        self.assertEqual(self.mgr._download_ways(r), [])


class InputAndListTests(ManagerCase):
    def test_cf_error_kept_when_wi_search_empty_or_fails(self):
        for exc_kind in ("nokey", "forbidden"):
            with mock.patch.object(self.mgr, "search", side_effect=core.ApiError("cf", exc_kind)):
                self.mgr.__dict__.pop("_wi_state", None)
                (self.mgr.paths.cache / wi.CATALOG_FILE).unlink(missing_ok=True)
                self.api.fail = core.ApiError("weg", "net")
                with self.assertRaises(core.ApiError) as cm:
                    self.mgr.resolve_input("TomTom")
                self.assertEqual(cm.exception.kind, exc_kind)
                self.api.fail = None
                self.mgr.__dict__.pop("_wi_state", None)
                with self.assertRaises(core.ApiError) as cm:
                    self.mgr.resolve_input("zzzzzzunbekannt")
                self.assertEqual(cm.exception.kind, exc_kind)
        with mock.patch.object(self.mgr, "search", side_effect=core.ApiError("cf", "nokey")):
            self.assertEqual([c.source for c in self.mgr.resolve_input("TomTom")], ["WI"])


    def test_resolve_input(self):
        for text in ("wi:7032", "https://www.wowinterface.com/downloads/info7032-TomTom.html"):
            c = self.mgr.resolve_input(text)[0]
            self.assertEqual((c.source, c.ident, c.name, c.page_url),
                             ("WI", "7032", "TomTom", "https://www.wowinterface.com/downloads/info7032"))

    def test_free_text_without_cf_key_searches_catalog(self):
        # TomTom hat eine zugeordnete zweite Quelle: sie ersetzt den gleichen WoWInterface-Treffer
        self.assertEqual([c.ident for c in self.mgr.resolve_input("TomTom")], [18808])

    def test_cf_digit_without_key_needs_second_source(self):
        with self.assertRaises(core.ApiError) as cm:
            self.mgr.resolve_input("999999999")
        self.assertEqual(cm.exception.kind, "nokey")

    def test_wfa1_roundtrip(self):
        make_addon(self.addons, "TomTomWI")
        self.mgr.assign_folders(["TomTomWI"], "TomTom", wi="7032")
        pkgs = self.mgr.scan()
        data = self.mgr.export_data(pkgs)
        self.assertEqual([i["source"] for i in data["packages"]], ["wi:7032"])
        text = core.export_text(data)
        self.assertEqual(text, "WFA1 wi:7032")
        back = core.parse_import(text)
        self.assertEqual([e["source"] for e in back], ["wi:7032"])
        json_back = core.parse_import(json.dumps(data))
        self.assertEqual(json_back[0]["source"], "wi:7032")
        mixed = core.parse_import("WFA1 cf:18808 wowi:7032@beta gh:Owner/Repo WI:5")
        self.assertEqual([e["source"] for e in mixed], ["cf:18808", "wi:7032", "gh:Owner/Repo", "wi:5"])
        prev = self.mgr.import_preview(back)
        self.assertEqual((prev[0]["installed"], prev[0]["name"]), (True, "WoWInterface 7032"))
        c = self.mgr.import_candidate(dict(source="wi:7032", name="TomTom"))
        self.assertEqual((c.source, c.ident, c.page_url), ("WI", "7032", "https://www.wowinterface.com/downloads/info7032"))

    def test_package_for_candidate(self):
        pk = self.mgr.package_for_candidate(self.mgr.wi_candidate("7032"))
        self.assertEqual((pk.key, pk.source, pk.meta), ("wi-7032", "WI", {"wi": "7032"}))


if __name__ == "__main__":
    unittest.main()

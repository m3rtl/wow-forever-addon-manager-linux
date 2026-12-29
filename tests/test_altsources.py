"""Zweite Quellen: Zuordnungsdatei, GitHub ohne API, Installieren ohne Schluessel (alles offline)."""
import json
import os
import shutil
import unittest
from unittest import mock

from helpers import ROOT, OfflineCase, make_addon, make_wow, make_zip

import wfa_altsources as A
import wfa_core as core
import wfa_packs as P
from wfa_pins import _pin_record, _remote_newer
from wfa_toc import forever_toc


def release_zip(path, folder, cid=None, interface=16001, version="2.0", toc="{f}.toc", deps=""):
    head = f"## Interface: {interface}\n## Title: {folder}\n## Version: {version}\n"
    head += (f"## X-Curse-Project-ID: {cid}\n" if cid else "") + (f"## Dependencies: {deps}\n" if deps else "")
    return make_zip(path, {f"{folder}/{toc.format(f=folder)}": head})


class DataTests(unittest.TestCase):
    """Die ausgelieferte Zuordnung selbst."""

    def test_every_entry_has_source_folders_and_proof(self):
        self.assertGreaterEqual(len(A.entries()), 40)
        for cid, e in A.entries().items():
            with self.subTest(cid=cid):
                self.assertTrue(e["name"])
                self.assertIn(e["vfolder"], e["folders"])
                self.assertIn(e["proof"]["kind"], ("toc", "readme"))
                self.assertTrue(e["proof"]["evidence"])
                if e.get("included_in"):
                    self.assertIn(e["included_in"], A.entries())
                else:
                    self.assertRegex(e["source"], r"^(gh:[\w.-]+/[\w.-]+|wi:\d+)$")
                    self.assertNotIn("mirror", e["source"].lower())

    def test_replacements_point_to_entries(self):
        for cid, other in A.load()["replacements"].items():
            self.assertNotIn(cid, A.entries())
            self.assertIn(other, A.entries())

    def test_starter_packs_are_known_or_honestly_browser_only(self):
        ids = {int(a.source[3:]) for p in P.starter_packs() for a in p.addons}
        self.assertEqual(len(ids), 52)
        self.assertGreaterEqual(sum(1 for i in ids if A.entry(i)), 36)


class WebReleaseTests(unittest.TestCase):
    def test_pick_release_prefers_forever_without_nolib(self):
        doc = {"releases": [
            {"filename": "a-retail.zip", "metadata": [{"flavor": "mainline", "interface": 120107}]},
            {"filename": "a-nolib.zip", "nolib": True, "metadata": [{"flavor": "forever", "interface": 16001}]},
            {"filename": "a.zip", "metadata": [{"flavor": "forever", "interface": 16001}]}]}
        self.assertEqual(A.pick_release(doc), "a.zip")
        self.assertIsNone(A.pick_release({"releases": doc["releases"][:1]}))

    def test_latest_without_api_uses_release_json(self):
        doc = {"releases": [{"filename": "X-forever.zip", "metadata": [{"interface": 16001}]}]}
        with mock.patch.object(A, "_final_url", return_value="https://github.com/a/b/releases/tag/bundle/v1.2%2Bv3"), \
                mock.patch.object(A, "http_json", return_value=doc) as hj:
            rem = A.web_latest("a/b", {"tag_prefix": "bundle/"})
        self.assertEqual((rem.source, rem.ident, rem.filename), ("GH", "bundle/v1.2+v3", "X-forever.zip"))
        self.assertEqual(rem.url, "https://github.com/a/b/releases/download/bundle/v1.2+v3/X-forever.zip")
        self.assertNotIn("api.github.com", hj.call_args.args[0])

    def test_latest_falls_back_to_name_template(self):
        with mock.patch.object(A, "_final_url", return_value="https://github.com/a/b/releases/tag/v3.2"), \
                mock.patch.object(A, "http_json", side_effect=core.ApiError("404", "http", 404)):
            rem = A.web_latest("a/b", {"asset": "B-{version}-forever.zip"})
            self.assertIsNone(A.web_latest("a/b", {}))
        self.assertEqual(rem.filename, "B-3.2-forever.zip")


class NoKeyCase(OfflineCase):
    """Manager ohne Schluessel; GitHub-Releases und Downloads kommen aus dem Temp-Ordner."""

    DATA = {"addons": {
        "111": {"name": "Haupt", "source": "gh:autor/haupt", "folders": ["Haupt"], "vfolder": "Haupt"},
        "222": {"name": "Daten", "source": "gh:autor/daten", "folders": ["Daten"], "vfolder": "Daten"},
        "333": {"name": "Anders", "source": "gh:autor/anders", "folders": ["Anders"], "vfolder": "Anders"},
        "444": {"name": "Beilage", "included_in": 111, "folders": ["Haupt"], "vfolder": "Haupt"}},
        "replacements": {"900": {"cf": 333}}}

    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        data = dict(addons={int(k): dict(v, cf=int(k)) for k, v in self.DATA["addons"].items()},
                    replacements={900: 333})
        self.tag = "v1.0"
        self.zips = {"haupt": dict(folder="Haupt", cid=111, deps="Daten"),
                     "daten": dict(folder="Daten"), "anders": dict(folder="Anders", cid=333)}
        for patch in (mock.patch.object(A, "load", lambda: data),
                      mock.patch.object(A, "web_latest", self.web_latest),
                      mock.patch("wfa_plan.download_file", self.download),
                      mock.patch("wfa_manager.github_token", lambda: None),
                      mock.patch.object(A, "github_token", lambda: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.mgr = core.Manager(addons_dir=self.addons)
        self.mgr.wow_running = lambda: False

    def web_latest(self, repo, e):
        name = repo.split("/")[1]
        return core.Remote(self.tag[1:], self.tag, "GH", f"https://github.com/{repo}/{name}.zip", self.tag, f"{name}.zip")

    def download(self, url, dest, **_kw):
        spec = dict(self.zips[url.rsplit("/", 1)[1][:-4]], version=self.tag[1:])
        release_zip(dest, spec.pop("folder"), **spec)
        return os.path.getsize(dest)

    def pack(self, *ids):
        return P.parse_pack(json.dumps({"format": "wfa-pack-1", "id": "t", "name": "T",
                                        "addons": [{"id": f"cf:{i}", "name": f"A{i}"} for i in ids]}))

    def install(self, *ids):
        with mock.patch.object(self.mgr, "wow_running", lambda: False):
            return P.apply(self.mgr, self.pack(*ids), wow_ok=True)

    def test_pack_installs_with_dependency_and_same_key_as_with_key(self):
        res = self.install(111, 444)
        self.assertTrue(res.ok, [i.message for i in res.items])
        pkgs = {p.key: p for p in self.mgr.scan()}
        self.assertEqual(sorted(pkgs), ["cf-111", "cf-222"])   # Abhaengigkeit aus der TOC kommt mit
        self.assertEqual(pkgs["cf-222"].cf_mod_id, 222)         # auch ohne Projekt-ID in der TOC
        self.assertIn(444, self.mgr._installed_ids)             # Beilage gilt als installiert

    def test_key_added_later_does_not_duplicate(self):
        self.install(111)
        self.mgr.set_cf_key("schluessel")
        pkgs = self.mgr.scan()
        self.assertEqual(sorted(p.key for p in pkgs), ["cf-111", "cf-222"])
        self.assertEqual(sorted(f for p in pkgs for f in p.folders), ["Daten", "Haupt"])
        st = P.status(self.mgr, self.pack(111, 222))
        self.assertEqual([r.state for r in st.rows], ["installed", "installed"])

    def test_updates_run_through_second_source(self):
        self.install(111)
        self.tag = "v2.0"
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        self.assertEqual({p.key: p.status for p in pkgs}, {"cf-111": core.UPDATE, "cf-222": core.UPDATE})
        plans = [self.mgr.plan_update(p) for p in pkgs]
        self.assertTrue(all(r.ok for r in self.mgr.apply(plans)))
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        self.assertEqual({p.status for p in pkgs}, {core.CURRENT})

    def test_hand_installed_addon_gets_update_source(self):
        make_addon(self.addons, "Haupt", extra_toc="## X-Curse-Project-ID: 111")
        pkgs = self.mgr.scan()
        self.assertEqual(pkgs[0].meta.get("gh"), "autor/haupt")

    def test_curseforge_only_is_named_and_offers_replacement(self):
        st = P.status(self.mgr, self.pack(900, 901))
        self.assertEqual([(r.state, r.other) for r in st.rows], [("browser", "cf:333"), ("browser", "")])
        self.assertEqual(st.missing_required, [])
        res = self.install(900, 901)
        self.assertEqual([i.status for i in res.items], ["skipped", "skipped"])
        self.install(333)
        self.assertEqual(P.status(self.mgr, self.pack(900)).rows[0].state, "replaced")

    def test_new_addon_list_is_not_empty(self):
        cands, more = self.mgr.browse()
        self.assertEqual(([c.ident for c in cands], more), ([333, 222, 111], False))
        self.assertEqual([c.ident for c in self.mgr.browse("haupt")[0]], [111])
        self.assertEqual(self.mgr.categories(), [])


class CamelotTocTests(OfflineCase):
    def test_camelot_toc_counts_as_forever(self):
        d = self.tmp / "Beispiel"
        d.mkdir()
        (d / "Beispiel.toc").write_text("## Interface: 120105\n", "utf-8")
        for name in ("Beispiel_Camelot.toc", "Beispiel-Camelot.toc"):
            (d / name).write_text("## Interface: 16001\n## Version: 3\n", "utf-8")
            self.assertEqual(forever_toc(d, 16001)[0], "ok")
            (d / name).unlink()
        self.assertEqual(forever_toc(d, 16001)[0], "nein")


class IdentityTests(NoKeyCase):
    """Ein uebernommenes oder umbenanntes Repo darf nichts Fremdes ersetzen."""

    def deliver(self, *folders, cid=111, main="Haupt"):
        def download(url, dest, **_kw):
            files = {}
            for f in folders:
                head = "## Interface: 16001\n## Version: 9\n"
                if f == main and cid:
                    head += f"## X-Curse-Project-ID: {cid}\n"
                files[f"{f}/{f}.toc"] = head
            make_zip(dest, files)
            return os.path.getsize(dest)
        patch = mock.patch("wfa_plan.download_file", download)
        patch.start()
        self.addCleanup(patch.stop)

    def refused(self, fn):
        with self.assertRaises(core.ApiError) as cm:
            fn()
        self.assertEqual(cm.exception.kind, "identity")
        return str(cm.exception)

    def test_foreign_folder_is_refused_and_old_addon_stays(self):
        make_addon(self.addons, "Questie", version="1.0")
        self.mgr.scan()
        self.deliver("Haupt", "Questie")
        self.assertIn("Questie", self.refused(lambda: self.mgr.plan_alt(111, "Haupt")))
        self.assertEqual(forever_toc(self.addons / "Questie", 16001)[1], "1.0")
        self.assertFalse((self.addons / "Haupt").exists())

    def test_wrong_project_id_and_missing_main_folder(self):
        self.deliver("Haupt", cid=999)
        self.refused(lambda: self.mgr.plan_alt(111, "Haupt"))
        self.deliver("Haupt", cid=None)   # Beleg war die TOC-ID: fehlt sie, ist es nicht belegt
        with mock.patch.dict(A.entries()[111], {"proof": {"kind": "toc"}}):
            self.refused(lambda: self.mgr.plan_alt(111, "Haupt"))
        self.deliver("Haupt_Extra")
        self.assertIn("Hauptordner", self.refused(lambda: self.mgr.plan_alt(111, "Haupt")))

    def test_update_is_checked_too(self):
        self.install(111)
        self.tag = "v2.0"
        pkgs = {p.key: p for p in self.mgr.scan()}
        self.mgr.check(list(pkgs.values()))
        self.deliver("Haupt", "Daten")   # Ordner eines anderen Addons
        self.refused(lambda: self.mgr.plan_update(pkgs["cf-111"]))
        self.assertEqual(forever_toc(self.addons / "Haupt", 16001)[1], "1.0")

    def test_new_folder_of_same_addon_needs_confirmation(self):
        self.deliver("Haupt", "Haupt_Optionen")
        plan = self.mgr.plan_alt(111, "Haupt")
        self.assertTrue(plan.needs_strong_confirm)
        self.assertIn("Haupt_Optionen", " ".join(plan.warnings))
        self.assertFalse((self.addons / "Haupt").exists())
        self.assertTrue(self.mgr.apply([plan])[0].ok)
        self.assertFalse(self.mgr.plan_alt(111, "Haupt").needs_strong_confirm)   # einmal zugestimmt reicht

    def test_wowinterface_source_is_checked(self):
        with mock.patch.dict(A.entries()[111], {"source": "wi:5"}), \
                mock.patch.object(self.mgr, "wi_remote",
                                  lambda uid: core.Remote("9", "9", "WI", "https://example/x.zip", "5:9", "x.zip")):
            self.deliver("Haupt", "Questie")
            self.refused(lambda: self.mgr.plan_alt(111, "Haupt"))

    def test_redirect_to_other_owner_is_not_followed(self):
        with mock.patch.object(A, "_final_url", return_value="https://github.com/fremd/haupt/releases/tag/v1"):
            with self.assertRaises(core.ApiError) as cm:
                A.latest_tag("autor/haupt")
        self.assertEqual(cm.exception.kind, "identity")
        rem = core.Remote("2", "v2", "GH", "https://github.com/fremd/haupt/releases/download/v2/h.zip", "v2", "h.zip")
        self.refused(lambda: self.mgr._plan_remote(rem, "cf-111", "Haupt", {"gh": "autor/haupt"}, 111))


class ExistingUserTests(NoKeyCase):
    """Wer schon bisher ueber die API kam, behaelt Datum und Aenderungstext."""

    def api(self, *_a):
        return core.Remote("2.0", "v2.0", "GH", "https://github.com/autor/haupt/x.zip", "v2.0", "x.zip",
                           notes="Neu", file_date="2026-12-01T00:00:00Z")

    def test_token_and_key_users_use_the_api(self):
        self.assertFalse(self.mgr.gh_prefer_api("autor/haupt"))
        with mock.patch.object(A, "github_token", lambda: "t"):
            self.assertTrue(self.mgr.gh_prefer_api("autor/haupt"))
        self.mgr.set_cf_key("schluessel")
        self.assertTrue(self.mgr.gh_prefer_api("autor/haupt"))
        with mock.patch.object(A, "gh_latest", self.api):
            rem = A.gh_remote("autor/haupt", {}, {1}, True)
        self.assertEqual((rem.notes, rem.file_date[:4]), ("Neu", "2026"))

    def test_own_package_keeps_api_and_rate_limit_falls_back(self):
        self.mgr.cfg["packages"]["gh-x"] = dict(key="gh-x", gh="autor/haupt")
        self.assertTrue(self.mgr.gh_prefer_api("autor/haupt"))
        limit = mock.Mock(side_effect=core.ApiError("Limit", "rate"))
        with mock.patch.object(A, "gh_latest", limit):
            self.assertEqual(A.gh_remote("autor/haupt", {}, {1}, True).notes, "")
        limit.assert_called_once()

    def test_package_asset_rule_counts_without_api(self):
        with mock.patch.object(A, "web_latest", lambda repo, e: e):
            web = A.gh_remote("autor/haupt", {"asset_regex": "-Forever", "tag_prefix": "p/"}, {1})
        self.assertEqual((web["asset_regex"], web["tag_prefix"]), ("-Forever", "p/"))

    def test_changelog_is_loaded_on_demand_or_linked(self):
        rem = core.Remote("2.0", "v2.0", "GH", "u", "v2.0", "x.zip", "https://github.com/autor/haupt/releases/tag/v2.0")
        pkg = core.Package("cf-111", "Haupt", [], remote=rem, meta={"gh": "autor/haupt"})
        with mock.patch("wfa_plan.release_info", side_effect=core.ApiError("Limit", "rate")):
            self.assertIn(rem.page_url, self.mgr.changelog(pkg))
        with mock.patch("wfa_plan.release_info", return_value=("Behoben", "2026-12-02T00:00:00Z")):
            self.assertEqual(self.mgr.changelog(pkg), "Behoben")
        self.assertEqual(rem.file_date, "2026-12-02T00:00:00Z")


class PinSourceTests(unittest.TestCase):
    """„Auslassen“ darf nach einem Quellenwechsel nicht haengen bleiben."""

    @staticmethod
    def gh(version):
        return core.Remote(version, "v" + version, "GH", "u", "v" + version, "a.zip")

    @staticmethod
    def cf(version, ident=999999):
        return core.Remote(version, version, "CF", "u", ident, "a.zip", file_date="2027-01-01T00:00:00Z")

    def test_compare_by_version_across_sources(self):
        pin = _pin_record("skip", self.cf("2.0", 5))
        self.assertEqual(pin["source"], "CF")
        cfref = pin["ref"]
        self.assertFalse(_remote_newer(self.gh("2.0"), cfref))
        self.assertTrue(_remote_newer(self.gh("2.1"), cfref))
        ghref = _pin_record("skip", self.gh("2.0"))["ref"]
        self.assertFalse(_remote_newer(self.cf("2.0"), ghref))   # trotz neuerem Datum dieselbe Version
        self.assertTrue(_remote_newer(self.cf("3.0"), ghref))

    def test_old_pins_and_incomparable_versions(self):
        old = dict(ident=123456, file_date="2026-12-01T00:00:00Z", version="1.0", display="1.0")
        self.assertTrue(_remote_newer(self.gh("2.0"), old))
        self.assertFalse(_remote_newer(self.gh("1.0"), old))
        self.assertTrue(_remote_newer(self.gh("r847"), old))   # nicht vergleichbar: wieder anzeigen
        self.assertTrue(_remote_newer(self.gh("2.0"), dict(old, version="20261201", display="")))


class FakeCurseForge:
    """CurseForge-Attrappe: kennt Haupt und Daten, liefert fuer Haupt eine neuere Datei."""

    FILE = dict(id=7, displayName="Haupt-3.0.zip", fileName="Haupt-3.0.zip", releaseType=1, sortableGameVersions=[{"gameVersionTypeId": 1}],
                fileDate="2027-01-01T00:00:00Z", downloadUrl="https://example/haupt.zip")

    def get(self, _cf, path, **_params):
        if path.endswith("version-types"):
            return {"data": [{"id": 1, "name": "Forever"}]}
        return {"data": [self.FILE] if "/111/files" in path else []}

    def post(self, _cf, path, _body):
        if "fingerprints" in path:
            return {"data": {}}
        return {"data": [{"id": i, "name": n} for i, n in ((111, "Haupt"), (222, "Daten"))]}


class KeyRoundTripTests(NoKeyCase):
    def state(self):
        pkgs = self.mgr.scan()
        self.mgr.check(pkgs)
        self.assertEqual(sorted(p.key for p in pkgs), ["cf-111", "cf-222"])
        self.assertEqual(sorted(f for p in pkgs for f in p.folders), ["Daten", "Haupt"])
        self.assertEqual(sorted(f.name for f in self.addons.iterdir()), ["Daten", "Haupt"])
        return {p.key: p for p in pkgs}

    def test_key_added_and_removed_again_creates_no_duplicates(self):
        fake = FakeCurseForge()
        from wfa_sources import CurseForge
        for name in ("get", "post"):
            fn = getattr(fake, name)
            patch = mock.patch.object(CurseForge, name, lambda cf, *a, _fn=fn, **kw: _fn(cf, *a, **kw))
            patch.start()
            self.addCleanup(patch.stop)
        self.install(111)
        self.state()
        self.mgr.set_cf_key("schluessel")
        pkg = self.state()["cf-111"]
        self.assertEqual(pkg.remote.source, "CF")
        self.assertTrue(self.mgr.apply([self.mgr.plan_update(pkg)])[0].ok)
        self.state()
        self.mgr.set_cf_key("")
        pkg = self.state()["cf-111"]
        self.assertEqual(pkg.remote.source, "GH")
        self.assertTrue(self.mgr.apply([self.mgr.plan_update(pkg)])[0].ok)
        self.state()
        self.assertTrue(self.install(111, 222).ok)
        self.state()

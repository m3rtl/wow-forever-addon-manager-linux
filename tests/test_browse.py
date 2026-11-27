"""Addon-Browser im Kern: Suchparameter, Kategorien, Kandidaten-Felder, Package-Huelle fuer die Versionswahl."""
import unittest
from unittest import mock

import wfa_core as core
from helpers import OfflineCase, make_wow
from wfa_sources import CurseForge

MOD = {
    "id": 987654, "name": "Questie", "slug": "questie", "summary": "Quests", "downloadCount": 10,
    "authors": [{"id": 77, "name": "Aero"}],
    "categories": [{"id": 1001, "name": "Quests"}, {"id": 1002, "name": "Map"}, {"name": "ohne ID"}],
    "links": {"websiteUrl": "https://www.curseforge.com/wow/addons/questie"},
    "latestFilesIndexes": [{"gameVersionTypeId": 99}],
}


class CurseForgeParamTests(unittest.TestCase):
    def setUp(self):
        self.cf = CurseForge("key")
        p = mock.patch.object(self.cf, "get", return_value={"data": []})
        self.get = p.start()
        self.addCleanup(p.stop)

    def params(self):
        return self.get.call_args.kwargs

    def test_defaults_keep_old_order(self):
        self.cf.browse("", 99, "downloads", 0, 20)
        self.assertEqual(self.params()["sortOrder"], "desc")
        self.assertNotIn("categoryId", self.params())
        self.assertNotIn("authorId", self.params())
        self.cf.browse("", 99, "name", 0, 20)
        self.assertEqual(self.params()["sortOrder"], "asc")

    def test_category_author_and_direction(self):
        self.cf.browse("bag", 99, "updated", 2, 20, category=1001, author=77, desc=False)
        p = self.params()
        self.assertEqual((p["categoryId"], p["authorId"], p["sortOrder"], p["index"], p["pageSize"]), (1001, 77, "asc", 40, 21))
        self.assertEqual(p["searchFilter"], "bag")

    def test_categories_drop_class_and_sort(self):
        self.get.return_value = {"data": [
            {"id": 1, "name": "Addons", "isClass": True, "classId": None},
            {"id": 12, "name": "Map", "classId": 1, "parentCategoryId": 1},
            {"id": 11, "name": "bags", "classId": 1, "parentCategoryId": 1},
            {"id": 13, "name": "Minimap", "classId": 1, "parentCategoryId": 12},
            {"id": 14, "name": "Fremd", "classId": 6},
            "kaputt",
        ]}
        cats = self.cf.categories()
        self.assertEqual([c["id"] for c in cats], [11, 12, 13])
        self.assertEqual([c["parent"] for c in cats], [None, None, 12])


class ManagerBrowseTests(OfflineCase):
    def setUp(self):
        super().setUp()
        self.mgr = core.Manager(addons_dir=make_wow(self.tmp))
        self.mgr.cfg["curseforge_api_key"] = "key"
        self.mgr.cfg["cf_forever_type_id"] = 99

    def test_candidate_carries_author_and_category_ids(self):
        c = self.mgr._candidate(MOD)
        self.assertEqual((c.author, c.author_id, c.slug), ("Aero", 77, "questie"))
        self.assertEqual(c.categories, ["Quests", "Map", "ohne ID"])
        self.assertEqual(c.category_ids, [1001, 1002, None])
        self.assertTrue(c.has_forever)

    def test_browse_passes_filters(self):
        with mock.patch.object(CurseForge, "browse", return_value=[MOD]) as b:
            cands, more = self.mgr.browse("q", "name", 1, 20, category=5, author=77, desc=True)
        self.assertEqual([c.ident for c in cands], [987654])
        self.assertFalse(more)
        self.assertEqual(b.call_args.kwargs, dict(category=5, author=77, desc=True))

    def test_categories_cached(self):
        with mock.patch.object(CurseForge, "categories", return_value=[dict(id=1, name="A", parent=None)]) as c:
            self.mgr.categories()
            self.mgr.categories()
        self.assertEqual(c.call_count, 1)

    def test_package_for_candidate(self):
        p = self.mgr.package_for_candidate(self.mgr._candidate(MOD))
        self.assertEqual((p.key, p.cf_mod_id, p.source, p.folders), ("cf-987654", 987654, "CF", []))
        self.assertIsNone(self.mgr.installed_ident(p))
        gh = self.mgr.package_for_candidate(core.Candidate("GH", "owner/Repo", "Repo"))
        self.assertEqual((gh.key, gh.meta["gh"], gh.page_url), ("gh-owner-Repo", "owner/Repo", "https://github.com/owner/Repo"))

    def test_versions_for_new_candidate_use_cf_files(self):
        p = self.mgr.package_for_candidate(self.mgr._candidate(MOD))
        f = {"id": 5, "displayName": "Questie 1.2", "fileName": "Questie-1.2.zip", "fileDate": "2026-01-01",
             "gameVersions": ["1.16.0"], "sortableGameVersions": [{"gameVersionTypeId": 99}], "releaseType": 1}
        with mock.patch.object(CurseForge, "get", return_value={"data": [f]}):
            remotes, more = self.mgr.versions(p)
        self.assertEqual([r.ident for r in remotes], [5])
        self.assertFalse(more)


if __name__ == "__main__":
    unittest.main()

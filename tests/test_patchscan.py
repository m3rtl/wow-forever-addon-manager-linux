"""Patch-Vorhersage: API-Vergleich, Lua-Analyse, Reparatur. Kleine eigene Beispiele, offline."""
import hashlib
import io
import os
import tarfile
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import OfflineCase, make_addon, make_wow, write

import wfa_patchapi as api
import wfa_patchfix as fx
import wfa_patchscan as ps
from wfa_core import Manager

D = "Interface/AddOns/Blizzard_APIDocumentationGenerated/"


def doc(namespace, functions, events="", env="All"):
    return (f'local X =\n{{\n Name = "X", Type = "System", Namespace = "{namespace}", Environment = "{env}",\n'
            f' Functions = {{ {functions} }},\n Events = {{ {events} }},\n}};\n')


def func(name, extra=""):
    return f'{{ Name = "{name}", Type = "Function", {extra} }},'


class FakeSource:
    parallel = 1

    def __init__(self, old, new):
        self.refs = {"old": old, "new": new}

    def tree(self, ref):
        return {p: str(hash(t)) for p, t in self.refs[ref].items()}

    def read(self, ref, path):
        return self.refs[ref].get(path, "")


def diff(names=None, events=(), templates=()):
    return {"names": names or {}, "events": {e: {"k": "event"} for e in events},
            "templates": {t: {} for t in templates}}


DIFF = diff({"C_Old.Gone": {"k": "removed"}, "OldGlobal": {"k": "removed", "new": "C_New.Global", "exact": True},
             "C_Nav": {"k": "removed"}, "C_Q.Dist": {"k": "restricted", "flags": ["RequiresX"]},
             "C_Chat.Send": {"k": "signature", "need": 3}, "GoneFrame": {"k": "frame"}},
            events=["OLD_EVENT"], templates=["OldTemplate"])


MIT = """MIT License

Copyright (c) 2024 Example

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def states(code, d=DIFF, rel="A/a.lua"):
    return [(f.state, f.name, f.line) for f in ps.analyze({rel: code}, d)]


def worst(code):
    return ps.judge(ps.analyze({"A/a.lua": code}, DIFF))


class AnalyzeTest(unittest.TestCase):
    def test_direct_call_with_line(self):
        self.assertEqual(states("local a = 1\nlocal x = C_Old.Gone(a)\n"), [(ps.BROKEN, "C_Old.Gone", 2)])

    def test_aliases(self):
        for code in ("local f = C_Old.Gone\nf(1)", "local C = C_Old\nC.Gone()", '_G["OldGlobal"]()',
                     "_G.OldGlobal()", 'local t = _G["C_Old"]\nt["Gone"]()', 'getglobal("OldGlobal")()'):
            self.assertEqual(worst(code), ps.BROKEN, code)

    def test_guards(self):
        for code in ("if C_Old.Gone then C_Old.Gone() end",
                     "if C_Old and C_Old.Gone then\n C_Old.Gone()\nend",
                     "local f = C_Old.Gone\nif f then f() end",
                     "local ok = C_Old.Gone and C_Old.Gone()",
                     "if not C_Old.Gone then return end\nC_Old.Gone()",
                     "pcall(C_Old.Gone, 1)",
                     "pcall(function() C_Old.Gone() end)",
                     "if C_New and C_New.Global then C_New.Global() else OldGlobal() end",
                     "local G = C_New and C_New.Global or OldGlobal\nG()",
                     "if not OldGlobal then function OldGlobal() end end\nOldGlobal()",
                     "local function OldGlobal() end\nOldGlobal()"):
            self.assertEqual(worst(code), ps.FINE, code)

    def test_guard_ends_with_block(self):
        self.assertEqual(states("if C_Old.Gone then end\nC_Old.Gone()"), [(ps.BROKEN, "C_Old.Gone", 2)])

    def test_comments_strings_and_methods_are_not_code(self):
        code = '-- OldGlobal()\n--[[\nC_Old.Gone()\n]]\nlocal s = "OldGlobal()"\nobj:OldGlobal()\nt.OldGlobal()\n'
        self.assertEqual(worst(code), ps.FINE)

    def test_version_branch_is_only_a_risk(self):
        self.assertEqual(worst("if select(4, GetBuildInfo()) > 1 then OldGlobal() end"), ps.RISK)
        self.assertEqual(worst("if isClassic then OldGlobal() end"), ps.FINE)
        self.assertEqual(worst("if not isRetail then return end\nOldGlobal()"), ps.BROKEN)

    def test_missing_namespace_and_frame(self):
        self.assertEqual(worst("local d = C_Nav.Distance"), ps.BROKEN)
        self.assertEqual(worst("GoneFrame:Show()"), ps.BROKEN)

    def test_restriction_and_signature(self):
        self.assertEqual(worst("C_Q.Dist(1)"), ps.RISK)
        self.assertEqual(worst('C_Chat.Send("a", "b")'), ps.RISK)
        self.assertEqual(worst('C_Chat.Send("a", "b", "PARTY")'), ps.FINE)

    def test_locked_and_still_mentioned_names_are_only_to_be_tested(self):
        d = diff({"Lk": {"k": "locked"}, "Old": {"k": "removed", "seen": True}})
        for code in ("Lk()", "Old()"):
            self.assertEqual(ps.judge(ps.analyze({"A/a.lua": code}, d)), ps.RISK, code)

    def test_changed_value_kind_is_only_a_hint(self):
        d = diff({"C_A.F": {"k": "signature", "types": [[0, "string"]]}})
        self.assertEqual(states('C_A.F("x")', d), [(ps.NOTE, "C_A.F", 1)])
        self.assertEqual(states("C_A.F(value)", d), [])

    def test_own_definition_for_other_game_versions_does_not_count(self):
        for code in ("if isClassic then OldGlobal = function() end end\nOldGlobal()",
                     "if WOW_PROJECT_ID == 2 then function OldGlobal() end end\nOldGlobal()",
                     "local t = {\n OldGlobal = 1,\n}\nOldGlobal()"):
            self.assertNotEqual(worst(code), ps.FINE, code)
        for code in ("function OldGlobal() end\nOldGlobal()",
                     "if isRetail then OldGlobal = C_New.Global end\nOldGlobal()"):
            self.assertEqual(worst(code), ps.FINE, code)

    def test_broken_files_stay_fast(self):
        limit = 8       # waechst linear (rund 1 s); quadratisch waeren es Minuten. Luft fuer langsame Rechner
        for text in ("--[[" * 200_000, "a, " * 270_000 + "OldGlobal()", "OldGlobal " + "a, " * 270_000,
                     "if x then " * 80_000 + "OldGlobal()", "OldGlobal(" * 80_000, "\n" * 800_000 + "OldGlobal()",
                     "x = " + " " * 800_000 + "OldGlobal", "local " + "a," * 400_000 + "b = OldGlobal"):
            start = time.process_time()
            ps.analyze({"A/a.lua": text}, DIFF)
            api.strip_comments(text)
            api.lua_defs(text)
            self.assertLess(time.process_time() - start, limit, text[:20])
        start = time.process_time()
        ps.analyze({"A/a.xml": "<!--" * 200_000 + "OldTemplate"}, DIFF)
        self.assertLess(time.process_time() - start, limit)

    def test_words(self):
        self.assertEqual([ps._(ps.LABELS[v]) for v in (ps.BROKEN, ps.RISK, ps.UNKNOWN, ps.FINE)],
                         ["nutzt Entferntes", "nach dem Patch testen", "teilweise nicht prüfbar", "nichts gefunden"])
        self.assertIn("keine Garantie", ps.DISCLAIMER)

    def test_events_and_templates(self):
        self.assertEqual(worst('f:RegisterEvent("OLD_EVENT")'), ps.BROKEN)
        self.assertEqual(worst('local list = { "OLD_EVENT" }'), ps.RISK)
        self.assertEqual(worst('if event == "OLD_EVENT" then end'), ps.FINE)
        self.assertEqual(worst('CreateFrame("Frame", nil, UIParent, "OldTemplate")'), ps.BROKEN)
        self.assertEqual(states('<Ui>\n<Frame inherits="OldTemplate"/>\n</Ui>', rel="A/a.xml"),
                         [(ps.BROKEN, "OldTemplate", 2)])

    def test_runtime_names_are_reported_as_unknown(self):
        self.assertEqual(worst('local f = _G["OldGl" .. x]'), ps.UNKNOWN)
        self.assertEqual(worst("C_Old[name]()"), ps.UNKNOWN)
        self.assertEqual(worst("local f = _G[name]"), ps.FINE)


class TocTest(OfflineCase):
    def test_game_type_filter(self):
        toc = ("## Interface: 16001\nall.lua\nold.lua [AllowLoadGameType classic]\n"
               "new.lua [AllowLoadGameType camelot, mists]\nx.lua [ExcludeLoadGameType mainline]\n"
               "Locales\\[Game].lua\n")
        self.assertEqual(ps.toc_lines(toc), ["all.lua", "new.lua", "Locales/Camelot.lua"])
        self.assertEqual(ps.toc_lines("## AllowLoadGameType: standard\na.lua"), [])

    def test_only_loaded_files_are_read(self):
        d = make_addon(self.tmp, "A", files={"inc.xml": '<Ui><Script file="sub\\B.lua"/></Ui>',
                                             "sub/b.lua": "OldGlobal()", "unused.lua": "C_Old.Gone()"})
        write(d / "A.toc", "## Interface: 16001\ninc.xml\n")
        r = ps.scan_addon(d, DIFF)
        self.assertEqual((r.verdict, [(f.file, f.line) for f in r.findings]), (ps.BROKEN, [("A/sub/b.lua", 1)]))

    def test_scan_all_cache(self):
        make_addon(self.tmp / "addons", "A", files={"A.lua": "OldGlobal()"})
        cache = self.tmp / "scan.json"
        first = ps.scan_all(self.tmp / "addons", DIFF, cache, key="k")
        with mock.patch.object(ps, "scan_addon", side_effect=AssertionError):
            again = ps.scan_all(self.tmp / "addons", DIFF, cache, key="k")
        self.assertEqual(first["A"], again["A"])
        write(self.tmp / "addons/A/A.lua", "local a = 1")
        self.assertEqual(ps.scan_all(self.tmp / "addons", DIFF, cache, key="k")["A"].verdict, ps.FINE)


class ApiTest(unittest.TestCase):
    def test_build_diff(self):
        lib = "Interface/AddOns/Blizzard_Lib/"
        old = {D + "a.lua": doc("C_A", func("Stays") + func("Gone") + func("Locked") + func("Limited"),
                                '{ Name = "E", Type = "Event", LiteralName = "OLD_EVENT" },'),
               lib + "a.lua": "function Helper()\nend\nfunction Both()\nend\nlocal x = GetThing(1)\n",
               lib + "a.xml": '<Ui><Frame name="OldFrame"/><Frame name="Tmpl" virtual="true"/></Ui>',
               lib + "b.lua": "function Both()\nend\n"}
        new = {D + "a.lua": doc("C_A", func("Stays") + func("Locked", 'Environment = "SecureOnly",')
                                + func("Limited", "HasRestrictions = true,")),
               D + "b.lua": doc("C_B", func("GetThing")),
               lib + "a.lua": "local x = C_B.GetThing(1)\n", lib + "a.xml": "<Ui/>",
               lib + "b.lua": "function Both()\nend\n"}
        d = api.build_diff(FakeSource(old, new), "old", "new")
        names = d["names"]
        # "Both" steht in einer unveraenderten Datei derselben Bibliothek noch da
        self.assertEqual({n: e["k"] for n, e in names.items()},
                         {"C_A.Gone": "removed", "C_A.Locked": "locked", "C_A.Limited": "restricted",
                          "Helper": "removed", "OldFrame": "frame", "GetThing": "vanished"})
        self.assertEqual(names["GetThing"]["new"], "C_B.GetThing")
        self.assertIn("OLD_EVENT", d["events"])
        self.assertIn("Tmpl", d["templates"])

    def test_unchanged_doc_files_count_and_mentions_prevent_certainty(self):
        lib = "Interface/AddOns/Blizzard_Lib/a.lua"
        same = doc("C_U", func("Get"))
        src = FakeSource({D + "a.lua": doc("C_U", func("Get") + func("Cine")), D + "b.lua": same,
                          D + "c.lua": doc("C_Q", func("Used"))},
                         {D + "a.lua": doc("C_U", func("Other")), D + "b.lua": same, D + "c.lua": doc("C_Q", ""),
                          lib: "local x = C_Q.Used(1)\n"})
        names = api.build_diff(src, "old", "new")["names"]
        self.assertNotIn("C_U.Get", names)
        self.assertNotIn("seen", names["C_U.Cine"])
        self.assertTrue(names["C_Q.Used"]["seen"])

    def test_pure_type_rename_is_no_break(self):
        arg = 'Arguments = {{ {{ Name = "a", Type = "{}", Nilable = false }} }},'
        src = FakeSource({D + "a.lua": doc("C_A", func("F", arg.format("cstring")))},
                         {D + "a.lua": doc("C_A", func("F", arg.format("ChatType")))})
        self.assertEqual(api.build_diff(src, "old", "new")["names"], {})

    def test_replacement_must_exist_today_and_after_the_patch(self):
        lib = "Interface/AddOns/Blizzard_Deprecated/"
        fallback = {lib + "Blizzard_Deprecated.toc": "d.lua\n", lib + "d.lua": "OldName = C_X.NewName\n"}
        old = {D + "a.lua": doc("C_X", func("Other")), "Interface/AddOns/Blizzard_X/a.lua": "function OldName() end\n"}
        new = {D + "a.lua": doc("C_X", func("Other") + func("NewName")), **fallback}
        d = api.build_diff(FakeSource(old, new), "old", "new")
        self.assertNotIn("exact", d["names"]["OldName"])
        d = api.build_diff(FakeSource(old, new), "old", "new", upcoming=False)
        self.assertTrue(d["names"]["OldName"]["exact"])

    def test_no_previous_patch_is_said(self):
        live = [((1, 60, 1), "1.60.1", "b")]
        r = api.pick_refs(live, [])
        self.assertEqual(r["old"], r["new"])
        self.assertIn("Noch kein neuer Patch", ps.headline(r))
        with mock.patch.object(api, "refs", return_value=r):
            self.assertEqual(api.load("/nonexistent"), (r, None))

    def test_many_files_come_as_one_archive_and_old_states_are_removed(self):
        files = {f"Interface/AddOns/Blizzard_X/{i}.lua": f"x = {i}\n".encode() for i in range(api.ARCHIVE_FROM + 1)}
        tree = {p: hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest() for p, b in files.items()}

        def download(url, dest, **_kw):
            with tarfile.open(dest, "w:gz") as tar:
                for p, b in files.items():
                    info = tarfile.TarInfo("repo-ref/" + p)
                    info.size = len(b)
                    tar.addfile(info, io.BytesIO(b))

        import tempfile
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(api.wfa_http, "download_file", download):
            src = api.GitHubSource(tmp)
            src._trees["r"] = tree
            src.prefetch("r", list(files))
            self.assertEqual(src.read("r", "Interface/AddOns/Blizzard_X/3.lua"), "x = 3\n")
            self.assertEqual(list(Path(tmp).iterdir()), [])
            keep = Path(tmp) / "diff-new.json"
            for p in (keep, Path(tmp) / "diff-old.json", Path(tmp) / "tree-x.json"):
                p.write_text("{}")
            api._cleanup(Path(tmp), keep)
            self.assertEqual(list(Path(tmp).iterdir()), [keep])

    def test_function_can_leave_the_namespace_of_its_file(self):
        src = FakeSource({D + "a.lua": doc("", func("InCombat"))},
                         {D + "a.lua": doc("C_R", func("InCombat", 'Namespace = "",') + func("Other"))})
        self.assertEqual(api.build_diff(src, "old", "new")["names"], {})

    def test_standing_fallback_is_only_a_hint(self):
        lib = "Interface/AddOns/Blizzard_Deprecated/"
        files = {lib + "Blizzard_Deprecated.toc": "d.lua\n", lib + "d.lua": "OldName = C_X.NewName;\n"}
        d = api.build_diff(FakeSource(files, files), "old", "new")
        found = ps.analyze({"A/a.lua": "OldName()"}, d)
        self.assertEqual((ps.judge(found), [f.state for f in found]), (ps.FINE, [ps.NOTE]))

    def test_pick_refs(self):
        live = [((1, 60, 1), "1.60.1", "b"), ((1, 60, 0), "1.60.0", "a")]
        up = api.pick_refs(live, [((1, 60, 2), "1.60.2", "c")])
        self.assertEqual((up["old"], up["new"], up["upcoming"]), ("b", "c", True))
        last = api.pick_refs(live, [((1, 60, 1), "1.60.1", "c")])
        self.assertEqual((last["old"], last["new"], last["upcoming"]), ("a", "b", False))


class FixTest(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.mgr = Manager(addons_dir=self.addons, log=lambda _s: None)
        run = mock.patch.object(self.mgr, "wow_running", return_value=False)     # sonst zaehlt ein echtes WoW auf dem Rechner
        run.start()
        self.addCleanup(run.stop)
        code = ('local x = 1\r\nOldGlobal(x)\r\nC_Old.Gone(x)\r\nlocal y = C_Old.Gone()\r\n'
                'f:RegisterEvent("OLD_EVENT")\r\n')
        self.dir = make_addon(self.addons, "A", files={"A.lua": code.encode()})
        self.lua = self.dir / "A.lua"

    def plan(self):
        return fx.plan(self.addons, ps.scan_addon(self.dir, DIFF))

    def test_no_license_no_change(self):
        self.assertEqual(self.plan(), [])
        write(self.dir / "LICENSE", "All rights reserved.")
        self.assertIsNone(fx.license_of(self.dir))

    def test_preview_apply_undo(self):
        write(self.dir / "LICENSE", MIT)
        before = self.lua.read_bytes()
        fixes = self.plan()
        self.assertEqual([(f.line, f.new) for f in fixes],
                         [(2, "C_New.Global(x)"), (3, "if C_Old and C_Old.Gone then C_Old.Gone(x) end"),
                          (5, 'pcall(f.RegisterEvent, f, "OLD_EVENT")')])
        text = fx.diff_text(self.addons, fixes)
        self.assertIn("\n-OldGlobal(x)\n", text)
        self.assertIn("\n+C_New.Global(x)\n", text)
        self.assertEqual(self.lua.read_bytes(), before)
        fx.export_patch(self.addons, fixes, self.tmp / "a.patch")
        self.assertTrue((self.tmp / "a.patch").read_text().startswith("--- a/A/A.lua"))
        res = fx.apply(self.mgr, fixes)
        self.assertTrue(res.ok, res.message)
        self.assertIn(b"\r\nC_New.Global(x)\r\n", self.lua.read_bytes())
        self.assertEqual((self.mgr.paths.backups / res.backup_set / "A" / "A.lua").read_bytes(), before)
        self.assertIn("A", fx.applied(self.mgr))
        res = fx.undo(self.mgr, "A")
        self.assertTrue(res.ok, res.message)
        self.assertEqual(self.lua.read_bytes(), before)
        self.assertEqual(fx.applied(self.mgr), {})

    def test_license_positive_list(self):
        lic, toc = self.dir / "LICENSE", self.dir / "A.toc"
        head = toc.read_text()
        for text in ("Nutzung nur mit Erlaubnis des Autors.", "This is NOT public domain. Do not modify.",
                     "You may not modify this work. Not released under the GPL.", "CC BY-NC-ND 4.0",
                     "Copyright Bob. All rights reserved. Bundled LibStub is public domain.",
                     MIT + "\nDo not reupload.", MIT.replace("Copyright (c) 2024 Example", "Copyright 2024 X, no edits")):
            write(lic, text)
            self.assertIsNone(fx.license_of(self.dir), text[-40:])
        lic.unlink()
        write(self.dir / "LICENSE-LibDeflate.txt", "zlib License")
        self.assertIsNone(fx.license_of(self.dir))
        for value, want in (("MIT", "MIT"), ("GPL-3.0-or-later", "GPL"), ("MIT, but do not modify", None),
                            ("Darf nur mit Zustimmung", None)):
            write(toc, head + f"## X-License: {value}\n")
            self.assertEqual(fx.license_of(self.dir), want, value)

    @unittest.skipUnless(Path("/usr/share/common-licenses/GPL-3").is_file(), "Lizenztexte fehlen")
    def test_whole_gpl_text(self):
        text = Path("/usr/share/common-licenses/GPL-3").read_text("utf-8")
        write(self.dir / "LICENSE", text)
        self.assertEqual(fx.license_of(self.dir), "GPL")
        write(self.dir / "LICENSE", "Do not modify.\n" + text)
        self.assertIsNone(fx.license_of(self.dir))

    def test_only_own_regular_files(self):
        write(self.dir / "LICENSE", MIT)
        other = make_addon(self.addons, "Other", files={"o.lua": "OldGlobal()"})
        outside = self.tmp / "dev"
        write(outside / "l.lua", "OldGlobal()")
        write(self.dir / "libs" / "x.lua", "OldGlobal()")
        (self.dir / "Sub").symlink_to(outside, target_is_directory=True)
        (self.dir / "link.lua").symlink_to(outside / "l.lua")
        for rel in ("Other/o.lua", "A/../Other/o.lua", str(other / "o.lua"), "A/Sub/l.lua", "A/link.lua",
                    "A/libs/x.lua", "A"):
            self.assertIsNone(fx.safe_file(self.addons, "A", rel), rel)
            self.assertFalse(fx.apply(self.mgr, [fx.Fix("A", rel, 1, "OldGlobal()", "x()", "OldGlobal")]).ok)
        self.assertEqual((outside / "l.lua").read_text(), "OldGlobal()")
        write(self.dir / "A.toc", "## Interface: 16001\n..\\Other\\o.lua\nSub\\l.lua\n")
        self.assertEqual(self.plan(), [])

    def test_backup_must_contain_the_file(self):
        write(self.dir / "LICENSE", MIT)
        fixes, before = self.plan(), self.lua.read_bytes()
        with mock.patch.object(fx.shutil, "copytree", lambda _a, b, **_k: write(b / "A.lua", "leer")):
            self.assertFalse(fx.apply(self.mgr, fixes).ok)
        self.assertEqual(self.lua.read_bytes(), before)

    def test_second_repair_only_after_undo_and_partial_undo_is_no_success(self):
        write(self.dir / "LICENSE", MIT)
        second = self.dir / "B.lua"
        write(second, "OldGlobal()\n")
        write(self.dir / "A.toc", "## Interface: 16001\nA.lua\nB.lua\n")
        fixes, before = self.plan(), self.lua.read_bytes()
        a = [f for f in fixes if f.file == "A/A.lua"]
        self.assertTrue(fx.apply(self.mgr, a).ok)
        self.assertFalse(fx.apply(self.mgr, [f for f in fixes if f.file == "A/B.lua"]).ok)
        self.assertTrue(fx.undo(self.mgr, "A").ok)
        self.assertEqual(self.lua.read_bytes(), before)
        self.assertTrue(fx.apply(self.mgr, fixes).ok)
        write(second, "-- von Hand\n")
        res = fx.undo(self.mgr, "A")
        self.assertFalse(res.ok)
        self.assertIn("A/B.lua", res.message)
        self.assertEqual(self.lua.read_bytes(), before)

    def test_nothing_while_wow_runs(self):
        write(self.dir / "LICENSE", MIT)
        fixes, before = self.plan(), self.lua.read_bytes()
        for state in (True, None):
            with mock.patch.object(self.mgr, "wow_running", return_value=state):
                self.assertFalse(fx.apply(self.mgr, fixes).ok)
        self.assertEqual(self.lua.read_bytes(), before)
        self.assertTrue(fx.apply(self.mgr, fixes).ok)
        with mock.patch.object(self.mgr, "wow_running", return_value=True):
            self.assertFalse(fx.undo(self.mgr, "A").ok)

    def test_locked_gets_no_repair_and_guard_is_named(self):
        write(self.dir / "LICENSE", MIT)
        d = diff({"C_Old.Gone": {"k": "locked"}})
        self.assertEqual(fx.plan(self.addons, ps.scan_addon(self.dir, d)), [])
        res = fx.apply(self.mgr, self.plan())
        self.assertIn("die Funktion entfällt", res.message)

    def test_update_replaces_repair_and_stale_preview_is_refused(self):
        write(self.dir / "LICENSE", MIT)
        fixes = self.plan()
        self.assertTrue(fx.apply(self.mgr, fixes).ok)
        write(self.lua, "-- neue Version\n")
        self.assertEqual(fx.applied(self.mgr), {})
        self.assertFalse(fx.undo(self.mgr, "A").ok)
        self.assertFalse(fx.apply(self.mgr, fixes).ok)
        self.assertEqual(self.lua.read_text(), "-- neue Version\n")


class SecondReviewTest(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp)
        self.mgr = Manager(addons_dir=self.addons, log=lambda _s: None)
        run = mock.patch.object(self.mgr, "wow_running", return_value=False)     # sonst zaehlt ein echtes WoW auf dem Rechner
        run.start()
        self.addCleanup(run.stop)
        self.dir = make_addon(self.addons, "A", files={"A.lua": "OldGlobal()\n", "LICENSE": MIT})
        write(self.dir / "A.toc", "## Interface: 16001\nA.lua\n")

    def plan(self):
        return fx.plan(self.addons, ps.scan_addon(self.dir, diff({"OldGlobal": {"k": "removed"}})))

    def test_foreign_files_stay_untouched(self):
        self.assertTrue(self.plan())
        for rel in ("HereBeDragons/a.lua", "CallbackHandler-1.0/a.lua", "DRList-1.0.lua", "Sub/a.lua"):
            write(self.dir / rel, "OldGlobal()\n")
            write(self.dir / "Sub" / "Other.toc", "")
            self.assertIsNone(fx.safe_file(self.addons, "A", "A/" + rel), rel)
        for head in ("-- Copyright 2020 Someone Else\n", "--[[\n Do not modify.\n]]\n", "-- License: ARR\n",
                     'local l = LibStub:NewLibrary("X", 1)\n'):
            write(self.dir / "A.lua", head + "OldGlobal()\n")
            self.assertEqual(self.plan(), [], head)
        write(self.dir / "A.lua", "-- SPDX-License-Identifier: MIT\nOldGlobal()\n")
        self.assertTrue(self.plan())

    def test_copyright_line_only_year_and_name(self):
        for line in ("Copyright 2024 Bob. Redistribution prohibited.", "Copyright 2024 Bob, personal use",
                     "Copyright 2024 Bob - ask first", "Copyright 2024 Bob, noncommercial",
                     "Copyright 2024 Bob, forks banned", "(c) 2024 Bob. Private server folks stay away."):
            write(self.dir / "LICENSE", MIT.replace("Copyright (c) 2024 Example", line))
            self.assertIsNone(fx.license_of(self.dir), line)
        for line in ("Copyright (c) 2019-2024 J. R. Smith <j@example.org>", "© 2024 Example Team"):
            write(self.dir / "LICENSE", MIT.replace("Copyright (c) 2024 Example", line))
            self.assertEqual(fx.license_of(self.dir), "MIT", line)

    def test_failed_rollback_is_said(self):
        write(self.dir / "B.lua", "OldGlobal()\n")
        write(self.dir / "A.toc", "## Interface: 16001\nA.lua\nB.lua\n")
        real, calls = fx._write_bytes, []

        def broken(path, data):
            calls.append(path)
            if len(calls) > 1:
                raise OSError("voll")
            real(path, data)

        with mock.patch.object(fx, "_write_bytes", broken):
            res = fx.apply(self.mgr, self.plan())
        self.assertFalse(res.ok)
        self.assertIn("A/A.lua", res.message)
        self.assertIn("zurücknehmen", res.message)
        self.assertTrue(fx.undo(self.mgr, "A").ok)
        self.assertEqual((self.dir / "A.lua").read_text(), "OldGlobal()\n")

    def test_backup_of_an_active_repair_survives_pruning(self):
        res = fx.apply(self.mgr, self.plan())
        for _i in range(8):
            self.mgr._new_backup_dir()
        self.mgr._prune_backups()
        self.assertTrue((self.mgr.paths.backups / res.backup_set / "A" / "A.lua").is_file())
        self.assertTrue(fx.undo(self.mgr, "A").ok)
        self.assertEqual(list(self.mgr.paths.backups.glob("*/.wfa-keep")), [])

    def test_keep_mark_is_no_addon(self):
        old = (self.dir / "A.lua").read_bytes()
        res = fx.apply(self.mgr, self.plan())
        self.assertTrue(res.ok, res.message)
        bset = next(b for b in self.mgr.list_backups() if b.name == res.backup_set)
        self.assertTrue((Path(bset.path) / ".wfa-keep").is_file())
        self.assertEqual(bset.folders, ["A"])
        self.assertTrue(self.mgr.restore(bset).ok)
        self.assertEqual((self.dir / "A.lua").read_bytes(), old)
        self.assertFalse((self.dir.parent / ".wfa-keep").exists())
        self.assertFalse(Path(bset.path).exists())

    def test_mentioned_event_and_broken_archive(self):
        d = diff(events=["OLD_EVENT"])
        d["events"]["OLD_EVENT"]["seen"] = True
        self.assertEqual(ps.judge(ps.analyze({"A/a.lua": 'f:RegisterEvent("OLD_EVENT")'}, d)), ps.RISK)
        src = api.GitHubSource(self.tmp / "cache")
        src._trees["r"] = {f"p{i}.lua": "x" for i in range(api.ARCHIVE_FROM)}
        for content in (b"kaputt", b"\x1f\x8b\x08\x00kaputt"):
            with mock.patch.object(api.wfa_http, "download_file",
                                   lambda url, dest, **_k: Path(dest).write_bytes(content)), \
                    self.assertRaises(api.ApiError):
                src.prefetch("r", list(src._trees["r"]))


class LuaTest(unittest.TestCase):
    def test_repaired_lines_compile_with_lua51(self):
        try:
            import lupa.lua51 as lua
        except ImportError:
            if os.environ.get("WFA_REQUIRE_LUA"):
                raise
            self.skipTest("lupa fehlt")
        load = lua.LuaRuntime().eval("function(s) return loadstring(s) ~= nil end")
        info = {"k": "removed"}
        for line, name, use, entry in (
                ("  Old.Gone(a, b);", "Old.Gone", "call", info), ("OldGlobal()", "OldGlobal", "call", info),
                ('f:RegisterEvent("OLD_EVENT")', "OLD_EVENT", "event", {"k": "event"}),
                ("local x = OldName(1)", "OldName", "call", {"k": "deprecated", "new": "C_X.New", "exact": True})):
            new = fx.fix_line(line, ps.Finding(ps.BROKEN, name, "A/a.lua", 1, use, info=entry))
            self.assertTrue(new and load(new), line)


class SyntaxTest(unittest.TestCase):
    def test_valid_and_broken(self):
        good = ('local a, b = 1, {x = 1, [2] = "y"; 3}\nfunction t.a:b(...) return ... end\n'
                "for i = 1, 3 do end for k in pairs(t) do break end\nwhile not a do end repeat until -a ^ 2 > 1\n"
                'if a then elseif b then else end\nf"x" f{1} (f)() a.b[1]:c().d = "x" .. 2\n')
        self.assertIsNone(fx.syntax_error(good))
        for bad in ("if a then", "a b", "x = ", "f(", "end", "local = 1", "a.b", "if x then OldGlobal( end"):
            self.assertIsNotNone(fx.syntax_error(bad), bad)
        # von Lua 5.1 abgelehnt
        for bad in (";x()", "x();;", "do ; end", "f\n(g)()", "break", "while x do break x() end", "for i do end",
                    "for i = 1 do end", "function a:b.c() end", 'x = "abc', "x = [[abc", "--[[ abc", "x = 3a",
                    "function f() return ... end"):
            self.assertIsNotNone(fx.syntax_error(bad), bad)


class CheckTest(OfflineCase):
    def test_check_and_cli_offline(self):
        addons = make_wow(self.tmp)
        make_addon(addons, "A", files={"A.lua": "C_A.Gone()"})
        mgr = Manager(addons_dir=addons, log=lambda _s: None)
        refs = {"old": "o" * 12, "new": "n" * 12, "old_version": "1.60.1", "new_version": "1.60.2", "upcoming": True}
        src = FakeSource({D + "a.lua": doc("C_A", func("Gone") + func("Stays"))},
                         {D + "a.lua": doc("C_A", func("Stays"))})
        src.refs = {refs["old"]: src.refs["old"], refs["new"]: src.refs["new"]}
        out = []
        real = ps.check
        with mock.patch.object(api, "refs", return_value=refs), \
                mock.patch.object(ps, "check", lambda m: real(m, source=src)):
            self.assertEqual(ps.cli_check(mgr, out.append), 0)
        text = "\n".join(out)
        self.assertIn("1.60.2", text)
        self.assertIn("A/A.lua:1", text)
        self.assertIn("C_A.Gone", text)
        self.assertFalse(Path(addons, "A", "A.lua").read_text() != "C_A.Gone()")


if __name__ == "__main__":
    unittest.main()

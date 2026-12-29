"""Patch-Vorhersage: API-Vergleich, Lua-Analyse, Reparatur. Kleine eigene Beispiele, offline."""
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
        src = FakeSource(old, new)
        d = api.build_diff(src, "old", "new")
        names = d["names"]
        self.assertEqual({n: e["k"] for n, e in names.items()},
                         {"C_A.Gone": "removed", "C_A.Locked": "locked", "C_A.Limited": "restricted",
                          "Helper": "removed", "Both": "removed", "OldFrame": "frame", "GetThing": "vanished"})
        self.assertEqual(names["GetThing"]["new"], "C_B.GetThing")
        self.assertIn("OLD_EVENT", d["events"])
        self.assertIn("Tmpl", d["templates"])
        # steht in einer unveraenderten Datei derselben Bibliothek noch da
        self.assertTrue(api.verify(src, d, "new", {"Both", "Helper"}))
        self.assertNotIn("Both", d["names"])
        self.assertIn("Helper", d["names"])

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
        write(self.dir / "LICENSE", "MIT License\n\nPermission is hereby granted, free of charge, ...")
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

    def test_update_replaces_repair_and_stale_preview_is_refused(self):
        write(self.dir / "LICENSE", "GNU GENERAL PUBLIC LICENSE Version 3")
        fixes = self.plan()
        self.assertTrue(fx.apply(self.mgr, fixes).ok)
        write(self.lua, "-- neue Version\n")
        self.assertEqual(fx.applied(self.mgr), {})
        self.assertFalse(fx.undo(self.mgr, "A").ok)
        self.assertFalse(fx.apply(self.mgr, fixes).ok)
        self.assertEqual(self.lua.read_text(), "-- neue Version\n")


class SyntaxTest(unittest.TestCase):
    def test_valid_and_broken(self):
        good = ('local a, b = 1, {x = 1, [2] = "y"; 3}\nfunction t.a:b(...) return ... end\n'
                "for i = 1, 3 do end for k in pairs(t) do break end\nwhile not a do end repeat until -a ^ 2 > 1\n"
                'if a then elseif b then else end\nf"x" f{1} (f)() a.b[1]:c().d = "x" .. 2\n')
        self.assertIsNone(fx.syntax_error(good))
        for bad in ("if a then", "a b", "x = ", "f(", "end", "local = 1", "a.b", "if x then OldGlobal( end"):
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

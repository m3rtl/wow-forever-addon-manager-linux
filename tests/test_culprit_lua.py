"""Das Addon "Culprit" (addons/!Culprit) gegen eine nachgebildete WoW-API.
Braucht `lupa`; ohne wird uebersprungen. Die Fehlerspuren hier sind erfunden und pruefen nur die Regeln;
sie sagen nichts ueber die Trefferquote an echten Fehlern aus."""
import re
import unittest
from pathlib import Path

from test_companion_lua import HAVE_LUPA, LUA_DIR, ADDON_DIR as COMPANION_DIR, lupa_rt, py

ROOT = Path(__file__).resolve().parent.parent
ADDON_DIR = ROOT / "addons" / "!Culprit"

ADDONS = """mock.addons = {
  { name = "!Culprit", loaded = true, enabled = 2, version = "1.0.0" },
  { name = "Details", title = "Details!", loaded = true, enabled = 2, version = "%s" },
  { name = "ElvUI", loaded = true, enabled = 2, version = "14" },
  { name = "ElvUI_Windtools", loaded = true, enabled = 2, version = "3", deps = { "ElvUI" } },
  { name = "DBM-Core", loaded = true, enabled = 2, version = "11" },
  { name = "WFACompanion", loaded = true, enabled = 2, version = "1.3.1" },
}"""


def stack(*files):
    return "\n".join('[Interface/AddOns/%s]:%d: in function <x>' % (f, i + 1) for i, f in enumerate(files))


class Game:
    def __init__(self, sv="", version="1", pre="", login=True, locale="enUS"):
        self.lua = lupa_rt.LuaRuntime(unpack_returned_tuples=True)
        g = self.lua.globals()
        g.WFA_TEST_DIR = str(LUA_DIR)
        self.mock = self.lua.eval("function(p) return dofile(p) end")(str(LUA_DIR / "wowmock.lua"))
        g.mock = self.mock
        self.run("dofile(WFA_TEST_DIR .. '/culpritmock.lua')")
        self.run(ADDONS % version)
        self.run("mock.locale = '%s'" % locale)
        if sv:
            self.run(sv)
        if pre:
            self.run(pre)
        self.ns = self.mock.loadCulprit(str(ADDON_DIR))
        if login:
            self.run("mock.enter()")

    def run(self, code):
        return self.lua.execute(code)

    def ev(self, expr):
        return self.lua.eval(expr)

    def error(self, message, trace=""):
        self.lua.globals().T_STACK = trace
        self.run("debugstack = function() return T_STACK end")
        self.lua.globals().T_MSG = message
        self.run("mock.raise(T_MSG)")

    def analyze(self, message, trace="", updated="{}"):
        self.lua.globals().T_MSG, self.lua.globals().T_STACK = message, trace
        return py(self.ev("""mock.culprit.Blame.Analyze(T_MSG, T_STACK, { installed = mock.culprit.Index().lower,
            updated = %s, now = time(), depends = mock.culprit.depends })""" % updated))

    def rows(self):
        return py(self.ev("mock.culprit.Report.Rows()")) or []

    def sv(self):
        return self.mock.serialize("CulpritDB", self.ev("CulpritDB"))


def message(path="Details/core/a.lua", text="attempt to index a nil value"):
    return "Interface/AddOns/%s:12: %s" % (path, text)


@unittest.skipUnless(HAVE_LUPA, "lupa fehlt")
class BlameTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.game = Game()

    def check(self, addon, confidence, msg, trace="", **kw):
        r = self.game.analyze(msg, trace, **kw)
        self.assertEqual((r.get("addon"), r["confidence"]), (addon, confidence), r)
        return r

    def test_single_addon_is_certain(self):
        self.check("Details", "certain", message(), stack("Details/core/a.lua"))

    def test_library_is_skipped_for_the_caller(self):
        r = self.check("Details", "likely", message("ElvUI/Libs/AceGUI-3.0/AceGUI-3.0.lua"),
                       stack("ElvUI/Libs/AceGUI-3.0/AceGUI-3.0.lua", "Details/options.lua"))
        self.assertEqual((r["lib"], r["libHost"]), ("AceGUI-3.0", "ElvUI"))

    def test_only_library_names_the_host(self):
        self.check("ElvUI", "likely", message("ElvUI/Libs/LibFoo/LibFoo.lua"), stack("ElvUI/Libs/LibFoo/LibFoo.lua"))

    def test_taint_message(self):
        self.check("Details", "likely",
                   "attempt to compare a secret number value (execution tainted by 'Details')")

    def test_recent_update_beats_position(self):
        trace = stack("ElvUI/core/a.lua", "Details/b.lua")
        self.check("ElvUI", "likely", message("ElvUI/core/a.lua"), trace)
        self.check("Details", "likely", message("ElvUI/core/a.lua"), trace, updated="{ Details = time() - 3600 }")

    def test_wrong_call_into_dependency_blames_the_caller(self):
        self.check("ElvUI_Windtools", "likely", message("ElvUI/core/a.lua", "bad argument #1 to 'x'"),
                   stack("ElvUI/core/a.lua", "ElvUI_Windtools/b.lua"))

    def test_truncated_and_stripped_paths(self):
        self.check("Details", "certain", "...ce/AddOns/Details/core/a.lua:3: boom")
        self.check("Details", "certain", "...Ons/Details/core/a.lua:3: boom")
        self.check("Details", "certain", "...tails/core/a.lua:3: boom")
        self.check("DBM-Core", "certain", "1x DBM-Core/DBM-Core.lua:1: boom")
        self.check("Details", "certain", r"Interface\AddOns\Details\a.lua:3: boom")

    def test_xml_script(self):
        self.check("Details", "certain", '[string "*DetailsFrame:OnClick"]:1: boom')

    def test_blizzard_and_nothing(self):
        self.check(None, "unclear", "boom", stack("Blizzard_UIParent/a.lua"))

    def test_handlers_and_own_files_are_never_blamed(self):
        self.check("Details", "certain", message(),
                   stack("WFACompanion/Errors.lua", "!Culprit/Errors.lua", "Details/core/a.lua"))


@unittest.skipUnless(HAVE_LUPA, "lupa fehlt")
class GameTest(unittest.TestCase):
    def test_chains_previous_handler_once(self):
        g = Game()
        g.error(message(), stack("Details/core/a.lua"))
        g.error(message(), stack("Details/core/a.lua"))
        self.assertEqual(g.ev("mock.handlerSets"), 1)
        self.assertEqual(g.ev("#mock.handlerCalls"), 2)
        self.assertEqual(g.rows()[0]["errors"], 2)

    def test_errors_before_saved_data_are_kept(self):
        g = Game(login=False)
        g.error(message(), stack("Details/core/a.lua"))
        g.run("mock.enter()")
        self.assertEqual(g.rows()[0]["addon"], "Details")

    def test_stays_out_of_the_way_of_buggrabber(self):
        pre = """BugGrabber = { db = { { message = "Interface/AddOns/Details/a.lua:1: x", stack = "", session = 3, counter = 4 },
              { message = "old", stack = "", session = 2, counter = 9 } } }
              function BugGrabber:GetDB() return self.db end"""
        g = Game(pre=pre)
        self.assertEqual(g.ev("mock.handlerSets"), 0)
        self.assertEqual(g.rows()[0]["errors"], 4)
        g.run("BugGrabber.db[1].counter = 6")
        g.mock.advance(11)
        self.assertEqual(g.rows()[0]["errors"], 6)

    def test_works_next_to_the_companion(self):
        g = Game(login=False)
        g.lua.globals().COMPANION = str(COMPANION_DIR)
        g.run("WFACompanionData = nil; mock.loadAddon(COMPANION, { noData = true })")
        g.run("mock.fire('ADDON_LOADED', 'WFACompanion'); mock.enter()")
        g.error(message(), stack("Details/core/a.lua"))
        self.assertEqual(g.ev("#mock.handlerCalls"), 1)
        self.assertEqual(g.rows()[0]["addon"], "Details")
        self.assertEqual(g.ev("#WFACompanionDB.errors"), 1)

    def test_update_between_logins_and_sentence(self):
        first = Game()
        sv = first.sv()
        g = Game(sv=sv + "\nmock.now = mock.now + 86400", version="2")
        for _ in range(40):
            g.error(message(), stack("Details/core/a.lua"))
        row = g.rows()[0]
        self.assertTrue(row["isNew"])
        self.assertEqual(g.ev("mock.culprit.Report.Headline(mock.culprit.Report.Rows()[1])"),
                         "Since the update today, Details! has caused 40 errors.")
        g.mock.advance(5)
        self.assertEqual(g.mock.printedText().count("Since the update"), 1)
        later = Game(sv=g.sv() + "\nmock.now = mock.now + 3 * 86400", version="2")
        self.assertIn("2 days ago", later.ev("mock.culprit.Report.Headline(mock.culprit.Report.Rows()[1])"))

    def test_errors_of_the_old_version_do_not_count_after_update(self):
        first = Game()
        first.error(message(), stack("Details/core/a.lua"))
        g = Game(sv=first.sv(), version="2")
        self.assertEqual(g.rows(), [])

    def test_disable_offers_reload_and_way_back(self):
        g = Game()
        g.error(message(), stack("Details/core/a.lua"))
        g.run("SlashCmdList.CULPRIT('')")
        button = "mock.culprit.UI.rows[1].button"
        self.assertEqual(g.ev(button + ":GetText()"), "Disable")
        g.run(button + ":Click()")
        self.assertEqual(g.ev("mock.addons[2].enabled"), 0)
        self.assertEqual(g.ev("mock.saved"), 1)
        self.assertTrue(g.ev("mock.culprit.UI.window.reload:IsShown()"))
        self.assertEqual(g.ev(button + ":GetText()"), "Enable again")
        g.run("mock.culprit.UI.window.reload:Click()")
        self.assertEqual(g.ev("mock.reloads"), 1)
        g.run(button + ":Click()")
        self.assertEqual(g.ev("mock.addons[2].enabled"), 2)

    def test_nothing_is_switched_in_combat(self):
        g = Game()
        g.error(message(), stack("Details/core/a.lua"))
        g.run("SlashCmdList.CULPRIT(''); mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED')")
        self.assertFalse(g.ev("mock.culprit.UI.rows[1].button._enabled"))
        g.run("mock.culprit.UI.rows[1].button:Click(); SlashCmdList.CULPRIT('disable Details')")
        self.assertEqual(g.ev("mock.addons[2].enabled"), 2)
        self.assertFalse(g.ev("mock.culprit.Reload()"))

    def test_disabled_addon_stays_listed_after_reload(self):
        g = Game()
        g.run("SlashCmdList.CULPRIT('disable details')")
        again = Game(sv=g.sv(), pre="mock.addons[2].enabled = 0")
        again.run("SlashCmdList.CULPRIT('')")
        self.assertEqual(again.ev("mock.culprit.UI.rows[1].button:GetText()"), "Enable again")

    def test_taint_events(self):
        g = Game()
        g.run("mock.fire('ADDON_ACTION_FORBIDDEN', 'DBM-Core', 'CastSpellByName()')")
        row = g.rows()[0]
        self.assertEqual((row["addon"], row["confidence"]), ("DBM-Core", "likely"))

    def test_stutter_only_counts_increases(self):
        g = Game(pre="mock.cpu = { Details = { [8] = 7 } }")
        g.mock.advance(30)
        self.assertEqual(g.rows(), [])
        g.run("mock.cpu.Details[8] = 13")
        g.mock.advance(10)
        row = g.rows()[0]
        self.assertEqual((row["addon"], row["hitches"], row["confidence"]), ("Details", 6, "certain"))

    def test_without_profiler(self):
        g = Game(pre="C_AddOnProfiler = nil")
        g.mock.advance(30)
        g.run("SlashCmdList.CULPRIT('')")
        self.assertIn("cannot be measured", g.ev("mock.culprit.UI.window.note:GetText()"))

    def test_error_storm_stays_bounded(self):
        g = Game()
        for i in range(300):
            g.error(message(text="x %d" % i), stack("Details/core/a.lua"))
        self.assertLessEqual(g.ev("#CulpritDB.errors"), 150)


@unittest.skipUnless(HAVE_LUPA, "lupa fehlt")
class LocaleTest(unittest.TestCase):
    LOCALES = ["enUS", "deDE", "frFR", "esES", "esMX", "ptBR", "ruRU", "itIT", "koKR", "zhCN", "zhTW"]

    def test_every_language_is_complete_with_same_placeholders(self):
        g = Game()
        tables = py(g.ev("mock.culprit.locales"))
        self.assertEqual(sorted(tables), sorted(self.LOCALES))
        for locale, table in tables.items():
            self.assertEqual(sorted(table), sorted(tables["enUS"]), locale)
            for key, value in table.items():
                self.assertEqual(re.findall(r"%[sd]", value), re.findall(r"%[sd]", tables["enUS"][key]),
                                 (locale, key))

    def test_window_in_every_language(self):
        for locale in self.LOCALES:
            g = Game(locale=locale)
            g.error(message(), stack("Details/core/a.lua"))
            g.run("SlashCmdList.CULPRIT('')")
            self.assertIn("Details!", g.ev("mock.culprit.UI.rows[1].head:GetText()"), locale)


if __name__ == "__main__":
    unittest.main()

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
              function BugGrabber:GetDB() return self.db end
              function BugGrabber:GetSessionId() return 3 end"""
        g = Game(pre=pre)
        self.assertEqual(g.ev("mock.handlerSets"), 0)
        # Der Zaehler 4 kann aus frueheren Sitzungen stammen: belegt ist nur ein Auftreten.
        self.assertEqual(g.rows()[0]["errors"], 1)
        g.run("BugGrabber.db[1].counter = 6")
        g.mock.advance(11)
        self.assertEqual(g.rows()[0]["errors"], 3)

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


HEADLINE = "mock.culprit.Report.Headline(mock.culprit.Report.Rows()[1])"
DETAILS = "mock.culprit.Report.Details(mock.culprit.Report.Rows()[1])"
OLD = ('CulpritDB={format=1,scanned=1,versions={Details={v="1",ran=1},ElvUI={v="14"}},errors={},hitches={},disabled={},'
       'settings={}}')


def updated_game(before=None):
    """Sitzung mit Version 1, danach eine mit Version 2 am Folgetag."""
    first = Game()
    if before:
        before(first)
    return Game(sv=first.sv() + "\nmock.now = mock.now + 86400", version="2")


@unittest.skipUnless(HAVE_LUPA, "lupa fehlt")
class FindingsTest(unittest.TestCase):
    def test_load_errors_right_after_an_update_are_reported(self):
        g = Game(sv=OLD, version="2", login=False)
        g.run("mock.fire('ADDON_LOADED', '!Culprit')")
        g.error(message(), stack("Details/core/a.lua"))
        g.run("mock.now = mock.now + 5; mock.fire('PLAYER_LOGIN')")
        self.assertEqual([r["errors"] for r in g.rows()], [1])
        self.assertTrue(g.ev(HEADLINE).startswith("Since the update today"))

    def test_update_rule_already_applies_while_loading(self):
        g = Game(sv=OLD, version="2", login=False)
        g.run("mock.fire('ADDON_LOADED', '!Culprit')")
        g.error(message("ElvUI/core/a.lua"), stack("ElvUI/core/a.lua", "Details/b.lua"))
        self.assertEqual(g.ev("CulpritDB.errors[1].addon"), "Details")

    def test_buggrabber_counter_of_earlier_sessions_is_not_counted(self):
        pre = """BugGrabber = { db = { { message = "Interface/AddOns/Details/a.lua:1: x", session = 6, counter = 500 } } }
            function BugGrabber:GetDB() return self.db end
            function BugGrabber:GetSessionId() return 7 end"""
        g = Game(pre=pre)
        self.assertEqual(g.rows(), [])
        g.run("BugGrabber.db[1].session, BugGrabber.db[1].counter = 7, 501")
        g.mock.advance(11)
        self.assertEqual([r["errors"] for r in g.rows()], [1])

    def test_buggrabber_entries_rebuilt_on_every_call(self):
        pre = """BugGrabber = { GetSessionId = function() return 7 end, GetDB = function()
            return { { message = "Interface/AddOns/Details/a.lua:1: x", session = 7, counter = 501 } } end }"""
        g = Game(pre=pre)
        g.mock.advance(30)
        self.assertEqual([r["errors"] for r in g.rows()], [1])

    def test_secret_buggrabber_entry_is_skipped_alone(self):
        pre = """SECRET = "Interface/AddOns/ElvUI/a.lua:1: s"
            issecretvalue = function(v) return v == SECRET end
            BugGrabber = { db = { { message = SECRET, session = 1, counter = 1 },
              { message = "Interface/AddOns/Details/a.lua:1: x", session = 1, counter = 1 } } }
            function BugGrabber:GetDB() return self.db end
            function BugGrabber:GetSessionId() return 1 end"""
        g = Game(pre=pre, login=False)
        g.run("mock.fire('ADDON_LOADED', '!Culprit')")
        g.run("BugGrabber.db[1].counter, BugGrabber.db[2].counter = 3, 3; mock.fire('PLAYER_LOGIN')")
        self.assertEqual([(r["addon"], r["errors"]) for r in g.rows()], [("Details", 3)])

    def test_switched_off_is_remembered_per_character(self):
        g = Game()
        g.run("""local st = {}
            C_AddOns.DisableAddOn = function(n, c) st[n .. c] = 0 end
            C_AddOns.GetAddOnEnableState = function(n, c) return st[n .. c] or 2 end""")
        g.run("mock.player.guid = 'A'; mock.culprit.Switch('Details', false)")
        g.run("mock.player.guid = 'B'; mock.fire('PLAYER_LOGIN')")
        self.assertIsNone(g.ev("mock.culprit.disabled().Details"))
        g.run("mock.player.guid = 'A'; mock.fire('PLAYER_LOGIN')")
        self.assertIsNotNone(g.ev("mock.culprit.disabled().Details"))

    def test_account_wide_list_is_taken_over(self):
        sv = 'CulpritDB={format=1,disabled={Details=5, ElvUI=6, Gone=7}}'
        g = Game(sv=sv, pre="mock.addons[2].enabled = 0")
        self.assertEqual(g.ev("mock.culprit.disabled().Details"), 5)
        self.assertIsNone(g.ev("CulpritDB.disabled.Details"))
        # ElvUI ist hier an: der Eintrag kann einem anderen Charakter gehoeren.
        self.assertEqual(g.ev("CulpritDB.disabled.ElvUI"), 6)
        self.assertIsNone(g.ev("CulpritDB.disabled.Gone"))

    def test_every_language_says_for_this_character_only(self):
        words = {"enUS": "this character", "deDE": "diesen Charakter", "frFR": "ce personnage",
                 "esES": "este personaje", "esMX": "este personaje", "ptBR": "este personagem",
                 "ruRU": "этого персонажа", "itIT": "questo personaggio", "koKR": "캐릭터", "zhCN": "此角色",
                 "zhTW": "此角色"}
        tables = py(Game().ev("mock.culprit.locales"))
        for locale, word in words.items():
            for key in ("DISABLED", "OFF_AFTER_RELOAD", "ONLY_THIS_CHAR"):
                self.assertIn(word, tables[locale][key], (locale, key))

    def test_new_since_update_needs_a_complete_record(self):
        def claim(g):
            g.error(message(), stack("Details/core/a.lua"))
            return "did not happen before" in g.ev(DETAILS)

        self.assertTrue(claim(updated_game()))
        self.assertFalse(claim(updated_game(lambda g: g.run("SlashCmdList.CULPRIT('clear')"))))
        g = updated_game()
        g.run("SlashCmdList.CULPRIT('clear')")
        self.assertFalse(claim(g))
        g = updated_game()
        g.run("""for i = 1, 151 do CulpritDB.errors[i] = { key = i, message = 'y', addon = 'ElvUI', kind = 'error',
            count = 1, first = 1, last = 1, version = '14' } end""")
        self.assertFalse(claim(g))  # die alte Liste wird gerade verdraengt
        # Ohne Aufzeichnung der alten Version (nie geladen) gibt es keine Behauptung.
        first = Game(pre="mock.addons[2].loaded = false")
        self.assertFalse(claim(Game(sv=first.sv(), version="2")))
        self.assertFalse(claim(Game(sv=OLD.replace(",ran=1", ""), version="2")))

    def test_flood_is_braked(self):
        g = Game(pre='for i = 1, 200 do mock.addons[#mock.addons + 1] = { name = "Addon" .. i, loaded = true, '
                     'enabled = 2, version = "1" } end')
        g.run("""STACKS, WALL = 0, 0
            debugstack = function() STACKS = STACKS + 1; return '' end
            local h = geterrorhandler()
            function FLOOD()
                local t = os.clock()
                for i = 1, 1000 do
                    local word = string.char(97 + i % 26, 97 + math.floor(i / 26) % 26, 97 + math.floor(i / 676))
                    h('boom ' .. word)
                end
                WALL = os.clock() - t
            end""")
        g.run("FLOOD()")
        self.assertLessEqual(g.ev("STACKS"), 20)
        self.assertEqual(g.ev("mock.culprit.Errors.skipped"), 980)
        self.assertLess(g.ev("WALL"), 0.2)  # Ziel 30 ms; Spielraum fuer langsame Testrechner
        g.run("SlashCmdList.CULPRIT('')")
        self.assertIn("980 more errors", g.ev("mock.culprit.UI.window.note:GetText()"))

    def test_one_noisy_addon_does_not_swallow_the_others(self):
        g = Game()
        record = "mock.culprit.Errors.Record('error', 'Interface/AddOns/%s/a.lua:%d: x', '')"
        for i in range(60):
            g.run(record % ("Details", i))
        g.run(record % ("ElvUI", 1))
        self.assertIn("ElvUI", [r["addon"] for r in g.rows()])
        for i in range(2, 30):
            g.run(record % ("ElvUI", i))
        g.run(record % ("DBM-Core", 1))  # Gesamtdeckel erreicht: der erste Fehler kommt trotzdem durch
        self.assertIn("DBM-Core", [r["addon"] for r in g.rows()])
        self.assertLessEqual(g.ev("#CulpritDB.errors"), 42)

    def test_argument_number_stays_part_of_the_message(self):
        g = Game()
        for n in (1, 2):
            g.error(message(text="bad argument #%d to 'x'" % n), stack("Details/core/a.lua"))
        self.assertEqual(g.ev("#CulpritDB.errors"), 2)

    def test_blocked_action_counts_once_next_to_buggrabber(self):
        pre = """BugGrabber = { db = {}, GetSessionId = function() return 1 end }
            function BugGrabber:GetDB() return self.db end"""
        g = Game(pre=pre)
        g.run("""mock.fire('ADDON_ACTION_FORBIDDEN', 'DBM-Core', 'CastSpellByName()')
            BugGrabber.db[1] = { session = 1, counter = 1, stack = '', message =
              "[ADDON_ACTION_FORBIDDEN] AddOn 'DBM-Core' tried to call the protected function 'CastSpellByName()'." }""")
        g.mock.advance(11)
        self.assertEqual([r["errors"] for r in g.rows()], [1])

    def test_footer_cannot_grow_into_the_last_row(self):
        g = Game()
        g.run("SlashCmdList.CULPRIT('')")
        self.assertEqual(g.ev("mock.culprit.UI.window.note:GetHeight()"), 40)

    def test_numbers_and_addresses_do_not_make_a_message_new(self):
        g = Game()
        for i in range(50):
            g.error(message(text="bad value %d in table: 0x%08x" % (i, i)), stack("Details/core/a.lua"))
        self.assertEqual((g.ev("#CulpritDB.errors"), g.ev("CulpritDB.errors[1].count")), (1, 50))
        g.error(message().replace(":12:", ":13:"), stack("Details/core/a.lua"))
        g.error(message(), stack("Details/core/a.lua"))
        self.assertEqual(g.ev("#CulpritDB.errors"), 3)

    def test_date_phrases_are_grammatical(self):
        first = Game(locale="deDE")
        for days, when in ((0, "heute"), (1, "gestern"), (3, "vor 3 Tagen")):
            g = Game(sv=first.sv(), version="2", locale="deDE")
            g.error(message(), stack("Details/core/a.lua"))
            g.run("mock.now = mock.now + %d * 86400" % days)
            self.assertEqual(g.ev(HEADLINE), "Seit dem Update %s macht Details! 1 Fehler." % when)
        sv = 'CulpritDB={format=1,scanned=1,versions={},errors={},hitches={},disabled={},settings={}}'
        for days, when in ((0, "Heute"), (1, "Gestern"), (3, "Vor 3 Tagen")):
            g = Game(sv=sv, locale="deDE")
            g.error(message(), stack("Details/core/a.lua"))
            g.run("mock.now = mock.now + %d * 86400" % days)
            self.assertEqual(g.ev(HEADLINE), "%s neu installiert: Details! macht 1 Fehler." % when)

    def test_level_belongs_to_the_named_error(self):
        g = Game()
        for _ in range(3):
            g.error("boom Details", "")
        g.run("mock.culprit.Errors.Record('error', 'Interface/AddOns/Details/a.lua:1: y', '')")
        row = g.rows()[0]
        self.assertEqual((row["sample"]["message"], row["confidence"]), ("boom Details", "unclear"))

    def test_nothing_claims_certainty(self):
        tables = py(Game().ev("mock.culprit.locales"))
        banned = ("certain", "sicher", "sûr", "seguro", "certo", "sicuro", "точно", "確定", "确定", "확실")
        for locale, table in tables.items():
            for key in ("CONF_CERTAIN", "CONF_LIKELY", "CONF_UNCLEAR"):
                text = table[key].lower().replace("不确定", "").replace("不確定", "")
                for word in banned:
                    self.assertNotIn(word, text, (locale, key))

    def test_slash_disable_warns_about_dependents(self):
        g = Game()
        g.run("SlashCmdList.CULPRIT('disable ElvUI')")
        printed = g.mock.printedText()
        self.assertIn("stop working too: ElvUI_Windtools", printed)
        self.assertLess(printed.index("stop working too"), printed.index("is switched off"))


if __name__ == "__main__":
    unittest.main()

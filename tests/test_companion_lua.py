"""Das Lua-Begleitaddon gegen eine nachgebildete WoW-API laufen lassen (tests/lua/wowmock.lua).
Braucht das Paket `lupa`; ohne wird uebersprungen (keine Projekt-Abhaengigkeit).
Beispieldatei erzeugen: python3 tests/test_companion_lua.py --sample PFAD"""
import os
import sys
import unittest
from pathlib import Path

try:
    try:
        from lupa import lua51 as lupa_rt
    except ImportError:
        import lupa as lupa_rt
    HAVE_LUPA = True
except ImportError:  # ohne lupa nicht pruefbar
    if os.environ.get("WFA_REQUIRE_LUA"):   # CI: fehlende Laufzeit ist ein Fehler, kein stilles Ueberspringen
        raise
    lupa_rt = None
    HAVE_LUPA = False

ROOT = Path(__file__).resolve().parent.parent
ADDON_DIR = ROOT / "assets" / "companion" / "WFACompanion"
LUA_DIR = Path(__file__).resolve().parent / "lua"
FILES = ["Locale.lua", "Data.lua", "Core.lua", "Errors.lua", "Perf.lua", "Arsenal.lua", "Inventory.lua", "Stats.lua", "UI.lua"]

DATA = """WFACompanionData = {
  format = 1, generated = %(gen)d, manager = "1.0.0", lang = "de",
  updates = { { name = "Details!", folder = "Details", installed = "v1", available = "v2" },
              { name = "DBM", folder = "DBM-Core", installed = "1", available = "2" },
              { name = "Plater", folder = "Plater", installed = "3", available = "4" } },
  held = { { name = "Bartender", version = "9" } },
  suspects = { { key = "cf-61284", name = "Details!", folder = "Details", count = 47, old = "v1", new = "v2" } },
  hints = {},
  handled = %(handled)s,
  defaults = { loginHint = true, recordErrors = true, recordPerf = true, memoryMinutes = 15 },
}
"""
START = 1797000000
# Ein Stueck Spielverlauf fuer die Beispieldatei: Stufe, Quests, Tod, Erfolg, Geld, Zone, Beute.
PLAY = """mock.player.level = %(lv)d + 1; mock.fire('PLAYER_LEVEL_UP', %(lv)d + 1)
mock.fire('QUEST_TURNED_IN', 1, 10, 5); mock.fire('QUEST_TURNED_IN', 2, 10, 5); mock.fire('QUEST_TURNED_IN', 3, 10, 5)
mock.fire('PLAYER_DEAD')
mock.achievements[%(id)d] = 'Erfolg Nr. %(n)d'; mock.fire('ACHIEVEMENT_EARNED', %(id)d)
mock.char.money = mock.char.money + 45000; mock.fire('PLAYER_MONEY')
mock.char.money = mock.char.money - 12000; mock.fire('PLAYER_MONEY')
mock.char.zone = 'Zone %(n)d'; mock.fire('ZONE_CHANGED_NEW_AREA')
mock.itemQuality[%(id)d + 1] = 3; mock.itemQuality[%(id)d + 2] = 4
mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(%(id)d + 1, 'Blaue Beute %(n)d', '0070dd')), 'x', '', '', 'x', '', 0, 0, '', 0, 1, mock.player.guid)
mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(%(id)d + 2, 'Klinge der Probe %(n)d')), 'x', '', '', 'x', '', 0, 0, '', 0, 2, mock.player.guid)
"""


def data_text(gen=START, handled="{}"):
    return DATA % {"gen": gen, "handled": handled}


def py(v):
    """Lua-Tabelle rekursiv in dict/list wandeln."""
    if hasattr(v, "keys") and hasattr(v, "values"):
        keys = list(v.keys())
        if keys and all(isinstance(k, int) for k in keys) and sorted(keys) == list(range(1, len(keys) + 1)):
            return [py(v[k]) for k in sorted(keys)]
        return {k: py(v[k]) for k in keys}
    return v


class Game:
    """Eine Spielsitzung: frische Lua-Laufzeit mit Mock, optional SavedVariables aus einem frueheren Lauf."""

    def __init__(self, sv="", charsv="", data=None, no_data=False, pre="", login=True, login_opts=""):
        self.lua = lupa_rt.LuaRuntime(unpack_returned_tuples=True)
        g = self.lua.globals()
        g.WFA_TEST_DIR = str(LUA_DIR)
        self.mock = self.lua.eval("function(p) return dofile(p) end")(str(LUA_DIR / "wowmock.lua"))
        g.mock = self.mock
        if sv:
            self.lua.execute(sv)
        if charsv:
            self.lua.execute(charsv)
        if pre:
            self.lua.execute(pre)
        opts = self.lua.table()
        if data is not None:
            opts.data = data
        if no_data:
            opts.noData = True
        self.ns = self.mock.loadAddon(str(ADDON_DIR), opts)
        if login:
            self.lua.execute("mock.login(%s)" % (login_opts or ""))

    def run(self, code):
        return self.lua.execute(code)

    def ev(self, expr):
        return self.lua.eval(expr)

    @property
    def db(self):
        return py(self.ev("WFACompanionDB"))

    @property
    def session(self):
        return py(self.ev("WFACompanionDB.sessions[#WFACompanionDB.sessions]"))

    def advance(self, sec):
        self.mock.advance(sec)

    def logout(self, reload=False):
        self.lua.execute("mock.logout(%s)" % ("true" if reload else "false"))

    def sv(self):
        return self.mock.persist()

    def charsv(self):
        return self.mock.persistChar()

    def printed(self):
        return self.mock.printedText()


class LuaTestCase(unittest.TestCase):
    def setUp(self):
        if not HAVE_LUPA:
            self.skipTest("lupa nicht installiert")
        self.games = []

    def game(self, **kw):
        g = Game(**kw)
        self.games.append(g)
        return g

    def tearDown(self):
        for g in getattr(self, "games", []):
            # Eigene Fehler im Addon werden verschluckt, muessen aber gezaehlt bleiben: keiner erwartet.
            self.assertEqual(g.ev("mock.ns.internalFailures"), 0)


class TestLoading(LuaTestCase):
    def test_all_files_compile_under_lua51(self):
        lua = lupa_rt.LuaRuntime()
        self.assertEqual(lua.eval("_VERSION"), "Lua 5.1")
        load = lua.eval("loadstring")
        paths = [ADDON_DIR / n for n in FILES] + [LUA_DIR / "wowmock.lua", LUA_DIR / "serialize.lua"]
        for path in paths:
            name = path.name
            text = path.read_text(encoding="utf-8")
            res = load(text, "=" + name)
            self.assertFalse(isinstance(res, tuple), f"{name}: {res}")

    def test_toc_order_and_fields(self):
        toc = (ADDON_DIR / "WFACompanion.toc").read_text(encoding="utf-8")
        files = [ln.strip() for ln in toc.splitlines() if ln.strip().endswith(".lua")]
        self.assertEqual(files, FILES)
        for field in ("## Interface: 16001", "## Version: 1.4.1", "## SavedVariables: WFACompanionDB",
                      "## SavedVariablesPerCharacter: WFACompanionCharDB", "## X-WFA-Companion: 1",
                      "## AddonCompartmentFunc: WFACompanion_OnCompartmentClick"):
            self.assertIn(field, toc)
        self.assertNotIn("WoW", [ln for ln in toc.splitlines() if ln.startswith("## Title:")][0])

    def test_only_allowed_globals(self):
        g = self.game()
        g.run("""mock.found = {}
                 for k in pairs(_G) do
                     if k:find('^WFACompanion') or k:find('^SLASH_') then mock.found[#mock.found + 1] = k end
                 end""")
        found = set(py(g.ev("mock.found")))
        self.assertEqual(found, {"WFACompanionDB", "WFACompanionCharDB", "WFACompanion_OnCompartmentClick",
                                 "WFACompanion_OnCompartmentEnter", "WFACompanion_OnCompartmentLeave",
                                 "SLASH_WFACOMPANION1"})


class TestSession(LuaTestCase):
    def test_login_creates_session_with_character(self):
        g = self.game()
        s = g.session
        self.assertEqual((s["char"], s["realm"], s["class"], s["level"]), ("Testa", "Testrealm", "MAGE", 60))
        self.assertEqual((s["spec"], s["role"]), ("Frost", "DAMAGER"))
        self.assertEqual(s["start"], START)
        self.assertNotIn("stop", s)
        self.assertIs(s["reload"], False)
        self.assertEqual(s["loginMs"], 1000)  # 2 x 100 ms Addons + 800 ms Ladebildschirm
        db = g.db
        self.assertEqual(db["schema"], 1)
        self.assertEqual(db["build"], "1.60.1.71542")
        self.assertIn("Testrealm-Testa", db["characters"])
        self.assertEqual(db["characters"]["Testrealm-Testa"]["enabled"], 4)  # nur Nicht-Blizzard

    def test_zone_change_does_not_start_session(self):
        g = self.game()
        g.run("mock.fire('PLAYER_ENTERING_WORLD', false, false)")
        self.assertEqual(len(g.db["sessions"]), 1)

    def test_canary_rises_across_restarts(self):
        g1 = self.game()
        self.assertEqual(g1.db["canary"], 1)
        g1.logout()
        g2 = self.game(sv=g1.sv(), charsv=g1.charsv())
        self.assertEqual(g2.db["canary"], 2)
        self.assertEqual(g2.db["lostSV"], 0)
        self.assertEqual(len(g2.db["sessions"]), 2)

    def test_empty_return_counts_as_lost(self):
        g1 = self.game()
        g1.logout()
        # Forever-Fehler: Konto-Variablen kommen leer zurueck, die Charakter-Variablen nicht.
        g2 = self.game(charsv=g1.charsv())
        self.assertEqual(g2.db["lostSV"], 1)
        self.assertEqual(g2.db["canary"], 1)
        g2.logout()
        g3 = self.game(charsv=g2.charsv())
        self.assertEqual(g3.db["lostSV"], 1)

    def test_first_run_is_not_lost(self):
        self.assertEqual(self.game().db["lostSV"], 0)

    def test_manager_seen_marker_detects_loss(self):
        g = self.game(data="WFACompanionData = { format = 1, seen = 7 }")
        self.assertEqual(g.db["lostSV"], 1)

    def test_logout_sets_stop_and_rounds(self):
        g = self.game()
        g.run("mock.cpu.Details = {[0]=0.41234, [4]=12.3456, [2]=0.9, [9]=1, [10]=0}")
        g.advance(100)
        g.run("mock.fps = 73.456789")
        g.advance(100)
        g.logout()
        s = g.session
        self.assertEqual(s["stop"], START + 200)
        self.assertEqual(s["addons"]["Details"]["cpuAvg"], 0.41)
        self.assertEqual(s["addons"]["Details"]["cpuPeak"], 12.35)
        self.assertEqual(s["addons"]["Details"]["over100"], 1)
        self.assertNotIn("Blizzard_Foo", s["addons"])
        self.assertNotIn("Idle", s["addons"])
        self.assertIs(s["reload"], False)

    def test_reload_flagged_at_unloading_and_next_start(self):
        g = self.game()
        g.logout(reload=True)
        self.assertIs(g.session["reload"], True)
        g2 = self.game(sv=g.sv(), charsv=g.charsv(), login_opts="{reload=true}")
        sessions = g2.db["sessions"]
        self.assertIs(sessions[0]["reload"], True)
        self.assertIs(sessions[1]["reload"], False)

    def test_logout_to_menu_is_not_reload_when_next_start_is_fresh(self):
        g = self.game()
        g.logout(reload=True)  # ADDONS_UNLOADING(false) gilt auch fuers Abmelden
        g2 = self.game(sv=g.sv(), charsv=g.charsv())
        self.assertIs(g2.db["sessions"][0]["reload"], False)

    def test_session_without_stop_keeps_last_state(self):
        g = self.game()
        g.run("mock.cpu.Details = {[0]=0.5, [4]=9}")
        g.advance(310)
        # Ohne PLAYER_LOGOUT: nur der Zwischenstand steht in der Sitzung (ohne sauberes Ende).
        g2 = self.game(sv=g.sv(), charsv=g.charsv())
        first = g2.db["sessions"][0]
        self.assertNotIn("stop", first)
        self.assertEqual(first["addons"]["Details"]["cpuAvg"], 0.5)
        self.assertGreater(first["fps"]["samples"], 50)

    def test_session_cap_30(self):
        lines = ["WFACompanionDB = { canary = 5, sessions = {"]
        for i in range(30):
            lines.append('{ id = "%d-%d", start = %d, stop = %d, addons = {} },' % (i, i, i, i + 1))
        lines.append("}, }")
        g = self.game(sv="\n".join(lines))
        sessions = g.db["sessions"]
        self.assertEqual(len(sessions), 30)
        self.assertEqual(sessions[0]["start"], 1)   # die aelteste ist herausgefallen
        self.assertEqual(sessions[-1]["start"], START)

    def test_usage_and_loadms(self):
        g = self.game(login_opts="{loadMs={Details=250}}")
        db = g.db
        self.assertEqual(db["usage"]["Details"]["sessions"], 1)
        self.assertEqual(db["usage"]["Details"]["last"], START)
        self.assertEqual(g.session["addons"]["Details"]["loadMs"], 250)
        self.assertNotIn("Blizzard_Foo", db["usage"])


class TestPerf(LuaTestCase):
    def test_ticker_fills_values(self):
        g = self.game()
        g.run("mock.cpu.Details = {[0]=0.4,[4]=12,[2]=0.9}; mock.mem.Details = 12034.7; mock.mem['DBM-Core'] = 5000")
        g.run("mock.fps = 80; mock.home = 30; mock.world = 50")
        g.advance(600)
        g.run("mock.fps = 40")
        g.advance(310)
        s = g.session
        self.assertEqual(s["fps"]["min"], 40)
        self.assertGreater(s["fps"]["avg"], 60)
        self.assertLess(s["fps"]["avg"], 80)
        self.assertEqual(s["latency"], {"home": 30, "world": 50})
        self.assertEqual(g.ev("mock.memUpdates"), 0)       # haelt das Spiel an: nie waehrend des Spielens
        g.advance(3600)
        self.assertEqual(g.ev("mock.memUpdates"), 0)
        g.logout()
        s = g.db["sessions"][0]
        a = s["addons"]["Details"]
        self.assertEqual((a["cpuAvg"], a["cpuPeak"], a["cpuEnc"]), (0.4, 12, 0.9))
        self.assertEqual(a["memKB"], 12035)
        self.assertEqual(a["memPeakKB"], 12035)
        self.assertEqual(s["addons"]["DBM-Core"]["memKB"], 5000)
        self.assertEqual(g.ev("mock.memUpdates"), 1)

    def test_no_memory_scan_in_combat(self):
        g = self.game()
        g.run("mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED')")
        g.advance(1800)
        g.logout()
        self.assertEqual(g.ev("mock.memUpdates"), 0)
        self.assertNotIn("memKB", g.db["sessions"][0]["addons"].get("Details", {}))

    def test_cpu_deferred_out_of_combat(self):
        g = self.game()
        g.run("mock.cpu.Details = {[0]=0.7}; mock.combat = true")
        g.advance(310)
        self.assertNotIn("cpuAvg", g.session["addons"].get("Details", {}))
        g.run("mock.combat = false")
        g.advance(5)
        self.assertEqual(g.session["addons"]["Details"]["cpuAvg"], 0.7)

    def test_memory_interval_zero_means_never(self):
        g = self.game(data="WFACompanionData = { format = 1, defaults = { memoryMinutes = 0 } }")
        g.advance(3600)
        g.logout()
        self.assertEqual(g.ev("mock.memUpdates"), 0)

    def test_combat_encounters_loading(self):
        g = self.game()
        g.run("mock.fire('PLAYER_REGEN_DISABLED')")
        g.advance(120)
        g.run("mock.fire('ENCOUNTER_START', 1, 'Boss'); mock.fire('PLAYER_REGEN_ENABLED')")
        g.run("mock.fire('LOADING_SCREEN_ENABLED'); mock.elapse(3000); mock.fire('LOADING_SCREEN_DISABLED')")
        g.advance(10)
        s = g.session
        self.assertEqual(s["combatSec"], 120)
        self.assertEqual(s["encounters"], 1)
        self.assertEqual(s["loading"]["count"], 2)       # Anmeldung + dieser
        self.assertGreaterEqual(s["loading"]["maxMs"], 3000)

    def test_record_perf_off_keeps_session_but_no_measure(self):
        g = self.game(data="WFACompanionData = { format = 1, defaults = { recordPerf = false } }")
        g.advance(400)
        s = g.session
        self.assertNotIn("fps", s)
        self.assertEqual(g.ev("mock.memUpdates"), 0)

    def test_spec_retried_when_late(self):
        g = self.game(pre="mock.spec = nil")
        self.assertEqual(g.session["spec"], "")
        g.run("mock.spec = {index=1, name='Arcane', role='DAMAGER'}")
        g.advance(30)
        self.assertEqual(g.session["spec"], "Arcane")

    def test_missing_apis_do_not_fail(self):
        g = self.game(pre="C_AddOnProfiler = nil; C_SpecializationInfo = nil; GetNetStats = nil; Enum.AddOnProfilerMetric = nil")
        g.advance(1000)
        g.logout()
        s = g.session
        self.assertEqual(s["spec"], "")
        self.assertNotIn("cpuAvg", s["addons"].get("Details", {}))
        g.run("mock.slash('perf'); mock.slash('mem')")
        self.assertIn("not available", g.printed())


class TestErrors(LuaTestCase):
    def test_chain_without_bugGrabber(self):
        g = self.game()
        self.assertTrue(g.ev("mock.ns.Errors.IsInstalled()"))
        g.run("mock.raise('boom 1')")
        self.assertEqual(py(g.ev("mock.handlerCalls")), ["boom 1"])      # Vorgaenger wurde gerufen
        e = g.db["errors"][0]
        self.assertEqual((e["message"], e["kind"], e["counter"], e["locals"]), ("boom 1", "error", 1, ""))
        self.assertEqual(e["session"], 1)
        self.assertRegex(e["time"], r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d$")

    def test_recording_failure_never_throws(self):
        g = self.game()
        g.run("mock.ns.db.errors = nil")                  # Aufzeichnen scheitert
        g.run("mock.raise('still chained')")
        self.assertEqual(py(g.ev("mock.handlerCalls")), ["still chained"])

    def test_no_handler_with_bugGrabber(self):
        pre = "table.insert(mock.addons, 1, {name='!BugGrabber', title='BugGrabber', loaded=true, enabled=2})"
        g = self.game(pre=pre)
        self.assertEqual(g.ev("mock.handlerSets"), 0)
        self.assertFalse(g.ev("mock.ns.Errors.IsInstalled()"))
        # Ereignisse werden trotzdem gezaehlt
        g.run("mock.fire('ADDON_ACTION_BLOCKED', 'Details', 'Foo()')")
        self.assertEqual(g.db["errors"][0]["kind"], "blocked")

    def test_no_handler_with_bugGrabber_enabled_but_not_loaded_yet(self):
        pre = "table.insert(mock.addons, 1, {name='!BugGrabber', title='BugGrabber', loaded=false, enabled=2})"
        g = self.game(pre=pre)
        self.assertEqual(g.ev("mock.handlerSets"), 0)

    def test_duplicates_count_up(self):
        g = self.game()
        g.run("for i = 1, 3 do mock.raise('same') end mock.raise('other')")
        errs = g.db["errors"]
        self.assertEqual(len(errs), 2)
        self.assertEqual([e["counter"] for e in errs], [3, 1])

    def test_cap_200(self):
        lines = ["WFACompanionDB = { canary = 5, errors = {"]
        for i in range(200):
            lines.append('{ message = "old %d", stack = "", locals = "", time = "t", counter = 1, session = 1, kind = "error" },' % i)
        lines.append("}, }")
        g = self.game(sv="\n".join(lines))
        g.run("for i = 1, 5 do mock.raise('new ' .. i) end")
        errs = g.db["errors"]
        self.assertEqual(len(errs), 200)
        self.assertEqual(errs[0]["message"], "old 5")
        self.assertEqual(errs[-1]["message"], "new 5")

    def test_storm_limited_to_100_new_per_session(self):
        g = self.game()
        g.run("for i = 1, 300 do mock.raise('storm ' .. i) end for i = 1, 50 do mock.raise('storm 1') end")
        errs = g.db["errors"]
        self.assertEqual(len(errs), 100)
        self.assertEqual(errs[0]["counter"], 51)            # Duplikate zaehlen weiter
        self.assertEqual(g.session["dropped"], 200)
        self.assertEqual(py(g.ev("#mock.handlerCalls")), 350)  # Vorgaenger wird immer gerufen

    def test_bugGrabber_checked_at_login_with_guid(self):
        pre = "table.insert(mock.addons, 1, {name='!BugGrabber', title='BG', loaded=false, enabled=2}); mock.player.guid = nil"
        g = self.game(pre=pre, login=False)
        g.run("mock.fire('ADDON_LOADED', 'WFACompanion')")
        self.assertEqual(g.ev("mock.handlerSets"), 0)
        self.assertFalse(g.ev("mock.ns.Errors.IsInstalled()"))   # noch keine Entscheidung
        g.run("mock.player.guid = 'Player-1-0001'; mock.fire('PLAYER_LOGIN')")
        self.assertEqual(g.ev("mock.handlerSets"), 0)            # BugGrabber ist aktiv: kein Handler

    def test_taint_events(self):
        g = self.game()
        g.run("""mock.fire('ADDON_ACTION_BLOCKED', 'Details', 'ClearTarget()')
                 mock.fire('ADDON_ACTION_FORBIDDEN', true, 'UNKNOWN()')
                 mock.fire('MACRO_ACTION_BLOCKED', 'JumpOrAscendStart()')
                 mock.fire('LUA_WARNING', 'fiktive Warnung')""")
        e = g.db["errors"]
        self.assertEqual([x["kind"] for x in e], ["blocked", "forbidden", "macro", "warning"])
        self.assertEqual(e[0]["addon"], "Details")
        self.assertNotIn("addon", e[1])

    def test_warning_cap_50(self):
        g = self.game()
        g.run("for i = 1, 80 do mock.fire('LUA_WARNING', 'w' .. i) end")
        self.assertEqual(len(g.db["errors"]), 50)

    def test_record_errors_off(self):
        g = self.game(data="WFACompanionData = { format = 1, defaults = { recordErrors = false } }")
        self.assertEqual(g.ev("mock.handlerSets"), 0)
        g.run("mock.fire('ADDON_ACTION_BLOCKED', 'Details', 'x')")
        self.assertEqual(g.db["errors"], {})

    def test_secret_messages_not_stored(self):
        g = self.game(pre="function issecretvalue(v) return v == 'geheim' end")
        g.run("mock.raise('geheim')")
        self.assertEqual(g.db["errors"][0]["message"], "?")


class TestHint(LuaTestCase):
    def test_hint_once_per_signature(self):
        g1 = self.game(data=data_text())
        g1.advance(10)
        text = g1.printed()
        self.assertIn("3 updates available", text)
        self.assertIn("Details!, DBM, Plater", text)
        self.assertIn("Problems since an update", text)
        g1.logout()
        # naechster Login, selbe Signatur, wenige Stunden spaeter: kein Hinweis
        g2 = self.game(sv=g1.sv(), charsv=g1.charsv(), data=data_text(), pre="mock.now = mock.now + 3600")
        g2.advance(10)
        self.assertEqual(g2.printed(), "")
        g2.logout()
        # nach 24 Stunden wieder
        g3 = self.game(sv=g2.sv(), charsv=g2.charsv(), data=data_text(), pre="mock.now = mock.now + 90000")
        g3.advance(10)
        self.assertIn("3 updates available", g3.printed())
        g3.logout()
        # geaenderte Signatur sofort
        changed = data_text().replace('available = "4"', 'available = "5"')
        g4 = self.game(sv=g3.sv(), charsv=g3.charsv(), data=changed, pre="mock.now = mock.now + 90100")
        g4.advance(10)
        self.assertIn("3 updates available", g4.printed())

    def test_hint_german(self):
        g = self.game(data=data_text(), pre="mock.locale = 'deDE'")
        g.advance(10)
        self.assertIn("3 Updates verfügbar", g.printed())
        self.assertIn("Addon-Manager:", g.printed())

    def test_stale_data_hint(self):
        g = self.game(data=data_text(gen=START - 8 * 86400))
        g.advance(10)
        self.assertIn("is old", g.printed())
        self.assertNotIn("updates available", g.printed())

    def test_no_hint_when_disabled_or_nothing(self):
        g = self.game(data=data_text().replace("loginHint = true", "loginHint = false"))
        g.advance(10)
        self.assertEqual(g.printed(), "")
        g2 = self.game(data="WFACompanionData = { format = 1, generated = %d }" % START)
        g2.advance(10)
        self.assertEqual(g2.printed(), "")

    def test_no_hint_on_reload(self):
        g = self.game(data=data_text(), login_opts="{reload=true}")
        g.advance(10)
        self.assertEqual(g.printed(), "")

    def test_handled_requests_removed(self):
        sv = """WFACompanionDB = { canary = 3, requests = {
            { id = "1-1", type = "update_all", ts = 1 }, { id = "1-2", type = "skip", key = "x", ts = 1 } } }"""
        g = self.game(sv=sv, data=data_text(handled='{ ["1-1"] = true }'))
        reqs = g.db["requests"]
        self.assertEqual([r["id"] for r in reqs], ["1-2"])

    def test_slash_update_creates_request_once(self):
        g = self.game()
        g.run("mock.slash('update'); mock.slash('update')")
        reqs = g.db["requests"]
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]["type"], "update_all")
        self.assertRegex(reqs[0]["id"], r"^%d-\d+$" % START)
        self.assertEqual(reqs[0]["ts"], START)

    def test_request_cap_20(self):
        g = self.game()
        g.run("for i = 1, 25 do mock.ns.AddRequest('skip', {key = 'k' .. i, folder = 'F' .. i}) end")
        self.assertEqual(len(g.db["requests"]), 20)


class TestRobustData(LuaTestCase):
    def test_no_data_file(self):
        g = self.game(no_data=True)
        g.advance(10)
        self.assertEqual(g.printed(), "")
        self.assertEqual(len(g.db["sessions"]), 1)

    def test_default_data_file(self):
        g = self.game()
        self.assertIsNone(g.ev("mock.ns.data"))

    def test_garbage_data(self):
        for text in ('WFACompanionData = 5', 'WFACompanionData = "x"', 'WFACompanionData = { format = 2 }',
                     'WFACompanionData = { format = 1, updates = 5, held = "x", suspects = { 1, 2 }, '
                     'hints = { {}, 4 }, handled = 7, defaults = { memoryMinutes = "viel" } }',
                     'WFACompanionData = { format = 1, updates = { { name = {} } } }'):
            with self.subTest(text=text):
                g = self.game(data=text)
                g.advance(400)
                g.logout()
                self.assertEqual(len(g.db["sessions"]), 1)
                self.assertEqual(g.db["settings"]["memoryMinutes"], 15)

    def test_syntax_error_in_data_file(self):
        g = self.game(data="WFACompanionData = {{{{")
        self.assertEqual(len(g.db["sessions"]), 1)
        self.assertIn("Data.lua", py(g.ev("mock.loadErrors"))[0])

    def test_limits_applied(self):
        many = ",".join('{ name = "A%d", folder = "F%d", installed = "1", available = "2" }' % (i, i) for i in range(80))
        g = self.game(data="WFACompanionData = { format = 1, updates = { %s } }" % many)
        self.assertEqual(g.ev("#mock.ns.data.updates"), 60)

    def test_settings_filled_from_data_defaults(self):
        g = self.game(data="WFACompanionData = { format = 1, defaults = { memoryMinutes = 30, loginHint = false } }")
        s = g.db["settings"]
        self.assertEqual((s["memoryMinutes"], s["loginHint"], s["recordErrors"]), (30, False, True))

    def test_existing_settings_not_overridden(self):
        g = self.game(sv="WFACompanionDB = { canary = 2, settings = { memoryMinutes = 5, loginHint = false } }",
                      data="WFACompanionData = { format = 1, defaults = { memoryMinutes = 30 } }")
        self.assertEqual(g.db["settings"]["memoryMinutes"], 5)
        self.assertIs(g.db["settings"]["loginHint"], False)

    def test_corrupt_db_survives(self):
        g = self.game(sv='WFACompanionDB = { canary = "x", sessions = 4, errors = "y", settings = 3, requests = false }')
        self.assertEqual(len(g.db["sessions"]), 1)

    def test_round_checks_secret_before_comparing(self):
        g = self.game(pre="""function issecretvalue(v) return v == 777 end
                             local mt = {} mock.cmp = 0""")
        self.assertIsNone(g.ev("mock.ns.round(777)"))
        self.assertEqual(g.ev("mock.ns.round(1.234)"), 1.23)
        self.assertIsNone(g.ev("mock.ns.round(0/0)"))

    def test_request_not_deduped_against_handled(self):
        sv = 'WFACompanionDB = { canary = 3, requests = { { id = "9-1", type = "update_all", query = "", ts = 1 } } }'
        g = self.game(sv=sv, data='WFACompanionData = { format = 1 }')
        g.run("mock.ns.data.handled['9-1'] = true; mock.slash('update')")
        reqs = g.db["requests"]
        self.assertEqual(len(reqs), 2)
        self.assertNotEqual(reqs[0]["id"], reqs[1]["id"])

    def test_utf8_cut_and_pipe_escape(self):
        g = self.game()
        self.assertEqual(g.ev("mock.ns.cut('aä', 2)"), "a")         # ä = 2 Bytes, nicht zerschneiden
        self.assertEqual(g.ev("mock.ns.cut('aä', 3)"), "aä")
        self.assertEqual(g.ev("mock.ns.cut('a€b', 3)"), "a")        # € = 3 Bytes
        self.assertEqual(g.ev("mock.ns.plain('|cffff0000Rot|r |Hx|hlink|h a|b')"), "Rot link a||b")
        hint = "ä" * 150 + "|cff"
        g = self.game(data='WFACompanionData = { format = 1, hints = { "%s" } }' % hint)
        h = g.ev("mock.ns.data.hints[1]")
        self.assertLessEqual(len(h.encode("utf-8")), 200)
        h.encode("utf-8").decode("utf-8")
        self.assertNotIn("|c", h)

    def test_usage_and_characters_pruned(self):
        rows = ["WFACompanionDB = { canary = 3, usage = {"]
        for i in range(450):
            rows.append('["A%d"] = { last = %d, sessions = 1 },' % (i, START - 1000 + i))
        rows.append('["Alt"] = { last = %d, sessions = 9 },' % (START - 200 * 86400))
        rows.append("}, characters = {")
        for i in range(70):
            rows.append('["R-C%d"] = { name = "C%d", realm = "R", last = %d },' % (i, i, START - 1000 + i))
        rows.append("}, }")
        g = self.game(sv="\n".join(rows))
        usage = g.db["usage"]
        self.assertNotIn("Alt", usage)
        self.assertNotIn("A0", usage)
        self.assertIn("A449", usage)
        self.assertLessEqual(len(usage), 400)
        chars = g.db["characters"]
        self.assertLessEqual(len(chars), 60)
        self.assertNotIn("R-C0", chars)
        self.assertIn("Testrealm-Testa", chars)


class TestUI(LuaTestCase):
    def test_settings_category_registered_and_opens(self):
        g = self.game()
        self.assertEqual(g.ev("#mock.settings.categories"), 1)
        self.assertEqual(g.ev("#mock.settings.registered"), 1)
        g.run("mock.slash('')")
        self.assertEqual(py(g.ev("mock.settings.opened")), [100])

    def test_no_open_in_combat(self):
        g = self.game()
        g.run("mock.combat = true; mock.slash('')")
        self.assertEqual(g.ev("#mock.settings.opened"), 0)
        self.assertIn("combat", g.printed())

    def test_panel_builds_once_and_refreshes(self):
        g = self.game(data=data_text())
        g.run("mock.cpu.Details = {[0]=1.5,[1]=2.5}; mock.cpu['DBM-Core'] = {[0]=0.2}")
        g.run("mock.settings.categories[1].frame:Show()")
        frames = g.ev("#mock.frames")
        g.run("mock.settings.categories[1].frame:Hide(); mock.settings.categories[1].frame:Show()")
        self.assertEqual(g.ev("#mock.frames"), frames)           # nichts neu gebaut
        self.assertTrue(g.ev("mock.ns.UI ~= nil"))

    def test_panel_not_built_in_combat_then_after(self):
        g = self.game()
        g.run("mock.combat = true; mock.settings.categories[1].frame:Show()")
        before = g.ev("#mock.frames")
        g.run("mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        self.assertGreater(g.ev("#mock.frames"), before)

    def test_load_outdated_checkbox_sets_api_and_request(self):
        g = self.game()
        g.run("mock.settings.categories[1].frame:Show()")
        # Der Schalter ist das letzte CheckButton-Fenster.
        g.run("""local last
                 for _, f in ipairs(mock.frames) do if f._kind == 'CheckButton' then last = f end end
                 last:SetChecked(true); last:Click()""")
        self.assertFalse(g.ev("mock.versionCheck"))
        reqs = g.db["requests"]
        self.assertEqual((reqs[0]["type"], reqs[0]["value"]), ("load_outdated", True))

    def test_compartment_functions(self):
        g = self.game(data=data_text())
        g.run("WFACompanion_OnCompartmentClick('WFACompanion', 'LeftButton')")
        self.assertEqual(g.ev("#mock.settings.opened"), 1)
        g.run("WFACompanion_OnCompartmentEnter('WFACompanion', UIParent)")
        lines = py(g.ev("GameTooltip._lines"))
        self.assertTrue(any("Updates available: 3" in x for x in lines))
        g.run("WFACompanion_OnCompartmentLeave()")
        self.assertFalse(g.ev("GameTooltip:IsShown()"))

    def test_perf_and_mem_commands(self):
        g = self.game()
        g.run("mock.cpu.Details = {[0]=3.5}; mock.cpu['DBM-Core'] = {[0]=0.5}; mock.mem.Details = 2048; mock.mem['DBM-Core'] = 9216")
        g.run("mock.slash('perf')")
        out = g.printed()
        self.assertLess(out.index("Details!"), out.index("Deadly Boss Mods"))
        g.run("mock.printed = {}; mock.slash('mem')")
        self.assertEqual(g.ev("mock.memUpdates"), 1)
        out = g.printed()
        self.assertLess(out.index("Deadly Boss Mods"), out.index("Details!"))
        self.assertIn("9.0", out)

    def test_mem_command_blocked_in_combat(self):
        g = self.game()
        g.run("mock.combat = true; mock.slash('mem')")
        self.assertEqual(g.ev("mock.memUpdates"), 0)

    def test_help(self):
        g = self.game()
        g.run("mock.slash('hilfe')")
        self.assertIn("/wfa perf", g.printed())


class TestInventory(LuaTestCase):
    KEY = "Testrealm-Testa"

    def char(self, g):
        return g.db["characters"][self.KEY]

    def test_bags_after_login_and_change(self):
        g = self.game()
        g.advance(10)
        b = self.char(g)["bags"]
        self.assertEqual((b["slots"], b["used"]), (16, 3))
        self.assertEqual(b["items"][1], {"id": 2589, "name": "Leinenstoff", "count": 27, "quality": 1, "icon": 132889})
        self.assertNotIn("bank", self.char(g))
        g.run("mock.bags[0].items[1] = nil; mock.fire('BAG_UPDATE_DELAYED')")
        g.advance(6)
        self.assertEqual(len(self.char(g)["bags"]["items"]), 1)

    def test_bank_only_while_open_and_kept_after(self):
        g = self.game(pre="mock.bankTabs = {[0] = {6, 7}, [2] = {15}}; mock.bankMoney = 5000000; "
                          "mock.bags[6] = {size = 24, items = {[2] = {id = 1, name = 'Erz', count = 5, quality = 1, icon = 9}}}; "
                          "mock.bags[7] = {size = 24, items = {}}; "
                          "mock.bags[15] = {size = 98, items = {[1] = {id = 3, name = 'Trank', count = 2, quality = 2, icon = 8}}}")
        g.advance(10)
        self.assertNotIn("bank", self.char(g))
        g.run("mock.openBank()")
        g.advance(3)
        bank = self.char(g)["bank"]
        self.assertEqual((bank["slots"], bank["used"], bank["items"][0]["name"]), (48, 1, "Erz"))
        acc = g.db["accountBank"]
        self.assertEqual((acc["money"], acc["slots"], acc["items"][0]["count"]), (5000000, 98, 2))
        g.run("mock.fire('PLAYERBANKSLOTS_CHANGED'); mock.closeBank(); mock.fire('BAG_UPDATE_DELAYED')")
        g.advance(10)
        self.assertEqual(self.char(g)["bank"]["items"][0]["name"], "Erz")     # letzter Stand bleibt
        self.assertEqual(g.db["accountBank"]["money"], 5000000)

    def test_link_extras(self):
        g = self.game()
        f = "mock.ns.Arsenal.LinkExtras('|Hitem:10264:8486:::::::60:102::1:2:12727:13:|h[x]|h')"
        self.assertEqual(tuple(g.ev(f)), (8486, "12727:13"))
        self.assertIsNone(g.ev("(mock.ns.Arsenal.LinkExtras('|Hitem:1001::::::::60:::::|h[x]|h'))"))
        self.assertIsNone(g.ev("(mock.ns.Arsenal.LinkExtras('kaputt'))"))

    def test_logout_reads_pending_bags(self):
        g = self.game()
        g.advance(10)
        g.run("mock.bags[0].items[9] = {id = 77, name = 'Fund', count = 1, quality = 3, icon = 1}; mock.fire('BAG_UPDATE_DELAYED')")
        g.logout()
        self.assertIn(77, [i["id"] for i in self.char(g)["bags"]["items"]])

    def test_missing_or_throwing_apis(self):
        for pre in ("C_Container = nil; C_Bank = nil", "Enum.BagIndex = nil; Enum.BankType = nil",
                    "C_Container.GetContainerItemInfo = function() error('x') end; C_Bank.FetchPurchasedBankTabIDs = function() error('x') end"):
            g = self.game(pre=pre)
            g.advance(10)
            g.run("mock.openBank()")
            g.advance(5)
            g.logout()
            self.assertNotIn("bank", self.char(g))

    def test_not_read_in_combat(self):
        g = self.game()
        g.advance(10)
        g.run("mock.combat = true; mock.bags[0].items = {}; mock.fire('BAG_UPDATE_DELAYED')")
        g.advance(10)
        self.assertEqual(self.char(g)["bags"]["used"], 3)
        g.run("mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        g.advance(10)
        self.assertEqual(self.char(g)["bags"]["used"], 0)


class TestGearData(LuaTestCase):
    """Was die Ausruestungsrechnung braucht: ganzer Link, Bindung, Charakterwerte, Talente, Rezepte."""
    KEY = "Testrealm-Testa"

    def char(self, g):
        return g.db["characters"][self.KEY]

    def test_link_and_binding(self):
        g = self.game(pre="mock.bags[0].items = {[1] = {id = 5, name = 'Ring', count = 1, quality = 2, icon = 1, bound = true}, "
                          "[2] = {id = 5, name = 'Ring', count = 1, quality = 2, icon = 1, bound = false}}")
        g.advance(10)
        items = self.char(g)["bags"]["items"]
        self.assertEqual([(i["id"], i["count"], i["bound"]) for i in items], [(5, 1, True), (5, 1, False)])
        self.assertNotIn("link", items[0])

    def test_stats_and_talents(self):
        g = self.game(pre="""function UnitStat(_, i) return 10 + i, 20 + i end
            function UnitArmor() return 100, 120 end
            function GetHitModifier() return 3 end
            function GetCombatRatingBonus(cr) return cr == 6 and 2 or 0 end
            mock.talents = { 0, 0, 3 }
            function CanDualWield() return true end""")
        g.advance(10)
        c = self.char(g)
        self.assertEqual(c["base"], {"str": 21, "agi": 22, "sta": 23, "int": 24, "spi": 25, "armor": 120, "hit": 5, "sphit": 0})
        self.assertEqual(c["talents"], [0, 0, 3])
        self.assertIs(c["dualWield"], True)
        g.run("mock.talents = {0, 0, 0}; mock.fire('TRAIT_CONFIG_UPDATED')")     # zurueckgesetzt
        g.advance(10)
        self.assertNotIn("talents", self.char(g))

    def test_talent_trees_without_points_are_missing(self):
        """Das Spiel nennt nur Baeume mit Punkten; das Talentfenster zeigt fuer die anderen 0."""
        g = self.game(pre="""mock.talents = { 0, 9, 0 }
            C_Traits.GetGroupCurrencyInfo = function()
                return { { traitNodeGroupID = 32, currencyInfos = { { spent = 9 } } } } end""")
        g.advance(10)
        self.assertEqual(self.char(g)["talents"], [0, 9, 0])

    def test_secret_and_missing_values(self):
        g = self.game(pre="""function UnitStat() error('x') end
            function UnitArmor() return 'geheim', 'geheim' end
            issecretvalue = function(v) return v == 'geheim' end
            mock.bags[0].items = {[1] = {id = 5, name = 'Ring', count = 1, quality = 2, icon = 1, bound = 'geheim'}}""")
        g.advance(10)
        c = self.char(g)
        self.assertNotIn("base", c)
        self.assertNotIn("talents", c)
        self.assertNotIn("bound", c["bags"]["items"][0])

    def test_account_id_marks_characters_and_bank(self):
        g = self.game(pre="mock.bankTabs[2] = {15}; mock.bags[15] = {size = 4, items = {[1] = {id = 5, name = 'Ring', count = 1}}}")
        g.advance(10)
        g.run("mock.openBank()")
        g.advance(3)
        account = g.db["accountId"]
        bank = g.db["accountBank"]
        self.assertEqual(self.char(g)["account"], account)
        self.assertEqual((bank["account"], bank["realm"], bank["faction"]), (account, "Testrealm", "Alliance"))

    def test_recipes_only_learned_and_wearable(self):
        g = self.game(pre="""
            local links = {[1] = '|Hitem:100::|h[Robe]|h', [2] = '|Hitem:101::|h[Trank]|h', [3] = '|Hitem:102::|h[Hut]|h',
                           [4] = '|Hitem:103::|h[Gurt]|h'}
            mock.recipes, mock.rank = {1, 2, 3}, 100
            C_TradeSkillUI = {
                GetBaseProfessionInfo = function()
                    return {professionID = 197, professionName = 'Schneiderei', skillLevel = mock.rank} end,
                GetFilteredRecipeIDs = function() return mock.recipes end,
                GetRecipeInfo = function(id) return {learned = id ~= 3} end,
                GetRecipeOutputItemData = function(id) return {hyperlink = links[id]} end,
            }
            C_Item = C_Item or {}
            C_Item.GetItemInfoInstant = function(id) return id, 'x', 'y', id == 101 and '' or 'INVTYPE_ROBE' end""")

        def ids():
            return sorted(i["id"] for i in self.char(g)["recipes"]["197"]["items"])
        g.advance(10)
        self.assertNotIn("recipes", self.char(g))
        g.run("mock.fire('TRADE_SKILL_SHOW')")
        g.advance(3)
        self.assertEqual(ids(), [100])
        g.run("mock.recipes = {4}; mock.fire('TRADE_SKILL_LIST_UPDATE')")     # Filter im Fenster: nichts vergessen
        g.advance(5)
        self.assertEqual(ids(), [100, 103])
        g.run("mock.rank = 1; mock.fire('TRADE_SKILL_LIST_UPDATE')")          # neu gelernter Beruf
        g.advance(5)
        self.assertEqual(ids(), [103])
        g.run("C_TradeSkillUI.IsTradeSkillLinked = function() return true end; mock.recipes = {1}; "
              "mock.fire('TRADE_SKILL_LIST_UPDATE')")
        g.advance(5)
        self.assertEqual(ids(), [103])                                        # fremdes Fenster aendert nichts


class TestArsenal(LuaTestCase):
    KEY = "Testrealm-Testa"

    def char(self, g):
        return g.db["characters"][self.KEY]

    def test_data_filled_after_login(self):
        g = self.game()
        g.advance(10)
        c = self.char(g)
        self.assertEqual((c["name"], c["realm"], c["classFile"], c["level"]), ("Testa", "Testrealm", "MAGE", 60))
        self.assertEqual((c["race"], c["raceFile"], c["faction"]), ("Mensch", "Human", "Alliance"))
        self.assertEqual((c["guild"], c["guildRank"], c["money"], c["zone"]), ("Die Testgilde", "Mitglied", 1234567, "Sturmwind"))
        self.assertEqual((c["achievementPoints"], c["ilvl"], c["ilvlMax"]), (215, 38.3, 41.5))
        self.assertEqual(c["fullName"], "Testa")
        profs = c["professions"]
        self.assertEqual([p["name"] for p in profs], ["Kräuterkunde", "Alchemie", "Angeln", "Kochen"])
        self.assertEqual([p["kind"] for p in profs], ["primary", "primary", "secondary", "secondary"])
        self.assertEqual((profs[0]["skillLine"], profs[0]["rank"], profs[0]["max"], profs[0]["icon"]), (182, 150, 225, 136065))
        gear = c["gear"]
        self.assertEqual([x["slot"] for x in gear], [1, 5, 16])
        self.assertEqual(gear[1], {"slot": 5, "id": 1002, "name": "Brustplatte der Probe", "ilvl": 42, "quality": 4})
        # Altes Verhalten bleibt: Sitzungsfelder sind weiter da.
        self.assertEqual(c["spec"], "Frost")
        self.assertEqual(c["role"], "DAMAGER")

    def test_not_read_before_delay(self):
        g = self.game()
        self.assertNotIn("gear", self.char(g))

    def test_surname_from_second_unitname_value(self):
        g = self.game(pre="mock.player.surname = 'Feuerhand'")
        g.advance(10)
        c = self.char(g)
        self.assertEqual(c["fullName"], "Testa-Feuerhand")
        self.assertEqual(c["surname"], "Feuerhand")
        self.assertEqual(c["name"], "Testa")

    def test_surname_inside_name_with_regional_unique_names(self):
        g = self.game(pre="mock.player.name = 'Testa-Feuerhand'; function RegionalUniqueNamesEnabled() return true end")
        g.advance(10)
        c = g.db["characters"]["Testrealm-Testa-Feuerhand"]
        self.assertEqual(c["fullName"], "Testa-Feuerhand")
        self.assertEqual(c["surname"], "Feuerhand")

    def test_profession_event_updates_throttled(self):
        g = self.game()
        g.advance(10)
        g.run("mock.char.profInfo[1][3] = 151; for i = 1, 20 do mock.fire('SKILL_LINES_CHANGED') end")
        self.assertEqual(self.char(g)["professions"][0]["rank"], 150)
        g.advance(5)
        self.assertEqual(self.char(g)["professions"][0]["rank"], 151)
        g.run("mock.reads = 0; local o = GetProfessions; GetProfessions = function(...) mock.reads = mock.reads + 1; return o(...) end")
        g.run("for i = 1, 20 do mock.fire('SKILL_LINES_CHANGED') end")
        g.advance(5)
        self.assertEqual(g.ev("mock.reads"), 1)

    def test_equipment_event_updates_gear(self):
        g = self.game()
        g.advance(10)
        g.run("mock.char.gear[2] = {id = 1004, name = 'Amulett der Probe', ilvl = 44, quality = 5}; mock.fire('PLAYER_EQUIPMENT_CHANGED', 2)")
        g.advance(5)
        gear = self.char(g)["gear"]
        self.assertEqual([x["slot"] for x in gear], [1, 2, 5, 16])
        g.run("mock.char.gear[2] = nil; mock.fire('PLAYER_EQUIPMENT_CHANGED', 2)")
        g.advance(5)
        self.assertEqual([x["slot"] for x in self.char(g)["gear"]], [1, 5, 16])

    def test_guild_level_money_events(self):
        g = self.game()
        g.advance(10)
        g.run("mock.char.guild = nil; mock.char.inGuild = false; mock.char.money = 99; mock.player.level = 61; "
              "mock.fire('PLAYER_GUILD_UPDATE'); mock.fire('PLAYER_MONEY'); mock.fire('PLAYER_LEVEL_UP', 61)")
        g.advance(5)
        c = self.char(g)
        self.assertEqual(c["guild"], "")
        self.assertEqual(c["level"], 61)
        self.assertEqual(c["money"], 1234567)  # Geld wird bewusst langsamer nachgezogen
        g.advance(30)
        self.assertEqual(self.char(g)["money"], 99)

    def test_zero_rank_falls_back_to_skill_line_info(self):
        g = self.game(pre="mock.char.profInfo[1][3] = 0; mock.char.profInfo[1][4] = 0; "
                          "mock.char.skillLineInfo[182] = {skillLevel = 120, maxSkillLevel = 225}")
        g.advance(10)
        p = self.char(g)["professions"][0]
        self.assertEqual((p["rank"], p["max"]), (120, 225))

    def test_zero_rank_without_fallback_api_does_not_fail(self):
        g = self.game(pre="mock.char.profInfo[1][3] = 0; mock.char.profInfo[1][4] = 0; C_TradeSkillUI = nil")
        g.advance(10)
        self.assertEqual(self.char(g)["professions"][0]["rank"], 0)

    def test_all_seven_profession_positions_read(self):
        g = self.game(pre="mock.char.professions = {1, 2, 3, 4, 5, 6, 7}; "
                          "for i = 3, 7 do mock.char.profInfo[i] = {'Beruf' .. i, 1, i, 75, 0, 0, 900 + i} end")
        g.advance(10)
        profs = self.char(g)["professions"]
        self.assertEqual(len(profs), 7)
        self.assertEqual([p["kind"] for p in profs], ["primary", "primary"] + ["secondary"] * 5)

    def test_guild_kept_while_data_not_loaded_then_caught_up(self):
        g = self.game()
        g.advance(10)
        g.run("mock.char.guildLoading = true; mock.fire('PLAYER_GUILD_UPDATE')")
        g.advance(15)
        self.assertEqual(self.char(g)["guild"], "Die Testgilde")
        g.run("mock.char.guildLoading = false")
        g.advance(15)
        self.assertEqual(self.char(g)["guild"], "Die Testgilde")

    def test_guild_cleared_when_not_in_guild(self):
        g = self.game()
        g.advance(10)
        g.run("mock.char.guild = nil; mock.char.inGuild = false; mock.fire('PLAYER_GUILD_UPDATE')")
        g.advance(5)
        self.assertEqual(self.char(g)["guild"], "")

    def test_money_saved_again_at_logout(self):
        g = self.game()
        g.advance(10)
        g.run("mock.char.money = 5; mock.char.zone = 'Eisenschmiede'")
        g.logout()
        c = self.char(g)
        self.assertEqual((c["money"], c["zone"]), (5, "Eisenschmiede"))

    def test_combat_defers_and_catches_up(self):
        g = self.game(pre="mock.combat = true")
        g.advance(30)
        self.assertNotIn("gear", self.char(g))
        g.run("mock.char.gear[5].name = 'Neue Brust'; mock.fire('PLAYER_EQUIPMENT_CHANGED', 5)")
        g.advance(30)
        self.assertNotIn("gear", self.char(g))
        g.run("mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        g.advance(30)
        c = self.char(g)
        self.assertEqual(c["gear"][1]["name"], "Neue Brust")
        self.assertEqual(len(c["professions"]), 4)

    def test_event_in_combat_is_marked_and_not_read(self):
        g = self.game()
        g.advance(10)
        g.run("mock.combat = true; mock.char.profInfo[2][3] = 80; mock.fire('SKILL_LINES_CHANGED')")
        g.advance(30)
        self.assertEqual(self.char(g)["professions"][1]["rank"], 75)
        g.run("mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        g.advance(30)
        self.assertEqual(self.char(g)["professions"][1]["rank"], 80)

    def test_missing_apis_do_not_fail(self):
        pre = ("UnitRace = nil; UnitFactionGroup = nil; GetGuildInfo = nil; GetMoney = nil; GetRealZoneText = nil; "
               "GetZoneText = nil; GetTotalAchievementPoints = nil; GetAverageItemLevel = nil; GetProfessions = nil; "
               "GetProfessionInfo = nil; GetInventoryItemLink = nil; C_Item = nil; Constants = nil; "
               "RegionalUniqueNamesEnabled = nil; INVSLOT_FIRST_EQUIPPED = nil; INVSLOT_LAST_EQUIPPED = nil")
        g = self.game(pre=pre)
        g.advance(30)
        g.run("mock.fire('SKILL_LINES_CHANGED'); mock.fire('PLAYER_EQUIPMENT_CHANGED'); mock.fire('PLAYER_MONEY')")
        g.advance(30)
        g.logout()
        c = self.char(g)
        self.assertEqual((c["name"], c["level"]), ("Testa", 60))
        self.assertNotIn("gear", c)
        self.assertNotIn("professions", c)

    def test_apis_that_throw_do_not_fail(self):
        g = self.game(pre="GetProfessionInfo = function() error('boom') end; GetInventoryItemLink = function() error('boom') end; "
                          "UnitRace = function() error('boom') end")
        g.advance(30)
        c = self.char(g)
        self.assertEqual(c["gear"], {})
        self.assertEqual(c["professions"], {})
        self.assertEqual(c["guild"], "Die Testgilde")

    def test_limits(self):
        many = "mock.char.gear = {}; for s = 1, 40 do mock.char.gear[s] = {id = 2000 + s, name = 'X' .. s, ilvl = 1, quality = 1} end"
        g = self.game(pre=many)
        g.advance(10)
        self.assertLessEqual(len(self.char(g)["gear"]), 19)
        self.assertLessEqual(len(self.char(g)["professions"]), 8)

    def test_long_and_pipe_text_is_cleaned(self):
        g = self.game(pre="mock.char.guild = string.rep('G', 300); mock.char.gear[1].name = 'A|cff00ff00B|rC'")
        g.advance(10)
        c = self.char(g)
        self.assertLessEqual(len(c["guild"]), 60)
        self.assertNotIn("|cff", c["gear"][0]["name"])

    def test_late_item_data_is_retried_twice(self):
        g = self.game(pre="mock.itemCached = false")
        g.advance(10)
        self.assertIsNone(self.char(g)["gear"][0].get("ilvl"))
        g.run("mock.itemCached = true")
        g.advance(15)
        self.assertEqual(self.char(g)["gear"][0]["ilvl"], 40)

    def test_retries_are_bounded(self):
        g = self.game(pre="mock.itemCached = false; mock.reads = 0; local o = GetInventoryItemLink; "
                          "GetInventoryItemLink = function(...) mock.reads = mock.reads + 1; return o(...) end")
        g.advance(300)
        self.assertLessEqual(g.ev("mock.reads"), 3 * 19)

    def test_second_character_keeps_first(self):
        g = self.game()
        g.advance(10)
        g.logout()
        g2 = self.game(sv=g.sv(), charsv="", pre="mock.player.name = 'Zweit'; mock.player.class = 'PRIEST'; "
                                                "mock.char.professions = {1}; mock.char.gear = {}")
        g2.advance(10)
        chars = g2.db["characters"]
        self.assertEqual(set(chars), {"Testrealm-Testa", "Testrealm-Zweit"})
        self.assertEqual(len(chars["Testrealm-Testa"]["gear"]), 3)
        self.assertEqual(chars["Testrealm-Zweit"]["gear"], {})
        self.assertEqual(len(chars["Testrealm-Zweit"]["professions"]), 1)

    def test_roundtrip_through_saved_variables(self):
        g = self.game()
        g.advance(10)
        g.logout()
        g2 = self.game(sv=g.sv(), login=False)
        self.assertEqual(g2.db["characters"][self.KEY]["gear"][0]["name"], "Helm der Probe")


class TestStats(LuaTestCase):
    KEY = "Testrealm-Testa"

    def c(self, g):
        return g.db["characters"][self.KEY]

    def sess(self, g, n=0):
        return self.c(g)["sessions"][n]

    def test_login_starts_session_and_stats(self):
        g = self.game()
        g.advance(10)
        c = self.c(g)
        s = c["sessions"][0]
        self.assertEqual((s["open"], s["levelFrom"], s["levelTo"], s["quests"], s["deaths"]), (True, 60, 60, 0, 0))
        self.assertEqual(s["ilvlFrom"], 38.3)
        self.assertEqual(s["moneyStart"], 1234567)
        self.assertIn("Sturmwind", s["zones"])
        self.assertEqual(c["stats"]["sessions"], 1)
        self.assertEqual(c["stats"]["bestIlvl"], 38.3)
        self.assertGreater(c["stats"]["firstSeen"], 0)

    def test_counters(self):
        g = self.game()
        g.advance(6)
        g.run("""mock.fire('PLAYER_LEVEL_UP', 61); mock.player.level = 61
                 mock.fire('QUEST_TURNED_IN', 1, 100, 50); mock.fire('QUEST_TURNED_IN', 2, 100, 50)
                 mock.fire('PLAYER_DEAD')
                 mock.fire('ACHIEVEMENT_EARNED', 6); mock.fire('ACHIEVEMENT_EARNED', 7, true)
                 mock.char.money = mock.char.money + 5000; mock.fire('PLAYER_MONEY')
                 mock.char.money = mock.char.money - 2000; mock.fire('PLAYER_MONEY')
                 mock.char.zone = 'Eisenschmiede'; mock.fire('ZONE_CHANGED_NEW_AREA')
                 mock.fire('ZONE_CHANGED_NEW_AREA')""")
        g.advance(100)
        c = self.c(g)
        s, st = c["sessions"][0], c["stats"]
        self.assertEqual((s["levelTo"], s["quests"], s["deaths"]), (61, 2, 1))
        self.assertEqual(s["achievements"], ["Stufe 10"])
        self.assertEqual(s["moneyDelta"], 3000)
        self.assertEqual(s["zones"], ["Sturmwind", "Eisenschmiede"])
        self.assertEqual((st["levels"], st["quests"], st["deaths"], st["achievements"], st["moneyGained"]), (1, 2, 1, 1, 5000))
        self.assertGreaterEqual(s["seconds"], 60)
        self.assertEqual(st["seconds"], s["seconds"])

    def test_level_up_survives_stale_unit_level(self):
        # UnitLevel bleibt die ganze Sitzung auf dem alten Wert stehen
        g = self.game()
        g.advance(6)
        g.run("mock.fire('PLAYER_LEVEL_UP', 61); mock.fire('PLAYER_LEVEL_UP', 62)")
        g.advance(200)
        g.logout()
        c = self.c(g)
        self.assertEqual((c["sessions"][0]["levelFrom"], c["sessions"][0]["levelTo"], c["level"]), (60, 62, 62))

    def test_level_up_with_unreadable_level(self):
        g = self.game(pre="function issecretvalue(v) return v == 61 end")
        g.advance(6)
        g.run("mock.player.level = 61; mock.fire('PLAYER_LEVEL_UP', 61)")
        g.advance(200)
        self.assertEqual((self.sess(g)["levelTo"], self.c(g)["level"]), (61, 61))

    def test_level_up_survives_reload_and_logout(self):
        g = self.game()
        g.advance(6)
        g.run("mock.player.level = 61; mock.fire('PLAYER_LEVEL_UP', 61)")
        g.logout()
        self.assertEqual((self.sess(g)["levelTo"], self.c(g)["level"]), (61, 61))

    def test_new_character_with_same_name_starts_low(self):
        g = self.game()
        g.logout()
        g2 = self.game(sv=g.sv(), pre="mock.player.level = 1")
        g2.advance(6)
        self.assertEqual(self.c(g2)["level"], 1)

    def test_loot_only_own_and_quality_three_or_more(self):
        g = self.game()
        g.run("""mock.itemQuality[501] = 3; mock.itemQuality[502] = 4; mock.itemQuality[503] = 2
                 local me = mock.player.guid
                 mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(501, 'Blaues Ding', '0070dd')), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 1, me)
                 mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(502, 'Lila Ding')), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 2, me)
                 mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(502, 'Lila Ding')), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 3, me)
                 mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(503, 'Graues Ding', '1eff00')), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 4, me)
                 mock.fire('CHAT_MSG_LOOT', 'Anderer erhält Beute: ' .. mock.link(504, 'Fremdes', 'a335ee') .. '.', 'Anderer', '', '', 'Anderer', '', 0, 0, '', 0, 5, 'Player-9-9')""")
        s = self.sess(g)
        self.assertEqual([(x["name"], x["quality"], x["id"]) for x in s["loot"]],
                         [("Blaues Ding", 3, 501), ("Lila Ding", 4, 502)])
        self.assertEqual(self.c(g)["stats"]["epicLoot"], 2)

    def test_loot_quality_from_link_color_without_api(self):
        g = self.game()
        g.run("""local me = mock.player.guid
                 mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(777, 'Farbe', 'ff8000')), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 1, me)""")
        self.assertEqual(self.sess(g)["loot"][0]["quality"], 5)

    def test_secret_loot_text_is_ignored(self):
        g = self.game(pre="function issecretvalue(v) return type(v) == 'string' and v:find('GEHEIM') ~= nil end")
        g.run("""mock.itemQuality[501] = 4
                 mock.fire('CHAT_MSG_LOOT', 'GEHEIM ' .. mock.lootMsg(mock.link(501, 'X')), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 1, mock.player.guid)""")
        self.assertFalse(self.sess(g)["loot"])
        self.assertEqual(self.c(g)["stats"]["epicLoot"], 0)

    def test_list_limits_ten(self):
        g = self.game()
        g.run("""mock.itemQuality = setmetatable({}, {__index = function() return 4 end})
                 for i = 1, 15 do
                     mock.achievements[100 + i] = 'E' .. i; mock.fire('ACHIEVEMENT_EARNED', 100 + i)
                     mock.char.zone = 'Zone' .. i; mock.fire('ZONE_CHANGED_NEW_AREA')
                     mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(900 + i, 'L' .. i)), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, i, mock.player.guid)
                 end""")
        s, st = self.sess(g), self.c(g)["stats"]
        self.assertEqual((len(s["achievements"]), len(s["zones"]), len(s["loot"])), (10, 10, 10))
        self.assertEqual((st["achievements"], st["epicLoot"]), (15, 15))

    def test_logout_closes_reload_leaves_open(self):
        g = self.game()
        g.advance(120)
        g.run("mock.player.level = 61")
        g.logout()
        s = self.sess(g)
        self.assertFalse(s["open"])
        self.assertEqual((s["levelTo"], s["seconds"]), (61, s["seconds"]))
        self.assertGreaterEqual(s["seconds"], 120)
        g2 = self.game()
        g2.advance(10)
        g2.logout(reload=True)
        self.assertTrue(self.sess(g2)["open"])

    def test_reload_continues_same_session(self):
        g = self.game()
        g.advance(60)
        g.run("mock.fire('QUEST_TURNED_IN', 1, 1, 1)")
        g.logout(reload=True)
        g2 = self.game(sv=g.sv(), charsv=g.charsv(), login=False,
                       pre="mock.now = mock.now + 90")
        g2.run("mock.login({reload=true})")
        g2.run("mock.fire('QUEST_TURNED_IN', 2, 1, 1)")
        g2.advance(30)
        c = self.c(g2)
        self.assertEqual(len(c["sessions"]), 1)
        self.assertEqual(c["sessions"][0]["quests"], 2)
        self.assertEqual(c["stats"]["sessions"], 1)
        self.assertEqual(c["stats"]["quests"], 2)
        self.assertGreaterEqual(c["stats"]["seconds"], 60)

    def test_late_continue_makes_new_session_and_closes_old(self):
        g = self.game()
        g.advance(30)
        g.logout(reload=True)
        g2 = self.game(sv=g.sv(), charsv=g.charsv(), login=False, pre="mock.now = mock.now + 700")
        g2.run("mock.login({reload=true})")
        c = self.c(g2)
        self.assertEqual(len(c["sessions"]), 2)
        self.assertTrue(c["sessions"][0]["open"])
        self.assertFalse(c["sessions"][1]["open"])
        self.assertEqual(c["stats"]["sessions"], 2)

    def test_regular_logout_then_login_is_new_session(self):
        g = self.game()
        g.advance(30)
        g.logout()
        g2 = self.game(sv=g.sv(), charsv=g.charsv(), login=False, pre="mock.now = mock.now + 60")
        g2.run("mock.login({})")
        self.assertEqual(len(self.c(g2)["sessions"]), 2)

    def test_twenty_sessions_cap_keeps_totals(self):
        sv = charsv = ""
        for n in range(23):
            g = self.game(sv=sv, charsv=charsv, login=False, pre="mock.now = mock.now + %d" % (n * 5000))
            g.run("mock.login({})")
            g.run("mock.fire('PLAYER_DEAD')")
            g.advance(5)
            g.logout()
            sv, charsv = g.sv(), g.charsv()
        c = self.c(g)
        self.assertEqual(len(c["sessions"]), 20)
        self.assertEqual(c["stats"]["sessions"], 23)
        self.assertEqual(c["stats"]["deaths"], 23)

    def test_ilvl_from_late_and_best(self):
        g = self.game(pre="mock.char.equippedIlvl = 0")
        g.run("mock.char.equippedIlvl = 50; mock.fire('PLAYER_AVG_ITEM_LEVEL_UPDATE')")
        g.advance(61)
        s = self.sess(g)
        self.assertEqual((s["ilvlFrom"], s["ilvlTo"]), (50, 50))
        g.run("mock.char.equippedIlvl = 45")
        g.advance(61)
        self.assertEqual(self.c(g)["stats"]["bestIlvl"], 50)

    def test_ticker_keeps_duration_current(self):
        g = self.game()
        g.advance(190)
        self.assertGreaterEqual(self.sess(g)["seconds"], 180)

    def test_played_time_passive_and_optional_request(self):
        g = self.game()
        g.run("mock.fire('TIME_PLAYED_MSG', 123456, 789)")
        c = self.c(g)
        self.assertEqual((c["playedTotal"], c["playedLevel"]), (123456, 789))
        g.advance(20)
        self.assertEqual(g.ev("mock.playedRequests"), 0)
        g2 = self.game(login=False, pre="")
        g2.run("mock.login({}); WFACompanionDB.settings.requestPlayed = true")
        g2.run("mock.fire('PLAYER_ENTERING_WORLD', true, false)")
        g2.advance(20)
        self.assertGreaterEqual(g2.ev("mock.playedRequests"), 1)

    def test_played_request_not_in_combat(self):
        g = self.game(login=False)
        g.run("mock.fire('ADDON_LOADED', 'WFACompanion'); WFACompanionDB.settings.requestPlayed = true; mock.combat = true")
        g.run("mock.fire('PLAYER_ENTERING_WORLD', true, false)")
        g.advance(20)
        self.assertEqual(g.ev("mock.playedRequests"), 0)

    def test_garbage_in_saved_data_survives(self):
        pre = ("WFACompanionDB = {characters = {['Testrealm-Testa'] = {name='Testa', realm='Testrealm', "
               "stats = 'x', sessions = {5, 'a', {open = true, start = 'kaputt'}}}}}")
        g = self.game(pre=pre)
        g.run("mock.fire('QUEST_TURNED_IN', 1, 1, 1)")
        g.advance(70)
        self.assertEqual(self.c(g)["stats"]["quests"], 1)

    def test_no_session_without_character(self):
        g = self.game(pre="mock.player.name = nil; function UnitName() return nil end")
        g.advance(70)
        self.assertFalse(g.db["characters"])

    def test_roll_lines_and_other_texts_do_not_count(self):
        g = self.game()
        g.run("""mock.itemQuality[501] = 4
                 local me = mock.player.guid
                 local l = mock.link(501, 'Wuerfel')
                 mock.fire('CHAT_MSG_LOOT', 'Need Roll - 98 for ' .. l .. ' by Testa', 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 1, me)
                 mock.fire('CHAT_MSG_LOOT', 'You won: ' .. l, 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 2, me)
                 mock.fire('CHAT_MSG_LOOT', mock.lootMsg(l, 3), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 3, me)
                 mock.fire('CHAT_MSG_LOOT', LOOT_ITEM_PUSHED_SELF:format(l), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 4, me)""")
        c = g.db["characters"][self.KEY]
        self.assertEqual(c["stats"]["epicLoot"], 2)
        self.assertEqual(len(c["sessions"][0]["loot"]), 1)

    def test_epic_counts_only_quality_four_and_five(self):
        g = self.game()
        g.run("""mock.itemQuality[1] = 3; mock.itemQuality[2] = 4; mock.itemQuality[3] = 5; mock.itemQuality[4] = 6; mock.itemQuality[5] = 7
                 for i = 1, 5 do
                     mock.fire('CHAT_MSG_LOOT', mock.lootMsg(mock.link(i, 'X' .. i)), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, i, mock.player.guid)
                 end""")
        self.assertEqual(g.db["characters"][self.KEY]["stats"]["epicLoot"], 2)

    def test_reload_flag_independent_of_event_order(self):
        for order in ("lu", "ul"):
            g = self.game()
            g.advance(5)
            if order == "lu":
                g.run("mock.fire('PLAYER_LOGOUT'); mock.fire('ADDONS_UNLOADING', false)")
            else:
                g.run("mock.fire('ADDONS_UNLOADING', false); mock.fire('PLAYER_LOGOUT')")
            self.assertTrue(g.db["characters"][self.KEY]["sessions"][0]["open"], order)
            g2 = self.game()
            g2.run("mock.fire('ADDONS_UNLOADING', true); mock.fire('PLAYER_LOGOUT')")
            self.assertFalse(g2.db["characters"][self.KEY]["sessions"][0]["open"], order)

    def test_gap_after_reload_is_not_play_time(self):
        g = self.game()
        g.advance(60)
        g.logout(reload=True)
        g2 = self.game(sv=g.sv(), charsv=g.charsv(), login=False, pre="mock.now = mock.now + 500")
        g2.run("mock.login({reload=true})")
        c = self.c(g2)
        self.assertEqual(len(c["sessions"]), 1)
        self.assertLess(c["stats"]["seconds"], 80)
        self.assertEqual(c["stats"]["seconds"], c["sessions"][0]["seconds"])

    def test_single_long_step_is_capped(self):
        g = self.game()
        g.run("mock.now = mock.now + 5000; mock.fire('PLAYER_DEAD')")
        g.run("mock.fire('PLAYER_ENTERING_WORLD', false, false)")
        self.assertLessEqual(self.c(g)["stats"]["seconds"], 120)

    def test_missing_loot_globals_record_nothing(self):
        g = self.game(pre="LOOT_ITEM_SELF = nil; LOOT_ITEM_SELF_MULTIPLE = nil; LOOT_ITEM_PUSHED_SELF = nil; LOOT_ITEM_CREATED_SELF = nil")
        g.run("""mock.itemQuality[1] = 4
                 mock.fire('CHAT_MSG_LOOT', mock.link(1, 'X'), 'Testa', '', '', 'Testa', '', 0, 0, '', 0, 1, mock.player.guid)""")
        self.assertEqual(self.c(g)["stats"]["epicLoot"], 0)

    def test_secret_already_flag_is_not_touched(self):
        g = self.game(pre="function issecretvalue(v) return v == 'GEHEIM' end")
        g.run("mock.fire('ACHIEVEMENT_EARNED', 6, 'GEHEIM')")
        self.assertEqual(self.c(g)["stats"]["achievements"], 0)

    def test_missing_apis_do_not_fail(self):
        g = self.game(pre="GetMoney = nil; GetAverageItemLevel = nil; GetRealZoneText = nil; GetZoneText = nil; "
                          "GetAchievementInfo = nil; RequestTimePlayed = nil; UnitLevel = nil")
        g.run("mock.fire('PLAYER_MONEY'); mock.fire('ACHIEVEMENT_EARNED', 6); mock.fire('PLAYER_LEVEL_UP', 61)")
        g.advance(70)
        self.assertEqual(self.c(g)["stats"]["levels"], 1)


class TestPortrait(LuaTestCase):
    KEY = "Testrealm-Testa"

    def c(self, g):
        return g.db["characters"][self.KEY]

    def test_success_hides_ui_for_shot_and_restores(self):
        g = self.game()
        g.advance(10)
        g.run("mock.slash('portrait')")
        self.assertFalse(g.ev("UIParent:IsShown()"))
        g.advance(1)
        self.assertEqual(g.ev("mock.shots"), 1)
        self.assertEqual(g.ev("mock.uiShownAtShot[1]"), False)
        self.assertTrue(g.ev("UIParent:IsShown()"))
        c = self.c(g)
        self.assertAlmostEqual(c["portraitShot"], g.ev("time()"), delta=2)
        self.assertIn("Hero picture taken", g.printed())

    def test_german_alias_and_german_text(self):
        g = self.game(pre="mock.locale = 'deDE'")
        g.run("mock.slash('bild')")
        g.advance(2)
        self.assertEqual(g.ev("mock.shots"), 1)
        self.assertIn("Heldenbild gemacht", g.printed())

    def test_no_shot_in_combat(self):
        g = self.game()
        g.run("mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED'); mock.slash('portrait')")
        g.advance(5)
        self.assertEqual(g.ev("mock.shots"), 0)
        self.assertTrue(g.ev("UIParent:IsShown()"))
        self.assertIn("combat", g.printed())
        self.assertIsNone(self.c(g).get("portraitShot"))

    def test_failure_restores_ui_without_timestamp(self):
        g = self.game()
        g.run("mock.shotFails = true; mock.slash('portrait')")
        g.advance(2)
        self.assertTrue(g.ev("UIParent:IsShown()"))
        self.assertIsNone(self.c(g).get("portraitShot"))
        self.assertIn("could not be taken", g.printed())

    def test_timeout_restores_ui(self):
        g = self.game()
        g.run("mock.shotSilent = true; mock.slash('portrait')")
        g.advance(2)
        self.assertFalse(g.ev("UIParent:IsShown()"))
        g.advance(2)
        self.assertTrue(g.ev("UIParent:IsShown()"))
        self.assertIsNone(self.c(g).get("portraitShot"))

    def test_combat_during_wait_restores_after_combat(self):
        g = self.game()
        g.run("mock.slash('portrait')")
        g.run("mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED')")
        self.assertFalse(g.ev("UIParent:IsShown()"))     # im Kampf nicht erlaubt: bleibt vorgemerkt
        g.advance(2)
        self.assertEqual(g.ev("mock.shots"), 0)
        g.run("mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        self.assertTrue(g.ev("UIParent:IsShown()"))

    def test_ui_hidden_before_stays_hidden(self):
        g = self.game()
        g.run("UIParent:Hide(); mock.slash('portrait')")
        g.advance(2)
        self.assertEqual(g.ev("mock.shots"), 1)
        self.assertFalse(g.ev("UIParent:IsShown()"))

    def test_second_call_while_running_is_ignored(self):
        g = self.game()
        g.run("mock.slash('portrait'); mock.slash('portrait')")
        g.advance(2)
        self.assertEqual(g.ev("mock.shots"), 1)

    def test_foreign_screenshot_event_is_ignored_while_waiting(self):
        g = self.game()
        g.run("mock.slash('portrait'); mock.fire('SCREENSHOT_SUCCEEDED')")
        self.assertFalse(g.ev("UIParent:IsShown()"))
        g.advance(2)
        self.assertTrue(g.ev("UIParent:IsShown()"))

    def test_auto_on_levelup_only_when_enabled(self):
        g = self.game()
        g.run("mock.fire('PLAYER_LEVEL_UP', 61)")
        g.advance(10)
        self.assertEqual(g.ev("mock.shots"), 0)
        g.run("WFACompanionDB.settings.autoPortrait = true; mock.fire('PLAYER_LEVEL_UP', 62)")
        g.advance(10)
        self.assertEqual(g.ev("mock.shots"), 1)

    def test_auto_levelup_in_combat_is_skipped_silently(self):
        g = self.game()
        g.run("WFACompanionDB.settings.autoPortrait = true; mock.fire('PLAYER_LEVEL_UP', 62); mock.combat = true")
        g.advance(10)
        self.assertEqual(g.ev("mock.shots"), 0)
        self.assertNotIn("combat", g.printed())

    def test_hide_window_is_short(self):
        g = self.game()
        g.run("mock.slash('portrait')")
        g.advance(0.2)
        self.assertEqual(g.ev("mock.shots"), 1)

    def test_combat_during_capture_gives_hint_and_restores_after(self):
        g = self.game()
        g.run("mock.slash('portrait'); mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED')")
        self.assertIn("Alt+Z", g.printed())
        self.assertFalse(g.ev("UIParent:IsShown()"))
        g.run("mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        self.assertTrue(g.ev("UIParent:IsShown()"))

    def test_auto_levelup_in_combat_waits_for_combat_end(self):
        g = self.game()
        g.run("WFACompanionDB.settings.autoPortrait = true; mock.combat = true; mock.fire('PLAYER_REGEN_DISABLED'); mock.fire('PLAYER_LEVEL_UP', 62)")
        g.advance(10)
        self.assertEqual(g.ev("mock.shots"), 0)
        g.run("mock.combat = false; mock.fire('PLAYER_REGEN_ENABLED')")
        g.advance(5)
        self.assertEqual(g.ev("mock.shots"), 1)

    def test_second_call_gives_hint(self):
        g = self.game()
        g.run("mock.slash('portrait'); mock.slash('portrait')")
        self.assertIn("already being taken", g.printed())

    def test_late_success_after_timeout_still_counts(self):
        g = self.game()
        g.run("mock.shotSilent = true; mock.slash('portrait')")
        g.advance(4)
        self.assertTrue(g.ev("UIParent:IsShown()"))
        self.assertNotIn("could not", g.printed())
        g.run("mock.fire('SCREENSHOT_SUCCEEDED')")
        self.assertIsNotNone(self.c(g).get("portraitShot"))
        self.assertIn("Hero picture taken", g.printed())
        g.advance(10)
        self.assertNotIn("could not", g.printed())

    def test_no_event_at_all_reports_failure_after_ten_seconds(self):
        g = self.game()
        g.run("mock.shotSilent = true; mock.slash('portrait')")
        g.advance(12)
        self.assertIn("could not be taken", g.printed())
        g.run("mock.fire('SCREENSHOT_SUCCEEDED')")
        self.assertIsNone(self.c(g).get("portraitShot"))

    def test_settings_page_has_button_and_checks(self):
        g = self.game()
        g.run("mock.settings.categories[1].frame._scripts.OnShow()")
        g.advance(1)
        self.assertGreaterEqual(g.ev("mock.shots"), 0)
        self.assertFalse(g.db["settings"]["requestPlayed"])
        self.assertFalse(g.db["settings"]["autoPortrait"])

    def test_help_lists_portrait(self):
        g = self.game()
        g.run("mock.slash('hilfe')")
        self.assertIn("/wfa portrait", g.printed())


class TestSerialize(LuaTestCase):
    def test_roundtrip_in_client_format(self):
        g = self.game()
        g.run("mock.raise('line\\nbreak \"quoted\"')")
        g.logout()
        text = g.sv()
        self.assertTrue(text.startswith("WFACompanionDB = {\n\t[\""))
        self.assertIn("-- [1]", text)
        g2 = self.game(sv=text, charsv=g.charsv())
        self.assertEqual(g2.db["errors"][0]["message"], 'line\nbreak "quoted"')


def make_sample(path):
    """Beispiel-SavedVariables mit drei Sitzungen, Fehlern, Taint-Meldung und Anfragen."""
    sv = charsv = ""
    for n in range(3):
        g = Game(sv=sv, charsv=charsv, data=data_text(gen=START),
                 pre="mock.now = mock.now + %d; mock.player.level = %d" % (n * 90000, 58 + n),
                 login=False)
        g.run("mock.login({loadMs={Details=%d}, reload=%s})" % (180 + n * 40, "true" if n == 1 else "false"))
        g.run("mock.cpu.Details = {[0]=%.2f,[4]=%.1f,[2]=0.9,[9]=%d,[10]=0}" % (0.4 + n * 0.3, 11.5 + n * 6, n))
        g.run("mock.cpu['DBM-Core'] = {[0]=0.2,[4]=3.1,[2]=0.5,[9]=0,[10]=0}; mock.mem.Details = %d; mock.mem['DBM-Core'] = 8200" % (12000 + n * 800))
        g.run("mock.fps = %d" % (82 - n * 9))
        g.advance(900)
        g.run(PLAY % {"lv": 58 + n, "n": n, "id": 600 + n * 10})
        g.advance(30)
        g.run("mock.fire('PLAYER_REGEN_DISABLED')")
        g.advance(95)
        g.run("mock.fire('ENCOUNTER_START', 1, 'Boss'); mock.fire('PLAYER_REGEN_ENABLED')")
        g.advance(1200)
        if n == 1:
            g.run("mock.raise('Interface\\\\AddOns\\\\Details\\\\Core.lua:88: attempt to index a nil value')")
            g.run("mock.raise('Interface\\\\AddOns\\\\Details\\\\Core.lua:88: attempt to index a nil value')")
            g.run("mock.fire('ADDON_ACTION_BLOCKED', 'Plater', 'TargetUnit()')")
        if n == 2:
            g.run("mock.raise('Interface\\\\AddOns\\\\DBM-Core\\\\Timers.lua:12: bad argument #1')")
            g.run("mock.slash('update')")
            g.run("mock.ns.AddRequest('rollback', {key='cf-61284', folder='Details', name='Details!'})")
        if n == 2:
            g.run("mock.fire('TIME_PLAYED_MSG', 612345, 9876); mock.slash('portrait')")
        g.advance(10)
        g.logout(reload=(n == 0))
        sv, charsv = g.sv(), g.charsv()
        last = g
    # Zweiter Charakter mit anderen Berufen und Ausruestung (gleiche Kontodatei).
    g = Game(sv=sv, charsv="", data=data_text(gen=START),
             pre=("mock.now = mock.now + 300000; mock.player.name = 'Zweitchar'; mock.player.class = 'WARRIOR'; "
                  "mock.player.classLocal = 'Krieger'; mock.player.level = 42; mock.spec.name = 'Schutz'; "
                  "mock.spec.role = 'TANK'; mock.char.race = 'Zwerg'; mock.char.raceFile = 'Dwarf'; "
                  "mock.char.guild = nil; mock.char.money = 80000; mock.char.zone = 'Eisenschmiede'; "
                  "mock.char.professions = {1, 2}; "
                  "mock.char.profInfo = {[1] = {'Bergbau', 136248, 200, 225, 0, 0, 186}, [2] = {'Schmiedekunst', 136241, 190, 225, 0, 0, 164}}; "
                  "mock.char.gear = {[1] = {id = 2001, name = 'Eisenhelm', ilvl = 30, quality = 2}, "
                  "[16] = {id = 2002, name = 'Kriegshammer', ilvl = 33, quality = 3}}; "
                  "mock.char.avgIlvl = 31.0; mock.char.equippedIlvl = 30.5"),
             login=False)
    g.run("mock.login({})")
    g.advance(10)
    g.run(PLAY % {"lv": 41, "n": 7, "id": 800})
    g.advance(1500)
    g.run("mock.fire('TIME_PLAYED_MSG', 98765, 4321)")
    g.advance(10)
    g.logout()
    last = g
    Path(path).write_text(last.sv(), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--sample":
        make_sample(sys.argv[2])
    else:
        unittest.main()

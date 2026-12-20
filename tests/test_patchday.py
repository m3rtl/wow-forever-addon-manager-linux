"""Patch-Uebersicht: Einteilung, Abschalten/Wieder einschalten, Config.wtf-Schalter."""
import unittest
from unittest import mock

import wfa_chars as ch
import wfa_core as core
import wfa_patchday as pd
from helpers import OfflineCase, build_info, make_addon, make_wow, write


def pkg(key, folders, status="?", remote=None, unassigned=False, forever="ok"):
    p = core.Package(key, key, list(folders), "1.0", forever, "CF", remote, status)
    if unassigned:
        p.meta["unassigned"] = True
    return p


class Base(OfflineCase):
    def setUp(self):
        super().setUp()
        self.addons = make_wow(self.tmp, build_info(("wow_forever", "1.61.0.1")))
        self.mgr = core.Manager(addons_dir=self.addons)
        self.mgr.client_version = "1.61.0"
        self.mgr.client_interface = 16100
        self.wtf = self.addons.parent.parent / "WTF"
        p = mock.patch.object(self.mgr, "wow_running", return_value=False)
        self.running = p.start()
        self.addCleanup(p.stop)

    def char(self, name, text="", acc="A#1", realm="Realm"):
        write(self.wtf / "Account" / acc / realm / name / "AddOns.txt", text)

    def states(self, name, acc="A#1", realm="Realm"):
        c = next(c for c in ch.list_characters(self.wtf) if (c.account, c.realm, c.name) == (acc, realm, name))
        return ch.read_states(c)


class ReportTests(Base):
    def test_split(self):
        make_addon(self.addons, "Good", interface=16100)
        make_addon(self.addons, "Fix", interface=16001)
        make_addon(self.addons, "Old", interface=16001)
        make_addon(self.addons, "Mine", interface=16001)
        make_addon(self.addons, "LibFix", interface=16100)
        (self.addons / "Plain").mkdir()
        write(self.addons / "Plain" / "Plain.lua", "")
        rem = core.Remote("2.0", "2.0", "CF", "u", 1, "f.zip")
        pkgs = [pkg("good", ["Good"]),
                pkg("fix", ["Fix", "LibFix"], status=core.UPDATE, remote=rem, forever="veraltet"),
                pkg("old", ["Old"], status="aktuell", forever="veraltet"),
                pkg("mine", ["Mine"], status=core.UNASSIGNED, unassigned=True, forever="veraltet"),
                pkg("plain", ["Plain"], forever="nein")]
        rep = pd.report(self.mgr, pkgs)
        keys = lambda l: [i.pkg.key for i in l]  # noqa: E731
        self.assertEqual(keys(rep.ok), ["good"])
        self.assertEqual(keys(rep.fixable), ["fix"])
        self.assertEqual(rep.fixable[0].folders, ["Fix"])   # Bibliothek passt, wird nicht doppelt genannt
        self.assertEqual(keys(rep.outdated), ["old"])
        self.assertEqual(keys(rep.unmanaged), ["mine"])
        self.assertEqual(keys(rep.no_forever), ["plain"])
        self.assertEqual(len(rep.stale), 3)

    def test_update_without_remote_is_not_fixable(self):
        make_addon(self.addons, "X", interface=16001)
        rep = pd.report(self.mgr, [pkg("x", ["X"], status=core.UPDATE, remote=None, forever="veraltet")])
        self.assertEqual(len(rep.outdated), 1)
        self.assertFalse(rep.fixable)

    def test_client_and_banner(self):
        make_addon(self.addons, "Fix", interface=16001)
        make_addon(self.addons, "Old", interface=16001)
        rem = core.Remote("2.0", "2.0", "CF", "u", 1, "f.zip")
        pkgs = [pkg("fix", ["Fix"], status=core.UPDATE, remote=rem, forever="veraltet"),
                pkg("old", ["Old"], forever="veraltet")]
        self.assertIsNone(pd.banner_text(self.mgr, pkgs))   # kein Wechsel
        rep = pd.report(self.mgr, pkgs)
        self.assertEqual((rep.old, rep.new, rep.changed), (None, "1.61.0", False))
        self.mgr.last_client_change = ("1.60.1", "1.61.0")
        rep = pd.report(self.mgr, pkgs)
        self.assertEqual((rep.old, rep.new, rep.changed), ("1.60.1", "1.61.0", True))
        self.assertEqual(pd.banner_text(self.mgr, pkgs), "Neue WoW-Version: 2 Addons sind veraltet, davon 1 mit Update.")
        self.assertEqual(pd.banner_text(self.mgr, pkgs[1:]), "Neue WoW-Version: 1 Addon ist veraltet.")
        self.assertIsNone(pd.banner_text(self.mgr, []))


class DisableTests(Base):
    def setUp(self):
        super().setUp()
        make_addon(self.addons, "Old", interface=16001)
        make_addon(self.addons, "Fine", interface=16100)
        self.char("Zed", "Old: enabled\nFine: enabled\n")
        self.char("Amy", "Old: disabled\nFine: enabled\n")     # hatte Old schon aus
        self.char("Bob", "Fine: enabled\n", acc="B#2")          # kein Eintrag = an
        self.items = [pkg("old", ["Old"], forever="veraltet")]

    def test_refuses_while_running(self):
        for val in (True, None):
            self.running.return_value = val
            res = pd.disable_outdated(self.mgr, self.items)
            self.assertFalse(res.ok)
        self.assertEqual(self.states("Zed")["Old"], True)
        self.assertEqual(pd.remembered(self.mgr), {})

    def test_disable_remembers_only_ours(self):
        res = pd.disable_outdated(self.mgr, self.items)
        self.assertTrue(res.ok, res.message)
        self.assertFalse(self.states("Zed")["Old"])
        self.assertTrue(self.states("Zed")["Fine"])
        self.assertFalse(self.states("Bob", "B#2")["Old"])
        mem = pd.remembered(self.mgr)
        self.assertEqual(sorted(tuple(c) for c in mem["Old"]), [("A#1", "Realm", "Zed"), ("B#2", "Realm", "Bob")])
        bak = self.mgr.paths.data_dir / "addons_txt_backups"
        self.assertTrue(any(bak.rglob("AddOns.txt")))

    def test_unknown_state_needs_confirmation(self):
        self.running.return_value = None
        self.assertFalse(pd.disable_outdated(self.mgr, self.items).ok)
        self.assertEqual(pd.remembered(self.mgr), {})
        self.assertTrue(pd.disable_outdated(self.mgr, self.items, wow_ok=True).ok)
        make_addon(self.addons, "Old", interface=16100)
        self.assertEqual(pd.reenable_ready(self.mgr, self.items), [])
        self.assertFalse(pd.reenable(self.mgr).ok)
        self.assertEqual(pd.reenable_ready(self.mgr, self.items, wow_ok=True), ["Old"])
        self.running.return_value = True   # laeuft sicher: auch mit wow_ok Abbruch
        self.assertFalse(pd.disable_outdated(self.mgr, self.items, wow_ok=True).ok)
        self.assertFalse(pd.reenable(self.mgr, wow_ok=True).ok)
        self.assertFalse(pd.set_load_outdated(self.mgr, True, wow_ok=True).ok)

    def test_store_lock_serializes_processes(self):
        import fcntl
        import threading
        import time
        lockfile = pd._store_path(self.mgr).with_name("patchday.json.lock")
        lockfile.parent.mkdir(parents=True, exist_ok=True)
        done = []
        with open(lockfile, "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            t = threading.Thread(target=lambda: done.append(pd.disable_outdated(self.mgr, self.items)))
            t.start()
            time.sleep(0.4)
            self.assertFalse(done)   # wartet auf die fremde Sperre
            fcntl.flock(fh, fcntl.LOCK_UN)
        t.join(5)
        self.assertTrue(done and done[0].ok)

    def test_reenable_ready_only_ok_and_only_ours(self):
        pd.disable_outdated(self.mgr, self.items)
        # noch veraltet: nichts passiert
        self.assertEqual(pd.reenable_ready(self.mgr, self.items), [])
        self.assertFalse(self.states("Zed")["Old"])
        # Update eingespielt
        make_addon(self.addons, "Old", interface=16100)
        self.assertEqual(pd.reenable_ready(self.mgr, self.items), ["Old"])
        self.assertTrue(self.states("Zed")["Old"])
        self.assertTrue(self.states("Bob", "B#2")["Old"])
        self.assertFalse(self.states("Amy")["Old"])        # von uns nicht angefasst
        self.assertEqual(pd.remembered(self.mgr), {})

    def test_reenable_ready_waits_for_wow(self):
        pd.disable_outdated(self.mgr, self.items)
        make_addon(self.addons, "Old", interface=16100)
        self.running.return_value = True
        self.assertEqual(pd.reenable_ready(self.mgr, self.items), [])
        self.assertIn("Old", pd.remembered(self.mgr))

    def test_reenable_all(self):
        pd.disable_outdated(self.mgr, self.items)
        self.running.return_value = True
        self.assertFalse(pd.reenable(self.mgr).ok)
        self.running.return_value = False
        self.assertTrue(pd.reenable(self.mgr).ok)
        self.assertTrue(self.states("Zed")["Old"])
        self.assertFalse(self.states("Amy")["Old"])
        self.assertEqual(pd.remembered(self.mgr), {})

    def test_store_is_per_installation(self):
        pd.disable_outdated(self.mgr, self.items)
        data = pd._load(self.mgr)
        self.assertEqual(list(data["installs"]), [str(self.addons)])


class ConfigWtfTests(Base):
    def cfg(self):
        return self.wtf / "Config.wtf"

    def test_missing_is_default(self):
        (self.wtf).mkdir(parents=True)
        self.assertIs(pd.load_outdated_state(self.mgr), False)
        res = pd.set_load_outdated(self.mgr, True)
        self.assertTrue(res.ok)
        self.assertEqual(self.cfg().read_bytes(), b'SET checkAddonVersion "0"\r\n')
        self.assertIs(pd.load_outdated_state(self.mgr), True)

    def test_none_without_wtf(self):
        self.assertIsNone(pd.load_outdated_state(self.mgr))
        self.assertFalse(pd.set_load_outdated(self.mgr, True).ok)

    def test_change_keeps_rest_and_crlf(self):
        write(self.cfg(), b'SET gxFullscreen "1"\r\nSET checkAddonVersion "1"\r\nSET lastCharacterIndex "3"\r\n')
        self.assertIs(pd.load_outdated_state(self.mgr), False)
        self.assertTrue(pd.set_load_outdated(self.mgr, True).ok)
        self.assertEqual(self.cfg().read_bytes(),
                         b'SET gxFullscreen "1"\r\nSET checkAddonVersion "0"\r\nSET lastCharacterIndex "3"\r\n')
        bak = self.cfg().with_name("Config.wtf.wfa-bak")
        self.assertIn(b'checkAddonVersion "1"', bak.read_bytes())
        self.assertIs(pd.load_outdated_state(self.mgr), True)

    def test_remove_and_lf_without_trailing_newline(self):
        write(self.cfg(), b'SET a "1"\nSET CHECKADDONVERSION "0"\nSET b "2"')
        self.assertTrue(pd.set_load_outdated(self.mgr, False).ok)
        self.assertEqual(self.cfg().read_bytes(), b'SET a "1"\nSET b "2"')
        self.assertIs(pd.load_outdated_state(self.mgr), False)
        self.assertTrue(pd.set_load_outdated(self.mgr, True).ok)
        self.assertEqual(self.cfg().read_bytes(), b'SET a "1"\nSET b "2"\nSET checkAddonVersion "0"\n')

    def test_refuses_while_running(self):
        write(self.cfg(), b'SET a "1"\n')
        self.running.return_value = True
        self.assertFalse(pd.set_load_outdated(self.mgr, True).ok)
        self.assertEqual(self.cfg().read_bytes(), b'SET a "1"\n')


if __name__ == "__main__":
    unittest.main()

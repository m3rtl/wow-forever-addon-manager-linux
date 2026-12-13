"""Schnellfilter der Hauptliste: reine Filterfunktion, ohne Fenster."""
import unittest

import wfa_core as core

try:
    import wfa_gui
except Exception:  # noqa: BLE001 - ohne GTK nicht pruefbar
    wfa_gui = None


def pkg(name, folders=(), status=core.CURRENT, **kw):
    p = core.Package(f"k:{name}", name, list(folders) or [name], "1", "ok", "CF", None, status)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


@unittest.skipIf(wfa_gui is None, "GTK nicht verfuegbar")
class FilterMatch(unittest.TestCase):
    def test_text_name_and_folder_case_insensitive(self):
        p = pkg("Deadly Boss Mods", ["DBM-Core", "DBM-GUI"])
        self.assertTrue(wfa_gui.filter_match(p, "boss"))
        self.assertTrue(wfa_gui.filter_match(p, " dbm-gui "))
        self.assertFalse(wfa_gui.filter_match(p, "questie"))
        self.assertTrue(wfa_gui.filter_match(p, ""))

    def test_modes(self):
        fm = wfa_gui.filter_match
        self.assertTrue(fm(pkg("A", status=core.UPDATE), mode="update"))
        self.assertFalse(fm(pkg("A", status=core.UPDATE, ignored=True), mode="update"))
        self.assertFalse(fm(pkg("A"), mode="update"))
        self.assertTrue(fm(pkg("A", status=core.HELD), mode="held"))
        self.assertTrue(fm(pkg("A", status=core.SKIPPED), mode="held"))
        self.assertFalse(fm(pkg("A"), mode="held"))
        self.assertTrue(fm(pkg("A"), mode="disabled", disabled=True))
        self.assertFalse(fm(pkg("A"), mode="disabled"))
        self.assertTrue(fm(pkg("A", missing=["Ace3"]), mode="problem"))
        self.assertTrue(fm(pkg("A"), mode="problem", problem=True))
        self.assertFalse(fm(pkg("A"), mode="problem"))
        self.assertTrue(fm(pkg("A", status=core.UNASSIGNED), mode="nosource"))
        self.assertFalse(fm(pkg("A"), mode="nosource"))

    def test_text_and_mode_combine(self):
        p = pkg("Questie", status=core.UPDATE)
        self.assertTrue(wfa_gui.filter_match(p, "ques", "update"))
        self.assertFalse(wfa_gui.filter_match(p, "dbm", "update"))


if __name__ == "__main__":
    unittest.main()

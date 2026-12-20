"""Ersatzfelder des Charakterfensters, wenn die Cairo-Anbindung fehlt (Fenstertests nur mit WFA_GUI_TESTS=1)."""
import os
import unittest
import unittest.mock

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, GdkPixbuf
    import wfa_arsenal as A
    import wfa_arsenal_ui as U
    HAVE_GUI = os.environ.get("WFA_GUI_TESTS") == "1" and Gdk.Display.get_default() is not None
except (ImportError, ValueError):
    U = None
    HAVE_GUI = False


@unittest.skipIf(U is None or not HAVE_GUI, "GTK/Xvfb nicht verfuegbar (WFA_GUI_TESTS=1 unter xvfb-run setzen)")
class TestTiles(unittest.TestCase):
    def test_cairo_available_in_tests(self):
        self.assertTrue(U.HAVE_CAIRO)
        self.assertIsInstance(U.Tile(20, U.shield_painter), U._DrawTile)

    def test_plain_tile_without_cairo(self):
        item = A.GearItem(slot=1, item_id=7050, name="Seidenes Stirnband", ilvl=32, quality=2)
        with unittest.mock.patch.object(U, "HAVE_CAIRO", False):
            painters = [U.slot_painter(1, item), U.slot_painter(11, None), U.crest_painter("PRIEST", "Priester"),
                        U.prof_painter("Schneiderei"), U.shield_painter]
            tiles = [U.Tile(44, p) for p in painters]
        for t in tiles:
            self.assertIsInstance(t, U._PlainTile)
        self.assertIn("S", tiles[0].label.get_label())
        pix = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 36, 36)
        tiles[0].set_pixbuf(pix)
        self.assertEqual(tiles[0].stack.get_visible_child_name(), "image")
        tiles[0].set_pixbuf(None)
        self.assertEqual(tiles[0].stack.get_visible_child_name(), "text")


if __name__ == "__main__":
    unittest.main()

"""Wowhead-Tooltips: HTML in Zeilen zerlegen, Cache, Adresse (ohne Netz)."""
import unittest
from unittest import mock

import wfa_icons as I
from helpers import OfflineCase
from wfa_base import ApiError

HTML = ('<table><tr><td><!--n--><b class="q2">Tunika</b><span class="q"><br>Gegenstandsstufe <!--i-->65</span>'
        '<table width="100%"><tr><td>Brust</td><th><span class="q1">Leder</span></th></tr></table><span>+19 St\u00e4rke</span><br />'
        '<span class="q"><a href="/item-set=184/x" class="q">Set</a> (0/2)</span><div class="q0 indent"><span>'
        '<a href="/forever/de/item=16713/x">G\u00fcrtel &amp; Co</a></span><br /></div><script>x</script>'
        '<div class="whtt-sellprice">Preis: <span class="moneygold">2</span> <span class="moneysilver">67</span></div></td></tr></table>')
DATA = {"name": "Tunika", "quality": 2, "icon": "INV_Chest", "tooltip": HTML}


class Parse(unittest.TestCase):
    def test_lines(self):
        lines = I.parse_tooltip(HTML)
        text = ["".join(s[0] for s in ln["l"]) for ln in lines]
        self.assertEqual(text[:4], ["Tunika", "Gegenstandsstufe 65", "Brust", "+19 St\u00e4rke"])
        self.assertEqual(lines[0]["l"][0][1], "q2")
        self.assertEqual(lines[2]["r"], [["Leder", "q1", 0]])
        part = next(ln for ln in lines if ln.get("indent"))
        self.assertEqual(part["l"], [["G\u00fcrtel & Co", "q0", 16713]])
        self.assertEqual([s[1] for s in lines[-1]["l"] if s[1]], ["moneygold", "moneysilver"])

    def test_garbage(self):
        for t in (None, "", "<table><tr><td", "</td></td></table>", "<" * 5000):
            self.assertIsInstance(I.parse_tooltip(t), list)
        self.assertLessEqual(len(I.parse_tooltip("a<br>" * 5000)), I.MAX_LINES)


class Fetch(OfflineCase):
    def test_url_cache_and_icon_name(self):
        with mock.patch("wfa_http.http_json", return_value=DATA) as hj:
            t = I.tooltip(self.tmp, 10264, 8486, "12727:1", "de", True)
            self.assertEqual(hj.call_args[0][0], "https://nether.wowhead.com/forever/de/tooltip/item/10264?bonus=12727:1&ench=8486")
            I.tooltip(self.tmp, 10264, 0, "", "en", True)
            self.assertEqual(hj.call_args[0][0], "https://nether.wowhead.com/forever/tooltip/item/10264")
        self.assertEqual((t["icon"], t["quality"]), ("inv_chest", 2))
        with mock.patch("wfa_http.http_json") as hj:
            self.assertEqual(I.tooltip(self.tmp, 10264, 8486, "12727:1", "de", True), t)
            self.assertEqual(I.item_icon_name(self.tmp, 10264, True), "inv_chest")
            hj.assert_not_called()

    def test_no_consent_and_errors(self):
        with mock.patch("wfa_http.http_json") as hj:
            self.assertIsNone(I.tooltip(self.tmp, 5, enabled=False))
            self.assertIsNone(I.tooltip(self.tmp, 0, enabled=True))
            self.assertIsNone(I.fetch_file(self.tmp, 134414, "eu", False))
            hj.assert_not_called()
        for bad in ({}, [], {"tooltip": ""}, {"error": "Entity not found"}):
            with mock.patch("wfa_http.http_json", return_value=bad):
                self.assertIsNone(I.tooltip(self.tmp, 7, enabled=True))
        with mock.patch("wfa_http.http_json", side_effect=ApiError("weg", "net")):
            self.assertIsNone(I.tooltip(self.tmp, 7, enabled=True))

    def test_old_entry_survives_failed_refresh(self):
        with mock.patch("wfa_http.http_json", return_value=DATA), mock.patch("wfa_icons.time.time", return_value=1000.0):
            old = I.tooltip(self.tmp, 9, enabled=True)
        with mock.patch("wfa_http.http_json", side_effect=ApiError("weg", "net")) as hj:
            self.assertEqual(I.tooltip(self.tmp, 9, enabled=True), old)
            hj.assert_called_once()


if __name__ == "__main__":
    unittest.main()

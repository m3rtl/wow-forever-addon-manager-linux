"""Symbole (GUI-frei): sichere Namen, Grenzen, Cache, Zustimmung. Netz immer gemockt."""
import json
import unittest
from pathlib import Path
from unittest import mock

import wfa_icons as I
from wfa_base import ApiError
from helpers import OfflineCase

PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 50
JPG = b"\xff\xd8\xff\xe0" + b"x" * 50


def fake_download(data, calls=None):
    def dl(url, dest, limit=None, **kw):
        if calls is not None:
            calls.append(url)
        if len(data) > limit:
            raise ApiError("zu gross", "other")
        Path(dest).write_bytes(data)
        return len(data)
    return dl


class TestNames(unittest.TestCase):
    def test_safe_name(self):
        for ok in ("inv_helmet_01", "trade_mining", "a"):
            self.assertEqual(I.safe_name(ok), ok)
        for bad in ("../x", "A_b", "a.b", "a/b", "", None, 5, "a b", "x" * 200):
            self.assertIsNone(I.safe_name(bad))

    def test_tables(self):
        self.assertEqual(I.class_icon("WARRIOR"), "classicon_warrior")
        self.assertIsNone(I.class_icon("NIX"))
        self.assertEqual(I.profession_icon("Bergbau"), "trade_mining")
        self.assertEqual(I.profession_icon("x", 182), "trade_herbalism")
        self.assertEqual(I.profession_icon("x", 0, "eigenes_symbol"), "eigenes_symbol")
        self.assertEqual(I.profession_icon("Unbekannt", 0, "../boese"), None)


class TestFetch(OfflineCase):
    def test_no_consent_no_network(self):
        with mock.patch("wfa_http.download_file") as dl, mock.patch("wfa_http.http_json") as hj:
            self.assertIsNone(I.fetch(self.tmp, "trade_mining", enabled=False))
            self.assertIsNone(I.item_icon(self.tmp, 123, enabled=False))
            self.assertEqual(I.load_many(self.tmp, [("a", "item", 1), ("b", "icon", "trade_mining")], lambda *a: None, enabled=False), 0)
        dl.assert_not_called()
        hj.assert_not_called()

    def test_download_and_cache_hit(self):
        calls = []
        with mock.patch("wfa_http.download_file", fake_download(PNG, calls)):
            p = I.fetch(self.tmp, "trade_mining", enabled=True)
            self.assertEqual(p.name, "trade_mining.png")
            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0].endswith("/trade_mining.jpg"))
        with mock.patch("wfa_http.download_file") as dl:       # zweites Mal ohne Netz
            self.assertEqual(I.fetch(self.tmp, "trade_mining", enabled=True), p)
            dl.assert_not_called()
        with mock.patch("wfa_http.download_file", fake_download(JPG)):
            self.assertEqual(I.fetch(self.tmp, "x_y", enabled=True).suffix, ".jpg")

    def test_limits_and_type(self):
        with mock.patch("wfa_http.download_file", fake_download(b"\xff\xd8\xff" + b"x" * (I.MAX_BYTES + 1))):
            self.assertIsNone(I.fetch(self.tmp, "gross", enabled=True))
        with mock.patch("wfa_http.download_file", fake_download(b"<html>kein bild</html>")):
            self.assertIsNone(I.fetch(self.tmp, "html", enabled=True))
        self.assertIsNone(I.cached(self.tmp, "gross"))
        self.assertIsNone(I.cached(self.tmp, "html"))
        left = [p.name for p in (Path(self.tmp) / "icons").iterdir()] if (Path(self.tmp) / "icons").is_dir() else []
        self.assertEqual([n for n in left if n.endswith(".tmp")], [])      # keine Reste

    def test_errors_give_none(self):
        with mock.patch("wfa_http.download_file", side_effect=ApiError("weg", "net")):
            self.assertIsNone(I.fetch(self.tmp, "fehler", enabled=True))
        with mock.patch("wfa_http.http_json", side_effect=ApiError("weg", "net")):
            self.assertIsNone(I.item_icon(self.tmp, 5, enabled=True))
        with mock.patch("wfa_http.http_json", return_value={"icon": "../../etc"}):
            self.assertIsNone(I.item_icon(self.tmp, 6, enabled=True))
        with mock.patch("wfa_http.http_json", return_value=["kein", "dict"]):
            self.assertIsNone(I.item_icon(self.tmp, 7, enabled=True))
        self.assertIsNone(I.fetch(self.tmp, "../x", enabled=True))
        self.assertIsNone(I.item_icon(self.tmp, "abc", enabled=True))

    def test_item_name_cached(self):
        with mock.patch("wfa_http.http_json", return_value={"icon": "Inv_Helmet_01"}) as hj:
            self.assertEqual(I.item_icon_name(self.tmp, 42, True), "inv_helmet_01")
            self.assertIn("/tooltip/item/42", hj.call_args[0][0])
        with mock.patch("wfa_http.http_json") as hj:
            self.assertEqual(I.item_icon_name(self.tmp, 42, True), "inv_helmet_01")
            hj.assert_not_called()
        self.assertEqual(json.loads((Path(self.tmp) / "icons" / "items.json").read_text())["42"], "inv_helmet_01")

    def test_load_many(self):
        got = {}
        jobs = [(("slot", i), "item", 100 + i) for i in range(19)] + [(("crest",), "icon", "classicon_mage")]
        with mock.patch("wfa_http.http_json", side_effect=lambda url, **kw: {"icon": "inv_t_" + url.rsplit("/", 1)[1]}), \
             mock.patch("wfa_http.download_file", fake_download(PNG)):
            n = I.load_many(self.tmp, jobs, lambda k, p: got.__setitem__(k, p), enabled=True, workers=99)
        self.assertEqual((n, len(got)), (20, 20))


if __name__ == "__main__":
    unittest.main()

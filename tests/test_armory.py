"""Charakterbild aus dem Online-Arsenal: Seite lesen, Cache, Abrufregeln (ohne Netz)."""
import json
import time
import unittest
from pathlib import Path
from unittest import mock

import wfa_armory as R
from helpers import OfflineCase
from wfa_base import ApiError

URL = "https://worldofwarcraft.blizzard.com/de-de/forever/eu/armory/character/aria-sonnenwind"
IMG = "https://render.worldofwarcraft.com/forever-eu/character/1/2/3-"
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 30


def page(**over):
    c = {"avatar": {"url": IMG + "avatar.jpg"}, "lastUpdatedTimestamp": {"epoch": 1797799089000},
         "render": {"foreground": {"url": IMG + "main-raw.png"}, "background": {"url": "https://render.worldofwarcraft.com/bg/x.jpg"}},
         "gear": {"chest": {"id": 10264, "bonus_list": [12727], "enchantments": [
             {"enchantment_id": 8486, "enchantment_slot": {"type": "PERMANENT"}}]}, "foot": {"id": 5}, "head": None}}
    c.update(over)
    return "<html><script>var characterProfileInitialState = " + json.dumps({"character": c}) + ";\nvar x = 1;</script>"


class Parse(unittest.TestCase):
    def test_page(self):
        d = R.parse_page(page())
        self.assertEqual(d["figure"], IMG + "main-raw.png")
        self.assertEqual(d["updated"], 1797799089.0)
        self.assertEqual(d["gear"], {"10264": {"ench": 8486, "bonus": "12727"}, "5": {"ench": 0, "bonus": ""}})

    def test_only_blizzard_images(self):
        for bad in ("http://render.worldofwarcraft.com/a.png", "https://evil.example/a.png", "file:///etc/passwd",
                    "https://render.worldofwarcraft.com.evil.example/a.png", "https://render.worldofwarcraft.com/a.svg", 5):
            self.assertIsNone(R.parse_page(page(render={"foreground": {"url": bad}}))["figure"])

    def test_garbage(self):
        for t in ("", None, "<html>", "characterProfileInitialState = {kaputt", 'characterProfileInitialState = {"character": []}',
                  "characterProfileInitialState = 5"):
            self.assertIsNone(R.parse_page(t))
        self.assertEqual(R.parse_page(page(gear=[1], render=3, lastUpdatedTimestamp="x"))["gear"], {})


class Fetch(OfflineCase):
    def fetch(self, text=None, err=None, data=PNG, **kw):
        self.loads = []

        def dl(url, dest, limit=None, **_k):
            self.loads.append(url)
            Path(dest).write_bytes(data)
        with mock.patch("wfa_http.http_text", return_value=text, side_effect=err) as t, mock.patch("wfa_http.download_file", dl):
            look = R.fetch(self.tmp, URL, **kw)
        self.pages = t.call_count
        return look

    def test_download_then_cache(self):
        look = self.fetch(page())
        self.assertTrue(look.figure.is_file() and look.backdrop.is_file() and look.avatar.is_file())
        self.assertEqual(len(self.loads), 3)
        self.fetch(page())
        self.assertEqual((self.pages, self.loads), (0, []))
        self.assertEqual(R.cached(self.tmp, URL), look)
        self.fetch(page(), force=True)                    # gleicher Stand: Seite ja, Bilder nein
        self.assertEqual((self.pages, self.loads), (1, []))
        self.fetch(page(lastUpdatedTimestamp={"epoch": 1797799999000}), force=True)
        self.assertEqual(len(self.loads), 2)              # neuer Stand: Figur und Gesicht neu, Landschaft bleibt
        self.assertEqual([p.name for p in R._dir(self.tmp).iterdir() if p.name.startswith(".")], [])

    def test_unknown_character_is_not_asked_again_at_once(self):
        look = self.fetch(err=ApiError("500", "http", 500))
        self.assertIsNone(look.figure)
        self.fetch(page())
        self.assertEqual(self.pages, 0)

    def test_offline_keeps_old_state(self):
        self.assertIsNone(self.fetch(err=ApiError("weg", "net")))
        old = self.fetch(page())
        self.assertEqual(self.fetch(err=ApiError("500", "http", 500), force=True).figure, old.figure)

    def test_not_an_image(self):
        self.assertIsNone(self.fetch(page(), data=b"<html>").figure)

    def test_due(self):
        now = time.time()
        look = R.Look(updated=now - 9000, checked=now - 60)
        self.assertTrue(R.due(None))
        self.assertFalse(R.due(look, now))                # eben erst gefragt
        look.checked = now - 3600
        self.assertFalse(R.due(look, now - 9100))
        self.assertTrue(R.due(look, now))                 # seitdem gespielt
        look.checked = now - 13 * 3600
        self.assertTrue(R.due(look))


if __name__ == "__main__":
    unittest.main()

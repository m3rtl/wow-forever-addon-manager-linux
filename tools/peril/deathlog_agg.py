#!/usr/bin/env python3
"""Verdichtet die Deathlog-Datenbank (aaronma37/Deathlog, database/db_vanilla*.json) zu Zaehlern.

Die Rohdaten enthalten Charakternamen (als Schluessel). Sie bleiben ausserhalb des Repos; heraus kommen nur
Summen je (Gegner, Stufe, Klasse, Gebiet). Ein Pruefteil wird ueber einen Hash des Schluessels abgetrennt, damit
die Rangliste an Toden gemessen werden kann, die beim Bauen niemand gesehen hat.

Die Datenbank enthaelt viele Tode doppelt: einmal als "Name||Rest" und einmal mit an den Namen gehaengter Ziffer
und gleichem Rest. Sie zaehlen einmal, und die Zuordnung zum Pruefteil richtet sich nach dem Namen ohne Ziffer.

  python3 -I deathlog_agg.py ORDNER --dev dev.json [--test test.json] [--test-percent 30]
Ohne --test landet alles in --dev (fuer die ausgelieferten Tabellen nach der Auswertung).
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import re
from pathlib import Path


def is_test(key: str, percent: int) -> bool:
    return int.from_bytes(hashlib.sha256(key.encode("utf-8", "surrogatepass")).digest()[:4], "big") % 100 < percent


_SUFFIX = re.compile(r"[0-9][0-9-]*$")


def canonical(key: str) -> str:
    """Schluessel ohne die angehaengte Ziffer; Schluessel ohne "||" bleiben, wie sie sind."""
    name, sep, rest = key.partition("||")
    return _SUFFIX.sub("", name) + sep + rest if sep else key


def aggregate(files, percent: int = 0):
    """-> (dev, test) als Counter {(Gegner, Stufe, Klasse, Gebiet): Tode}. Umwelt/unbekannt (source<=0) faellt weg."""
    dev, test = collections.Counter(), collections.Counter()
    seen = set()
    for f in files:
        data = json.loads(Path(f).read_text("utf-8"))
        for key, rec in data.items():
            try:
                k = (int(rec["source_id"]), int(rec["level"]), int(rec["class_id"]), int(rec.get("map_id") or 0))
            except (KeyError, TypeError, ValueError):
                continue
            if k[0] <= 0 or not 1 <= k[1] <= 60:
                continue
            death = canonical(key)
            if "||" in key:
                same = (death, k, str(rec.get("map_pos")))
                if same in seen:
                    continue
                seen.add(same)
            (test if percent and is_test(death, percent) else dev)[k] += 1
    return dev, test


def save(counter, path):
    Path(path).write_text(json.dumps([[*k, n] for k, n in sorted(counter.items())], separators=(",", ":")), "utf-8")


def load(path) -> collections.Counter:
    return collections.Counter({tuple(r[:4]): r[4] for r in json.loads(Path(path).read_text("utf-8"))})


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    ap.add_argument("--dev", required=True)
    ap.add_argument("--test")
    ap.add_argument("--test-percent", type=int, default=30)
    a = ap.parse_args(argv)
    files = sorted(Path(a.folder).glob("db_vanilla*.json"))
    if not files:
        ap.error("keine db_vanilla*.json in " + a.folder)
    dev, test = aggregate(files, a.test_percent if a.test else 0)
    save(dev, a.dev)
    print("dev:", sum(dev.values()), "Tode")
    if a.test:
        save(test, a.test)
        print("test:", sum(test.values()), "Tode")


if __name__ == "__main__":
    main()

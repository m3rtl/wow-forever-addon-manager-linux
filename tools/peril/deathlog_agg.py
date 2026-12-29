#!/usr/bin/env python3
"""Verdichtet die Deathlog-Datenbank (aaronma37/Deathlog, database/db_vanilla*.json) zu Zaehlern.

Die Rohdaten enthalten Charakternamen (als Schluessel). Sie bleiben ausserhalb des Repos; heraus kommen nur
Summen je (Gegner, Stufe, Klasse, Gebiet). Ein Pruefteil wird ueber einen Hash des Schluessels abgetrennt, damit
die Rangliste an Toden gemessen werden kann, die beim Bauen niemand gesehen hat.

Die Datenbank enthaelt viele Tode mehrfach. Ein Schluessel ist "Name|Gilde|Stufe|Gegner|Klasse|Karte|Instanz";
dieselbe Person steht einmal gildenlos als "Name + Zusatz + Ziffern" da und einmal unter ihrem Namen. Datensaetze mit
gleicher Position und gleichen Feldern hinter der Gilde zaehlen einmal, wenn der Name (ohne angehaengte Ziffern)
gleich ist oder der gildenlose Name mit dem anderen beginnt. Unverwandte Namen bleiben getrennte Tode. Jeder so
gefundene Tod liegt als Ganzes im Entwicklungs- oder im Pruefteil.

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


def merge_names(records):
    """records: Liste (Name, Gilde) mit gleicher Position und gleichen Feldern. -> Liste von Indexgruppen je Tod."""
    names = [(_SUFFIX.sub("", name), guild) for name, guild in records]
    root = list(range(len(names)))

    def find(i):
        while root[i] != i:
            root[i] = i = root[root[i]]
        return i

    for i, (a, guild) in enumerate(names):
        for j, (b, _g) in enumerate(names):
            if i != j and (a == b or (not guild and b and a.startswith(b))):
                root[find(i)] = find(j)
    out = collections.defaultdict(list)
    for i in range(len(names)):
        out[find(i)].append(i)
    return list(out.values())


def aggregate(files, percent: int = 0, stats=None):
    """-> (dev, test) als Counter {(Gegner, Stufe, Klasse, Gebiet): Tode}. Umwelt/unbekannt (source<=0) faellt weg.
    stats (dict) bekommt "records" und "unrelated" (getrennt gelassene Tode mit gleichen Feldern)."""
    groups = collections.defaultdict(list)
    records = 0
    for f in files:
        data = json.loads(Path(f).read_text("utf-8"))
        for key, rec in data.items():
            try:
                k = (int(rec["source_id"]), int(rec["level"]), int(rec["class_id"]), int(rec.get("map_id") or 0))
            except (KeyError, TypeError, ValueError):
                continue
            if k[0] <= 0 or not 1 <= k[1] <= 60:
                continue
            records += 1
            parts = key.split("|")
            if len(parts) < 3:          # ohne diese Felder ist kein Doppel erkennbar
                groups[(k, key)].append((key, ""))
                continue
            groups[(k, str(rec.get("map_pos")), "|".join(parts[2:]))].append((parts[0], parts[1]))
    dev, test = collections.Counter(), collections.Counter()
    unrelated = 0
    for group, members in groups.items():
        deaths = merge_names(members)
        unrelated += len(deaths) - 1
        for death in deaths:
            name = min((_SUFFIX.sub("", members[i][0]) for i in death), key=lambda n: (len(n), n))
            mark = "|".join((name, *map(str, group[1:])))
            (test if percent and is_test(mark, percent) else dev)[group[0]] += 1
    if stats is not None:
        stats.update(records=records, unrelated=unrelated)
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
    stats = {}
    dev, test = aggregate(files, a.test_percent if a.test else 0, stats)
    print("Datensaetze:", stats["records"], "getrennt gelassen (gleiche Felder, unverwandte Namen):", stats["unrelated"])
    save(dev, a.dev)
    print("dev:", sum(dev.values()), "Tode")
    if a.test:
        save(test, a.test)
        print("test:", sum(test.values()), "Tode")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Misst die Rangliste an beiseitegelegten Todesfaellen.

Je Charakterstufe und Klasse warnt die Vergleichsregel (Elite oder mindestens 3 Stufen hoeher) vor N Gegnern aus
dem Vorrat der erreichbaren Gegner; das Modell darf ebenso viele nennen (die N hoechsten Werte). Gezaehlt wird,
welcher Anteil der Pruef-Tode von einem genannten Gegner stammt.

  python3 tools/peril/evaluate.py ORDNER_MIT_TABELLEN test.json
Die Todeszahlen in den Tabellen duerfen nicht aus dem Pruefteil stammen (gen.py mit dev.json).
"""
from __future__ import annotations

import collections
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent.parent))
import deathlog_agg  # noqa: E402
import wfa_peril  # noqa: E402

ELITE = (1, 2, 3)


def rule_brief(row, level):
    return row[8] in ELITE or row[1] - level >= 3


def rule_perilwatch(row, level):
    """Wie in PerilWatch 9292e5a: Elite ab zwei Stufen darunter, sonst ab drei Stufen darueber (nur "high")."""
    return (row[8] in ELITE and row[1] - level >= -2) or row[1] - level >= 3


def evaluate(data, deaths, rule, below=5, above=8):
    """-> (Anteile je Verfahren, Tode gesamt, mittlere Warnzahl je Stufe und Klasse)"""
    per = collections.defaultdict(collections.Counter)
    for (src, level, cls, _area), n in deaths.items():
        if cls in wfa_peril.CLASSES:
            per[(level, cls)][src] += n
    hits = collections.Counter()
    total = warned = 0
    for (level, cls), killers in per.items():
        pool = [(cid, r) for cid, r in data["mobs"].items() if r[0] <= level + above and r[1] >= level - below]
        base = {cid for cid, r in pool if rule(r, level)}
        n = len(base)
        p = wfa_peril.player(data, {"class": cls, "level": level})
        res = {cid: wfa_peril.assess(p, [wfa_peril.mob(data, r)]) for cid, r in pool}
        ranks = {
            "Vergleichsregel": base,
            "Modell (mit Todeszahlen)": _top(res, n, lambda c: res[c]["rank"]),
            "Modell (nur Kampfwerte)": _top(res, n, lambda c: res[c]["ratio"]),
            "nur Todeszahlen": _top(res, n, lambda c: data["mobs"][c][13]),
            "Tode auf der Stufe": _top(res, n, lambda c: (wfa_peril.deaths_at(data, c, level), res[c]["level"],
                                                          res[c]["rank"])),
        }
        count = sum(killers.values())
        total += count
        warned += n * count
        for name, chosen in ranks.items():
            hits[name] += sum(k for src, k in killers.items() if src in chosen)
    return {k: v / total for k, v in hits.items()}, total, warned / total


def _top(res, n, key):
    def order(c):
        k = key(c)
        return tuple(-x for x in k) if isinstance(k, tuple) else (-k,)

    return set(sorted(res, key=lambda c: (*order(c), c))[:n])


def main(argv=None):
    folder, test = (argv or sys.argv[1:])[:2]
    data = wfa_peril.load_data(folder)
    deaths = deathlog_agg.load(test)
    for label, rule in (("Elite oder >=3 Stufen", rule_brief), ("PerilWatch-Regel", rule_perilwatch)):
        shares, total, warned = evaluate(data, deaths, rule)
        print("%s: %d Tode, im Mittel %.0f Gegner je Warnliste" % (label, total, warned))
        for name, share in shares.items():
            print("  %-28s %5.1f %%" % (name, share * 100))


if __name__ == "__main__":
    main()

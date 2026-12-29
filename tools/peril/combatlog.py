#!/usr/bin/env python3
"""Prueft die Schaetzung an eigenen Kampflogs (im Spiel /combatlog, am besten mit erweitertem Kampflog).

Je Kampf (alle NPCs, mit denen sich der eigene Charakter ueberlappend schlaegt) werden Dauer, erlittener Schaden
und Tod aus dem Log mit dem Modell verglichen. Alles bleibt lokal; Namen werden nicht ausgegeben.

  python3 tools/peril/combatlog.py WoWCombatLog.txt --character magier:23
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import wfa_peril  # noqa: E402

MINE, PLAYER = 0x1, 0x400
IDLE = 10.0          # so lange ohne Treffer gilt ein Kampf als beendet
_TIME = re.compile(r"^\d+/\d+(?:/\d+)? (\d+):(\d+):(\d+(?:\.\d+)?)(?:[-+]\d+)?\s\s(.*)$")
_FLOAT = re.compile(r"^-?\d+\.\d+$")


def parse_line(line):
    """-> (Sekunden seit Mitternacht, Felder) oder None."""
    m = _TIME.match(line.rstrip("\r\n"))
    if not m:
        return None
    fields = next(csv.reader([m.group(4)]))
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)), fields


def amount_of(fields):
    """Schaden einer *_DAMAGE-Zeile, mit und ohne erweiterte Angaben."""
    start = 9 if fields[0].startswith("SWING") else 12
    # erweiterte Angaben enden mit ... x, y, Karte, Blickrichtung, Stufe; danach kommt der Schaden
    floats = [i for i in range(start, len(fields)) if _FLOAT.match(fields[i])]
    i = floats[-1] + 2 if floats else start
    try:
        return int(float(fields[i]))
    except (IndexError, ValueError):
        return 0


def npc_id(guid):
    part = guid.split("-")
    return int(part[5]) if part[0] in ("Creature", "Vehicle") and len(part) > 5 and part[5].isdigit() else None


def fights(lines):
    """-> Liste {seconds, taken, died, mobs: {guid: Kennung}} fuer den eigenen Charakter."""
    out, cur, me, now_base, prev = [], None, None, 0.0, None

    def close():
        nonlocal cur
        if cur and cur["mobs"]:
            out.append({"seconds": cur["last"] - cur["start"], "taken": cur["taken"], "died": cur["died"],
                        "mobs": cur["mobs"]})
        cur = None

    for line in lines:
        parsed = parse_line(line)
        if not parsed:
            continue
        t, f = parsed
        if prev is not None and t < prev - 43200:
            now_base += 86400          # Mitternacht
        prev = t
        t += now_base
        if cur and t - cur["last"] > IDLE:
            close()
        event = f[0]
        if len(f) < 9:
            continue
        src, dst = f[1], f[5]
        try:
            src_flags, dst_flags = int(f[3], 16), int(f[7], 16)
        except ValueError:
            continue
        if src_flags & MINE and src_flags & PLAYER:
            me = src
        if dst_flags & MINE and dst_flags & PLAYER:
            me = dst
        if event == "UNIT_DIED" and cur:
            if dst == me:
                cur["died"], cur["last"] = True, t
                close()
            elif dst in cur["alive"]:
                cur["alive"].discard(dst)
                cur["last"] = t
                if not cur["alive"]:
                    close()
            continue
        if not event.endswith("_DAMAGE") or event.startswith("ENVIRONMENTAL") or me not in (src, dst):
            continue
        other = dst if src == me else src
        cid = npc_id(other)
        if cid is None:
            continue
        if cur is None:
            cur = {"start": t, "last": t, "taken": 0, "died": False, "mobs": {}, "alive": set()}
        if other not in cur["mobs"]:
            cur["mobs"][other] = cid
            cur["alive"].add(other)
        cur["last"] = t
        if dst == me:
            cur["taken"] += amount_of(f)
    close()
    return out


def compare(data, stats, found):
    """-> (Zeilen je bekanntem Kampf, Zusammenfassung)"""
    p = wfa_peril.player(data, stats)
    rows = []
    for f in found:
        if not all(c in data["mobs"] for c in f["mobs"].values()):
            continue
        res = wfa_peril.assess(p, [wfa_peril.mob(data, data["mobs"][c]) for c in f["mobs"].values()])
        rows.append({"predicted_seconds": res["seconds"], "seconds": f["seconds"], "predicted_taken": res["damage"],
                     "taken": f["taken"], "level": res["level"], "died": f["died"]})

    def error(a, b):
        vals = [abs(r[a] - r[b]) / r[b] for r in rows if r[b] > 0 and not r["died"]]
        return sum(vals) / len(vals) if vals else None

    levels = {lv: (sum(r["died"] for r in rows if r["level"] == lv), sum(r["level"] == lv for r in rows))
              for lv in (1, 2, 3, 4)}
    return rows, {"fights": len(found), "known": len(rows), "seconds_error": error("predicted_seconds", "seconds"),
                  "taken_error": error("predicted_taken", "taken"), "levels": levels}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--character", required=True, help="Klasse:Stufe, z. B. magier:23")
    a = ap.parse_args(argv)
    data = wfa_peril.load_data()
    found = []
    for path in a.logs:
        with open(path, encoding="utf-8", errors="replace") as f:
            found += fights(f)
    _rows, s = compare(data, wfa_peril.parse_character(a.character), found)
    pct = lambda v: "-" if v is None else "%.0f %%" % (v * 100)  # noqa: E731
    print("Kaempfe: %d, davon mit bekannten Gegnern: %d" % (s["fights"], s["known"]))
    print("mittlere Abweichung Kampfdauer: %s, erlittener Schaden: %s" % (
        pct(s["seconds_error"]), pct(s["taken_error"])))
    for lv, (dead, total) in s["levels"].items():
        print("  Stufe %d (%s): %d von %d Kaempfen toedlich" % (lv, wfa_peril.level_word(lv), dead, total))


if __name__ == "__main__":
    main()

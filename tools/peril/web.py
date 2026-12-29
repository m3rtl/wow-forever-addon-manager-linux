#!/usr/bin/env python3
"""Erzeugt docs/peril/index.html: eine eigenstaendige Seite (de/en) mit Gefahrenlisten je Klasse und Stufe,
ohne externe Dateien und ohne Tracking. Die Daten stammen aus den Tabellen des Addons (GPL-3.0).

  python3 tools/peril/web.py [--addon addons/ForeverPeril] [--out docs/peril/index.html]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import wfa_peril  # noqa: E402

TOP = 25


def payload(data) -> dict:
    mobs, lists, by_danger, zones = {}, {}, {}, {}
    for cls in wfa_peril.CLASSES:
        lists[cls], by_danger[cls], zones[cls] = [], [], []
        for level in range(1, 61):
            stats = {"class": cls, "level": level}
            for target, sort in ((lists, "deaths"), (by_danger, "danger")):
                rows = wfa_peril.danger_list(data, stats, limit=TOP, sort=sort)
                for r in rows:
                    row = data["mobs"][r["id"]]
                    mobs[r["id"]] = [r["name"], r["lo"], r["hi"], r["rank"], r["deaths"], row[12]]
                target[cls].append([[r["id"], r["level"], r["deaths_here"]] for r in rows])
            zones[cls].append([[z["area"], z["lo"], z["hi"], round(z["risky"] * 100), z["elites"], z["elites_risky"]]
                               for z in wfa_peril.zone_list(data, stats)])
    return {"many": wfa_peril.MANY_DEATHS, "mobs": mobs, "lists": lists, "byDanger": by_danger, "zones": zones,
            "zoneNames": {a: list(n) for a, n in wfa_peril.ZONES.items()}}


PAGE = """<!DOCTYPE html>
<!-- Forever Peril: erzeugt von tools/peril/web.py. Lizenz GPL-3.0-or-later (siehe LICENSE).
     Daten: cmangos/classic-db und aaronma37/Deathlog (beide GPL-3.0). -->
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Forever Peril</title>
<style>
:root{color-scheme:light dark}
body{font:16px/1.5 system-ui,sans-serif;max-width:60rem;margin:0 auto;padding:1rem}
header{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;flex-wrap:wrap}
label{margin-right:1rem}
select,input,button{font:inherit}
.scroll{overflow-x:auto}
table{border-collapse:collapse;width:100%}
th,td:nth-child(-n+2){white-space:nowrap}
th,td{text-align:left;padding:.25rem .5rem;border-bottom:1px solid #8884;vertical-align:top}
.l1{color:#2e8b2e}.l2{color:#b08800}.l3{color:#e06000}.l4{color:#d22;font-weight:600}
small{opacity:.75}
</style>
</head>
<body>
<header><h1>Forever Peril</h1><button id="lang" type="button"></button></header>
<p data-t="intro"></p>
<p><label><span data-t="klass"></span> <select id="cls"></select></label>
<label><span data-t="level"></span> <input id="lvl" type="number" min="1" max="60" value="10"></label>
<label><span data-t="order"></span> <select id="order"></select></label></p>
<h2 data-t="mobs"></h2>
<p><small data-t="deathsNote"></small></p>
<div class="scroll"><table id="mobs"></table></div>
<h2 data-t="zones"></h2>
<div class="scroll"><table id="zones"></table></div>
<h2 data-t="about"></h2>
<p data-t="honest"></p>
<p data-t="addon"></p>
<p><small data-t="sources"></small></p>
<noscript><p>Diese Seite braucht JavaScript. / This page needs JavaScript.</p></noscript>
<script>
"use strict";
const D = /*DATA*/;
const T = {
 de: {intro:"Wie gefährlich sind die Gegner auf deiner Stufe in WoW: Forever? Die Liste rechnet mit Durchschnittswerten für Klasse und Stufe, allein und bei vollem Leben.",
  klass:"Klasse", level:"Stufe", order:"Sortierung", orders:["Aufgezeichnete Tode","Gefahrenstufe"], died:"Tode auf der Stufe",
  deathsNote:"Tode: rund so viele aufgezeichnete Tode von Charakteren dieser Stufe (alle Klassen) an dem Gegner (Classic-Hardcore-Aufzeichnungen, Deathlog). Häufig getroffene Gegner stehen deshalb weiter oben, auch wenn der einzelne Kampf leichter ist.",
  elites:"Elite-Gegner", ofWhich:(n,m)=>n+", davon gefährlich: "+m, mobs:"Gegner, auf die du achten solltest", zones:"Gebiete", about:"Gut zu wissen",
  honest:"Das sind Schätzungen, keine Wahrscheinlichkeiten. Die Werte stammen aus Classic; Forever kann abweichen, neue Gegner fehlen. An echten Kampflogs ist die Einschätzung noch nicht geprüft.",
  addon:"Das kostenlose Addon „Forever Peril“ rechnet im Spiel mit deinen eigenen Werten. Du bekommst es mit dem Forever Addon-Manager.",
  sources:"Daten: cmangos/classic-db und aaronma37/Deathlog (GPL-3.0, nur Summen). Diese Seite steht unter der GPL-3.0. Sie lädt nichts nach und speichert nichts. World of Warcraft ist eine Marke von Blizzard Entertainment; diese Seite gehört nicht zu Blizzard.",
  risk:"Gefahr", enemy:"Gegner", why:"Warum", zone:"Gebiet", mlv:"Gegnerstufen", risky:"Gefährliche normale Gegner",
  words:["gering","mittel","hoch","tödlich"], elite:"Elite", higher:n=>n+" Stufen über dir", deaths:n=>"insgesamt rund "+n+" aufgezeichnete Tode",
  flags:["betäubt","Furcht","setzt außer Gefecht","verlangsamt","bringt zum Schweigen","heilt sich","ruft Verstärkung","holt Hilfe","Wut","Schadenszauber","Gift oder Blutung","übernimmt dich","Fähigkeiten unbekannt","Stufe in den Daten unsicher"],
  classes:{1:"Krieger",2:"Paladin",3:"Jäger",4:"Schurke",5:"Priester",7:"Schamane",8:"Magier",9:"Hexenmeister",11:"Druide"}, other:"English", z:0},
 en: {intro:"How dangerous are the enemies at your level in WoW: Forever? The list uses average values for class and level, solo and at full health.",
  klass:"Class", level:"Level", order:"Sort by", orders:["Recorded deaths","Danger level"], died:"Deaths at this level",
  deathsNote:"Deaths: about this many recorded deaths of characters of this level (all classes) to the enemy (Classic Hardcore records, Deathlog). Enemies that players meet often therefore rank higher, even if the single fight is easier.",
  elites:"Elite enemies", ofWhich:(n,m)=>n+", dangerous: "+m, mobs:"Enemies to watch out for", zones:"Zones", about:"Good to know",
  honest:"These are estimates, not probabilities. The values come from Classic; Forever may differ and new enemies are missing. The rating has not been checked against real combat logs.",
  addon:"The free “Forever Peril” addon calculates in game with your own values. It comes with the Forever Addon Manager.",
  sources:"Data: cmangos/classic-db and aaronma37/Deathlog (GPL-3.0, sums only). This page is licensed under GPL-3.0. It loads nothing and stores nothing. World of Warcraft is a trademark of Blizzard Entertainment; this page is not affiliated with Blizzard.",
  risk:"Risk", enemy:"Enemy", why:"Why", zone:"Zone", mlv:"Enemy levels", risky:"Dangerous normal enemies",
  words:["low","medium","high","deadly"], elite:"elite", higher:n=>n+" levels above you", deaths:n=>"about "+n+" recorded deaths in total",
  flags:["stuns","fear","disables you","slows","silences","heals itself","calls reinforcements","runs for help","enrage","damage spells","poison or bleed","takes control of you","abilities unknown","level in the data is doubtful"],
  classes:{1:"Warrior",2:"Paladin",3:"Hunter",4:"Rogue",5:"Priest",7:"Shaman",8:"Mage",9:"Warlock",11:"Druid"}, other:"Deutsch", z:1}
};
let lang = (navigator.language || "de").startsWith("de") ? "de" : "en";
const $ = id => document.getElementById(id);
function row(table, cells, head, cls) {
  const tr = table.insertRow();
  for (let i = 0; i < cells.length; i++) {
    const c = document.createElement(head ? "th" : "td");
    c.textContent = cells[i];
    if (cls && i === 0) c.className = cls;
    tr.appendChild(c);
  }
}
const range = (a, b) => a === b ? String(a) : a + "–" + b;
function show() {
  const t = T[lang], cls = $("cls").value;
  const level = Math.min(60, Math.max(1, parseInt($("lvl").value, 10) || 1));
  const mobs = $("mobs"), zones = $("zones");
  mobs.textContent = ""; zones.textContent = "";
  row(mobs, [t.risk, t.level, t.enemy, t.died, t.why], true);
  const lists = $("order").value === "danger" ? D.byDanger : D.lists;
  for (const [id, danger, died] of lists[cls][level - 1]) {
    const [name, lo, hi, rank, deaths, flags] = D.mobs[id];
    const why = [];
    if (rank === 1 || rank === 2) why.push(t.elite);
    if (hi - level >= 3 && !(flags & 8192)) why.push(t.higher(hi - level));
    if (deaths >= D.many) why.push(t.deaths(deaths));
    t.flags.forEach((f, i) => { if (flags & (1 << i)) why.push(f); });
    row(mobs, [t.words[danger - 1], range(lo, hi) + (flags & 8192 ? "?" : ""), name, died, why.join(", ")], false, "l" + danger);
  }
  row(zones, [t.zone, t.mlv, t.risky, t.elites], true);
  for (const [area, lo, hi, risky, elites, bad] of D.zones[cls][level - 1])
    row(zones, [D.zoneNames[area][t.z], range(lo, hi), risky + " %", elites ? t.ofWhich(elites, bad) : "–"]);
}
function words() {
  const t = T[lang];
  document.documentElement.lang = lang;
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = t[el.dataset.t];
  $("lang").textContent = t.other;
  const keep = $("cls").value || "1";
  $("cls").textContent = "";
  for (const [k, v] of Object.entries(t.classes)) $("cls").add(new Option(v, k));
  $("cls").value = keep;
  const order = $("order").value || "deaths";
  $("order").textContent = "";
  ["deaths", "danger"].forEach((v, i) => $("order").add(new Option(t.orders[i], v)));
  $("order").value = order;
  show();
}
$("lang").addEventListener("click", () => { lang = lang === "de" ? "en" : "de"; words(); });
$("cls").addEventListener("change", show);
$("lvl").addEventListener("input", show);
$("order").addEventListener("change", show);
words();
</script>
</body>
</html>
"""


def render(data) -> str:
    blob = json.dumps(payload(data), separators=(",", ":"), ensure_ascii=False).replace("</", "<\\/")
    return PAGE.replace("/*DATA*/", blob)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--addon", default=str(ROOT / "addons" / "ForeverPeril"))
    ap.add_argument("--out", default=str(ROOT / "docs" / "peril" / "index.html"))
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(wfa_peril.load_data(a.addon)), "utf-8", newline="\n")
    (out.parent / "LICENSE").write_bytes((Path(a.addon) / "LICENSE").read_bytes())
    print(out, out.stat().st_size, "Bytes")


if __name__ == "__main__":
    main()

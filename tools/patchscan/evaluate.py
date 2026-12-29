#!/usr/bin/env python3
"""Spielt vergangene Patches nach: Vorhersage von wfa_patchscan auf dem Addon-Stand VOR dem Patch gegen das, was die
Autoren danach wirklich geaendert haben.

Die Vergleichsgrundlage entsteht unabhaengig vom Pruefer mit einfacher Textsuche:
  "weg"      = Name steht im alten Blizzard-Code bzw. in dessen Dokumentation und im neuen nicht mehr
               (im neuen Stand zaehlen Uebergangsdateien "Deprecated" nicht; nie zaehlen Ordner anderer Spielzweige
               und lokale Funktionen),
  "Bruch"    = (Addon, Name): Name ist weg, das Addon benutzte ihn vorher, und der Autor hat danach weniger
               Aufrufe davon oder hat ihn abgesichert.
Ein "Bruch" schliesst damit Namen ein, die nur noch ueber eine Uebergangsdatei laufen (getrennt ausgewiesen).
Messbar sind damit nur verschwundene Namen und Ereignisse, keine Einschraenkungen oder geaenderten Parameter.

Aufruf: evaluate.py ARBEITSORDNER fetch|dev|test   (test erst am Ende, einmal)
"""
import collections
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent.parent), str(HERE)]
import wfa_patchapi as api          # noqa: E402
import wfa_patchscan as ps          # noqa: E402
from gitsource import GitSource, fetch_missing     # noqa: E402

SPLIT = json.loads((HERE / "split.json").read_text("utf-8"))
RETAIL = frozenset({"mainline", "standard"})
SUFFIXES = ("_Mainline", "-Mainline")
BLIZZ = "https://github.com/Gethe/wow-ui-source.git"
BEFORE, AFTER = 90, 60      # Tage vor bzw. nach dem Patch


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True, text=True,
                          errors="replace").stdout


def patch_commits(repo, branch, old, new):
    """-> (letzter Stand der alten Version, erster Stand der neuen, Datum der neuen)"""
    rows = [ln.split("\t") for ln in git(repo, "log", f"origin/{branch}", "--format=%H\t%cI\t%s").splitlines()]
    olds = [r for r in rows if r[2].startswith(old + " (")]
    news = [r for r in rows if r[2].startswith(new + " (")]
    return olds[0][0], news[-1][0], datetime.fromisoformat(news[-1][1])


def diff_for(work, src, patch):
    path = work / f"diff-{patch}.json"
    if not path.is_file():
        old, new, _date = patch_commits(src.repo, *SPLIT["patches"][patch])
        src.fetch(old, new)
        d = api.build_diff(src, old, new, game_types=RETAIL)
        path.write_text(json.dumps(d), "utf-8")
    return json.loads(path.read_text("utf-8"))


# ---------------------------------------------------------------- Addon-Staende

def checkout(work, name, date, label):
    repo = work / "repos" / name.replace("/", "_")
    if not repo.is_dir():
        repo.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout",
                        f"https://github.com/{name}.git", str(repo)], check=True, capture_output=True)
    commit = git(repo, "rev-list", "-1", f"--before={date.isoformat()}", "origin/HEAD").strip()
    if not commit:
        return None
    dest = work / "snap" / name.replace("/", "_") / label
    if not dest.is_dir():
        rows = [r.split("\t", 1) for r in git(repo, "ls-tree", "-r", "-z", commit).split("\0") if r]
        rows = [(m.split()[2], p) for m, p in rows if m.split()[1] == "blob"
                and p.lower().endswith((".lua", ".xml", ".toc"))]
        fetch_missing(repo, {sha for sha, _p in rows}, [commit])
        files = [p for _sha, p in rows]
        dest.mkdir(parents=True)
        subprocess.run(["git", "-C", str(repo), "--work-tree", str(dest), "checkout", "-q", commit,
                        "--pathspec-from-file=-", "--pathspec-file-nul"], input="\0".join(files), text=True,
                       check=True, capture_output=True)
    return dest


def addon_folders(snap, repo_name):
    """Addon-Ordner eines Repos: jeder Ordner bis Tiefe 2 mit einer TOC, unter dem Namen der TOC verlinkt
    (so wie der Paketierer die Ordner im Spiel anlegt)."""
    out = []
    links = snap.parent / (snap.name + "-ln")
    for d in [snap, *sorted(snap.glob("*/")), *sorted(snap.glob("*/*/"))]:
        tocs = sorted((p.stem for p in d.glob("*.toc")), key=len)
        if not tocs or any(part.lower() in ("libs", "lib", "externals") for part in d.relative_to(snap).parts):
            continue
        stem = re.sub(r"[-_](Mainline|Classic|Vanilla|Mists|Cata|Wrath|TBC|BCC|Forever)$", "", tocs[0])
        link = links / stem
        if not link.exists():
            links.mkdir(exist_ok=True)
            link.symlink_to(d, target_is_directory=True)
        if link not in out:
            out.append(link)
    return out


def scan_snapshot(snap, repo_name, diff):
    findings = []
    for folder in addon_folders(snap, repo_name):
        findings += ps.scan_addon(folder, diff, RETAIL, SUFFIXES).findings
    return findings


# ---------------------------------------------------------------- Vergleichsgrundlage (einfache Textsuche)

_DOTTED = re.compile(r"(?<![\w.:])C_\w+\.\w+")
_BARE = re.compile(r"(?<![\w.:])[A-Za-z_]\w{3,}")
_CALLED = re.compile(r"(?<![\w.:])(C_\w+\.\w+|[A-Z]\w{3,})[ \t]*\(")
_DEFINED = re.compile(r"(?:\bfunction\s+|\blocal\s+(?:function\s+)?)([A-Za-z_][\w.]*)|^[ \t]*(?:_G\.)?([A-Za-z_][\w.]*)\s*=", re.M)
_EVENT = re.compile(r"[\"']([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)[\"']")


_OTHER = re.compile(r"/(Classic|Cata|Mists|Vanilla|Wrath|TBC|WoWLabs)/")       # laedt das aktuelle Spiel nicht
_LOCAL_FUNC = re.compile(r"\blocal\s+function\s+[\w.]+")


def blizzard_names(work, src, ref, tag, fallbacks):
    """fallbacks: Uebergangsdateien mitzaehlen (im alten Stand aufrufbar, im neuen zaehlen sie als weg)."""
    path = work / f"names-{tag}.json"
    if path.is_file():
        data = json.loads(path.read_text("utf-8"))
        return set(data["names"]), set(data["events"])
    names, events = set(), set()
    for p in src.tree(ref):
        if not api._is_code(p) or ("deprecat" in p.lower() and not fallbacks) or _OTHER.search(p):
            continue
        text = src.read(ref, p)
        if p.startswith(api.DOCS):
            ns = re.search(r'Namespace = "(\w+)"', text)
            for m in re.finditer(r'Name = "(\w+)",\s*\n\s*Type = "Function"', text):
                names.add(f"{ns[1]}.{m[1]}" if ns else m[1])
            events.update(re.findall(r'LiteralName = "(\w+)"', text))
            continue
        text = _LOCAL_FUNC.sub("", api.strip_comments(text))
        names.update(_DOTTED.findall(text))
        names.update(_BARE.findall(text))
    path.write_text(json.dumps({"names": sorted(names), "events": sorted(events)}), "utf-8")
    return names, events


def usage(snap):
    """-> (Aufrufe je Name, Zeilen je Name, selbst definierte Namen, Ereignis-Zeichenketten)"""
    calls, lines, defined, events = collections.Counter(), collections.defaultdict(set), set(), collections.Counter()
    for p in snap.rglob("*.lua"):
        text = api.strip_comments(p.read_text("utf-8", "replace"))
        for a, b in _DEFINED.findall(text):
            defined.add(a or b)
        events.update(_EVENT.findall(text))
        for line in text.splitlines():
            found = _CALLED.findall(line)
            calls.update(found)
            for n in set(found) | set(_DOTTED.findall(line)) | set(_BARE.findall(line)):
                lines[n].add(line.strip())
    return calls, lines, defined, events


def truth(before, after, old, new):
    (bc, bl, bd, be), (ac, al, _ad, ae) = before, after
    gone = old[0] - new[0]
    out = {}
    for n in bc:
        if n not in gone or n in bd:
            continue
        fresh = al.get(n, set()) - bl.get(n, set())
        guarded = any(re.search(r"\b(if|or|and)\b", ln) for ln in fresh)
        out[n] = ac[n] < bc[n] or guarded
    for n in be:
        if n in old[1] - new[1]:
            out[n] = ae[n] < be[n]
    return out      # Name -> Autor hat reagiert


# ---------------------------------------------------------------- Auswertung

def cell(work, src, patches, repos):
    total = collections.Counter()
    misses, false = collections.Counter(), collections.Counter()
    for patch in patches:
        old, new, date = patch_commits(src.repo, *SPLIT["patches"][patch])
        diff = diff_for(work, src, patch)
        onames = blizzard_names(work, src, old, patch + "-alt3", True)
        nnames = blizzard_names(work, src, new, patch + "-neu3", False)
        callable_new = blizzard_names(work, src, new, patch + "-neu-alles", True)
        for repo in repos:
            try:
                b = checkout(work, repo, date - timedelta(days=BEFORE), patch + "-vor")
                a = checkout(work, repo, date + timedelta(days=AFTER), patch + "-nach")
            except subprocess.CalledProcessError as e:
                print("  uebersprungen:", repo, str(e.stderr)[-200:], file=sys.stderr)
                continue
            if not b or not a:
                continue
            t0 = time.time()
            findings = scan_snapshot(b, repo, diff)
            total["sekunden"] += time.time() - t0
            total["addons"] += 1
            tr = truth(usage(b), usage(a), onames, nnames)
            warn = {s: {f.name for f in findings if f.state == s} for s in (ps.BROKEN, ps.RISK)}
            warn[ps.RISK] -= warn[ps.BROKEN]
            warned = warn[ps.BROKEN] | warn[ps.RISK]

            def covers(names, n):
                return n in names or n.split(".")[0] in names

            acted = {n for n, v in tr.items() if v}
            total["brueche"] += len(acted)
            hard = {n for n in acted if n not in callable_new[0] and n not in callable_new[1]}
            total["hart"] += len(hard)
            total["hart_gefunden"] += sum(covers(warned, n) for n in hard)
            for n in acted:
                if covers(warn[ps.BROKEN], n):
                    total["gefunden_bricht"] += 1
                if covers(warned | {f.name for f in findings if f.state == ps.NOTE}, n):
                    total["gefunden_hinweis"] += 1
                if covers(warned, n):
                    total["gefunden"] += 1
                else:
                    misses[n] += 1
            for state, key in ((ps.BROKEN, "bricht"), (ps.RISK, "gefaehrdet")):
                for n in warn[state]:
                    match = [x for x in tr if x == n or x.split(".")[0] == n]
                    total[key] += 1
                    if any(tr[x] for x in match):
                        total[key + "_autor"] += 1
                    if match or n in onames[0] - nnames[0] or n in onames[1] - nnames[1]:
                        total[key + "_weg"] += 1
                    elif state == ps.BROKEN:
                        false[n] += 1
            total["addon_brueche"] += bool(acted)
            total["addon_brueche_erkannt"] += bool(acted and warn[ps.BROKEN])
            total["addon_alarm"] += bool(warn[ps.BROKEN])
    return total, misses, false


def report(title, result):
    t, misses, false = result
    q = lambda a, b: f"{a}/{b} = {100 * a / b:.0f} %" if b else "0/0"
    print(f"== {title}: {t['addons']} Addon-Patch-Paare, {t['sekunden']:.0f} s Pruefzeit")
    print("  Brueche gefunden (bricht oder gefaehrdet):", q(t["gefunden"], t["brueche"]))
    print("  Davon Namen, die wirklich nicht mehr aufrufbar sind:", q(t["hart_gefunden"], t["hart"]))
    print("  Brueche gefunden (nur bricht):            ", q(t["gefunden_bricht"], t["brueche"]))
    print("  Brueche gefunden (auch blosse Hinweise):  ", q(t["gefunden_hinweis"], t["brueche"]))
    for key in ("bricht", "gefaehrdet"):
        print(f"  Warnung '{key}': Name wirklich weg {q(t[key + '_weg'], t[key])}; "
              f"Autor hat auch reagiert {q(t[key + '_autor'], t[key])}")
    print("  Addons mit Bruch als 'bricht' erkannt:", q(t["addon_brueche_erkannt"], t["addon_brueche"]),
          "| Addons mit 'bricht':", t["addon_alarm"])


def main():
    work, mode = Path(sys.argv[1]).resolve(), sys.argv[2]
    work.mkdir(parents=True, exist_ok=True)
    repo = work / "blizz"
    if not repo.is_dir():
        subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", BLIZZ, str(repo)], check=True)
    src = GitSource(repo)
    hidden = SPLIT["hidden_patch"]
    dev = [p for p in SPLIT["patches"] if p != hidden]
    if mode == "fetch":
        for patch in SPLIT["patches"]:
            old, new, date = patch_commits(src.repo, *SPLIT["patches"][patch])
            src.fetch(old, new)
            for r in SPLIT["dev_repos"] + SPLIT["hidden_repos"]:
                try:
                    checkout(work, r, date - timedelta(days=BEFORE), patch + "-vor")
                    checkout(work, r, date + timedelta(days=AFTER), patch + "-nach")
                except subprocess.CalledProcessError as e:
                    print("fehlt:", r, patch, str(e.stderr)[-200:])
            print(patch, "geholt", flush=True)
    elif mode == "dev":
        res = cell(work, src, dev, SPLIT["dev_repos"])
        report("Entwicklung", res)
        print("  uebersehen:", res[1].most_common(25))
        print("  falsch:", res[2].most_common(25))
    elif mode == "test":
        report("VERDECKT: verdeckter Patch x verdeckte Addons", cell(work, src, [hidden], SPLIT["hidden_repos"]))
        report("verdeckter Patch x Entwicklungs-Addons", cell(work, src, [hidden], SPLIT["dev_repos"]))
        report("Entwicklungs-Patches x verdeckte Addons", cell(work, src, dev, SPLIT["hidden_repos"]))


if __name__ == "__main__":
    main()

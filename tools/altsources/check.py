#!/usr/bin/env python3
"""Prueft die Zuordnungen in assets/altsources.json live: Quelle erreichbar, Download laesst sich lesen, TOC ist fuer
WoW: Forever (Interface 16000-19999) und der Beleg fuer dasselbe Addon gilt noch.

    python3 tools/altsources/check.py [CurseForge-ID ...]

Braucht Netz, aber weder Schluessel noch GitHub-Anmeldung. Endet mit 1, wenn eine Pruefung scheitert."""
import io
import re
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import wfa_altsources as A  # noqa: E402
from wfa_base import ApiError, FOREVER_IFACE  # noqa: E402
from wfa_http import download_file, http_text  # noqa: E402
from wfa_wowi import fetch_details, remote_of  # noqa: E402


def resolve(e):
    """Neueste Datei eines Eintrags -> Remote | None."""
    kind, ident = e["source"].split(":", 1)
    if kind == "wi":
        found, errs = fetch_details([ident])
        if errs:
            raise errs[ident]
        return remote_of(found[ident]) if ident in found else None
    return A.web_latest(ident, e)


def inspect(path):
    """Zip -> (Addon-Ordner, {Ordner mit Forever-TOC}, {X-Curse-Project-ID})."""
    folders, forever, ids = set(), set(), set()
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            parts = name.split("/")
            if len(parts) != 2 or not parts[1].lower().endswith(".toc"):
                continue
            folders.add(parts[0])
            text = z.read(name).decode("utf-8-sig", "replace")
            m = re.search(r"(?im)^##\s*Interface[\w-]*\s*:(.*)$", text)
            if m and any(int(x) in FOREVER_IFACE for x in re.findall(r"\d+", m.group(1))):
                forever.add(parts[0])
            m = re.search(r"(?im)^##\s*X-Curse-Project-ID\s*:\s*(\d+)", text)
            if m:
                ids.add(int(m.group(1)))
    return folders, forever, ids


def readme_links(repo, slug):
    """Verweist die README des Autors auf genau diese CurseForge-Seite?"""
    text = ""
    for name in ("README.md", "readme.md", "Readme.md"):
        try:
            text = http_text(f"https://raw.githubusercontent.com/{repo}/HEAD/{name}")
            break
        except ApiError as e:
            if e.code != 404:
                raise
    return bool(re.search(r"curseforge\.com/wow/addons/%s(?![\w-])" % re.escape(slug), text, re.I))


def check(e, tmp):
    """-> (Fehlerliste, Angaben zur geprueften Datei)."""
    target = A.target(e)
    rem = resolve(target)
    if not rem or not rem.url:
        return ["keine Veroeffentlichung gefunden"], {}
    dest = tmp / f"{target['cf']}.zip"
    if not dest.exists():
        download_file(rem.url, dest)
    folders, forever, ids = inspect(dest)
    errs = []
    if target.get("vfolder") not in forever:
        errs.append(f"Hauptordner {target.get('vfolder')} ohne Forever-TOC (Forever: {sorted(forever)})")
    missing = [f for f in e.get("folders") or [] if f not in folders]
    if missing:
        errs.append(f"Ordner fehlen: {missing}")
    proof = e.get("proof") or {}
    if proof.get("kind") == "toc":
        if e["cf"] not in ids:
            errs.append(f"X-Curse-Project-ID {e['cf']} steht in keiner TOC (gefunden: {sorted(ids)})")
    elif proof.get("kind") == "readme":
        if not readme_links(proof["repo"], proof["slug"]):
            errs.append(f"README von {proof['repo']} verweist nicht mehr auf {proof['slug']}")
    else:
        errs.append("kein Beleg eingetragen")
    return errs, dict(file=rem.filename, version=rem.version, folders=sorted(folders), forever=sorted(forever),
                      ids=sorted(ids))


def main(argv):
    want = {int(a) for a in argv}
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        for cid, e in sorted(A.entries().items()):
            if want and cid not in want:
                continue
            try:
                errs, info = check(e, Path(tmp))
            except Exception as ex:  # noqa: BLE001 - ein Eintrag darf die anderen nicht aufhalten
                errs, info = [f"{type(ex).__name__}: {ex}"], {}
            bad += bool(errs)
            print(f"{'FEHLER' if errs else 'ok    '} {cid:>8} {e['name']} ({A.target(e)['source']}) "
                  f"{info.get('version', '')} {'; '.join(errs)}", flush=True)
    print(f"{bad} Eintraege mit Fehler")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

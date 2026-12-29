#!/usr/bin/env python3
"""Baut aus jedem Ordner unter addons/ ein installierbares ZIP nach dist/.

Der Ordner im ZIP heisst wie die TOC-Datei, sonst laedt das Spiel das Addon nicht. Gleiche Quellen
ergeben byte-gleiche Archive (feste Zeitstempel, Rechte und Reihenfolge)."""
import argparse
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EPOCH = (1980, 1, 1, 0, 0, 0)
SKIP = {"__pycache__", "Thumbs.db", "desktop.ini"}
# Reste von Editoren und Merge-Werkzeugen gehoeren nicht in ein Archiv.
LEFTOVERS = (".bak", ".orig", ".rej", ".swp", ".tmp", "~")
TOC_SUFFIX = re.compile(r"[-_](Mainline|Classic|Vanilla|TBC|Wrath|Cata|Mists)$", re.I)


class ReleaseError(Exception):
    pass


def addon_name(folder):
    """Name laut TOC-Datei; der Quellordner muss genauso heissen."""
    names = {TOC_SUFFIX.sub("", toc.stem) for toc in folder.glob("*.toc")}
    if names != {folder.name}:
        raise ReleaseError(f"{folder}: TOC-Datei muss {folder.name}.toc heissen (gefunden: {sorted(names)})")
    return folder.name


def version(folder):
    text = (folder / f"{folder.name}.toc").read_text(encoding="utf-8")
    m = re.search(r"^##\s*Version:\s*([0-9A-Za-z._+-]+)\s*$", text, re.M)
    if not m:
        raise ReleaseError(f"{folder}: Zeile '## Version:' fehlt in der TOC-Datei")
    return m.group(1)


def listed_files(folder):
    text = (folder / f"{folder.name}.toc").read_text(encoding="utf-8")
    return [line.strip().replace("\\", "/") for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#")]


def build(folder, out):
    """Ein Addon packen; liefert den Pfad des Archivs."""
    name = addon_name(folder)
    missing = [f for f in listed_files(folder) if not (folder / f).is_file()]
    if missing:
        raise ReleaseError(f"{folder}: in der TOC genannt, aber nicht vorhanden: {', '.join(missing)}")
    files = sorted(
        (p.relative_to(folder).as_posix(), p) for p in folder.rglob("*")
        if p.is_file() and not p.is_symlink() and not p.name.lower().endswith(LEFTOVERS)
        and not any(part.startswith(".") or part in SKIP for part in p.relative_to(folder).parts))
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"{name.lstrip('!')}-{version(folder)}.zip"
    with zipfile.ZipFile(target, "w") as archive:
        for rel, path in files:
            info = zipfile.ZipInfo(f"{name}/{rel}", EPOCH)
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, path.read_bytes(), compresslevel=9)
    return target


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--addons", type=Path, default=ROOT / "addons")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    args = parser.parse_args(argv)
    folders = sorted(p for p in args.addons.iterdir() if p.is_dir() and any(p.glob("*.toc")))
    try:
        for folder in folders:
            print(build(folder, args.out))
    except ReleaseError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

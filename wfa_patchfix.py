"""Reparaturen zu den Funden der Patch-Pruefung: nur eindeutige Regeln, nur bei freier Lizenz, mit Vorschau,
Syntaxpruefung, Sicherung und Ruecknahme. Ein Addon-Update ueberschreibt sie. GUI-frei."""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import wfa_patchapi as api
import wfa_patchscan as ps
from wfa_base import Result
from wfa_i18n import _, ngettext
from wfa_toc import parse_toc

STORE_NAME = "patchfix.json"

# ---------------------------------------------------------------- Lizenz

_LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|unlicense)([.\-_].*)?$", re.I)
_CLOSED = re.compile(r"all\s+rights\s+reserved|\bARR\b|proprietary", re.I)
_FREE = (
    ("GPL", r"GNU\s+(LESSER\s+|LIBRARY\s+|AFFERO\s+)?GENERAL\s+PUBLIC\s+LICENSE|\b[AL]?GPL\b|\b[AL]?GPL-?v?[23]"),
    ("MIT", r"\bMIT\b|Permission is hereby granted, free of charge"),
    ("BSD", r"\bBSD\b|Redistribution and use in source and binary forms"),
    ("MPL", r"Mozilla Public License|\bMPL\b"),
    ("Apache", r"Apache License|\bApache-2"),
    ("ISC", r"\bISC\b"),
    ("zlib", r"\bzlib\b"),
    ("Unlicense", r"unlicense|released into the public domain|public domain"),
    ("CC0", r"\bCC0\b"),
)


def _match_license(text):
    for name, pattern in _FREE:
        if re.search(pattern, text, re.I):
            return name
    return None


def license_of(folder):
    """-> Kurzname der freien Lizenz oder None. Im Zweifel None: dann gibt es nur Hinweise."""
    folder = Path(folder)
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    stated = []
    for n in names:
        if n.lower().endswith(".toc"):
            meta = parse_toc(folder / n)
            stated += [meta[k] for k in ("x-license", "license") if meta.get(k)]
    texts = []
    for n in names:
        if _LICENSE_FILE.match(n) and (folder / n).is_file():
            try:
                texts.append((folder / n).read_text("utf-8", "replace")[:4000])
            except OSError:
                pass
    if any(_CLOSED.search(s) for s in stated):
        return None
    for s in stated:
        found = _match_license(s)
        if found:
            return found
    for s in texts:
        found = _match_license(s)
        # "All rights reserved" steht auch ueber BSD-Texten; ohne erkannte Lizenz bleibt es geschlossen
        if found:
            return found
    return None


# ---------------------------------------------------------------- Lua-Syntaxpruefung (5.1)

class _Bad(Exception):
    pass


_BINARY = {"or": 1, "and": 2, "<": 3, ">": 3, "<=": 3, ">=": 3, "~=": 3, "==": 3, "..": 5, "+": 6, "-": 6,
           "*": 7, "/": 7, "%": 7, "^": 10}


class _Parser:
    def __init__(self, toks):
        self.t, self.i = toks, 0

    def peek(self):
        if self.i < len(self.t):
            kind, v, _l = self.t[self.i]
            return v if kind in ("k", "o") else "<" + kind + ">"
        return ""

    def take(self, value=None):
        v = self.peek()
        if not v or (value is not None and v != value):
            raise _Bad(self.t[min(self.i, len(self.t) - 1)][2] if self.t else 1)
        self.i += 1
        return v

    def opt(self, value):
        if self.peek() == value:
            self.i += 1
            return True
        return False

    def block(self):
        while self.peek() not in ("", "end", "else", "elseif", "until"):
            if self.opt(";"):
                continue
            if self.peek() in ("return", "break"):
                if self.take() == "return" and self.peek() not in ("", "end", "else", "elseif", "until", ";"):
                    self.explist()
                self.opt(";")
                return
            self.statement()

    def statement(self):
        v = self.peek()
        if v == "if":
            self.take()
            self.expr()
            self.take("then")
            self.block()
            while self.opt("elseif"):
                self.expr()
                self.take("then")
                self.block()
            if self.opt("else"):
                self.block()
            self.take("end")
        elif v == "while":
            self.take()
            self.expr()
            self.take("do")
            self.block()
            self.take("end")
        elif v == "do":
            self.take()
            self.block()
            self.take("end")
        elif v == "for":
            self.take()
            self.take("<n>")
            if self.opt("="):
                self.explist()
            else:
                while self.opt(","):
                    self.take("<n>")
                self.take("in")
                self.explist()
            self.take("do")
            self.block()
            self.take("end")
        elif v == "repeat":
            self.take()
            self.block()
            self.take("until")
            self.expr()
        elif v == "function":
            self.take()
            self.take("<n>")
            while self.peek() in (".", ":"):
                self.take()
                self.take("<n>")
            self.body()
        elif v == "local":
            self.take()
            if self.opt("function"):
                self.take("<n>")
                self.body()
                return
            self.take("<n>")
            while self.opt(","):
                self.take("<n>")
            if self.opt("="):
                self.explist()
        else:
            kind = self.suffixed()
            if self.peek() in ("=", ","):
                if kind != "var":
                    raise _Bad(self.t[self.i][2])
                while self.opt(","):
                    if self.suffixed() != "var":
                        raise _Bad(self.t[self.i - 1][2])
                self.take("=")
                self.explist()
            elif kind != "call":
                raise _Bad(self.t[self.i - 1][2])

    def body(self):
        self.take("(")
        if self.peek() != ")":
            while True:
                if self.opt("..."):
                    break
                self.take("<n>")
                if not self.opt(","):
                    break
        self.take(")")
        self.block()
        self.take("end")

    def suffixed(self):
        if self.opt("("):
            self.expr()
            self.take(")")
            kind = "paren"
        else:
            self.take("<n>")
            kind = "var"
        while True:
            v = self.peek()
            if v == ".":
                self.take()
                self.take("<n>")
                kind = "var"
            elif v == "[":
                self.take()
                self.expr()
                self.take("]")
                kind = "var"
            elif v == ":":
                self.take()
                self.take("<n>")
                self.args()
                kind = "call"
            elif v in ("(", "{", "<s>"):
                self.args()
                kind = "call"
            else:
                return kind

    def args(self):
        v = self.peek()
        if v == "<s>":
            self.take()
        elif v == "{":
            self.table()
        else:
            self.take("(")
            if self.peek() != ")":
                self.explist()
            self.take(")")

    def table(self):
        self.take("{")
        while self.peek() != "}":
            if self.opt("["):
                self.expr()
                self.take("]")
                self.take("=")
                self.expr()
            elif self.peek() == "<n>" and self.i + 1 < len(self.t) and self.t[self.i + 1][1] == "=":
                self.i += 2
                self.expr()
            else:
                self.expr()
            if not (self.opt(",") or self.opt(";")):
                break
        self.take("}")

    def explist(self):
        self.expr()
        while self.opt(","):
            self.expr()

    def expr(self, limit=0):
        v = self.peek()
        if v in ("not", "-", "#"):
            self.take()
            self.expr(8)
        elif v in ("nil", "true", "false", "...", "<s>", "<d>"):
            self.take()
        elif v == "function":
            self.take()
            self.body()
        elif v == "{":
            self.table()
        else:
            self.suffixed()
        while True:
            op = self.peek()
            prio = _BINARY.get(op)
            if prio is None or prio <= limit:
                return
            self.take()
            # .. und ^ binden nach rechts
            self.expr(prio - 1 if op in ("..", "^") else prio)


def syntax_error(text):
    """-> Zeilennummer des ersten Syntaxfehlers oder None."""
    if text.startswith("\ufeff"):
        text = text[1:]
    p = _Parser(api.tokenize(text))
    try:
        p.block()
        if p.i < len(p.t):
            return p.t[p.i][2]
    except _Bad as e:
        return e.args[0]
    except RecursionError:
        return 1
    return None


# ---------------------------------------------------------------- Regeln

@dataclass
class Fix:
    folder: str
    file: str       # relativ zum AddOns-Ordner
    line: int
    old: str        # Zeile ohne Zeilenende
    new: str
    name: str


def _code_chain(line, name):
    """-> Position des einen echten Aufrufs von name in der Zeile, sonst None (Kommentar, Zeichenkette, mehrfach)."""
    hits = [m for m in re.finditer(r"(?<![\w.:])" + re.escape(name) + r"(?=\s*\()", line)]
    if len(hits) != 1:
        return None
    toks = api.tokenize(line[hits[0].start():])
    if not toks or toks[0][1] != name.split(".")[0]:
        return None
    before = api.strip_comments(line[:hits[0].start()])
    if "--" in line[:hits[0].start()] or before.count('"') % 2 or before.count("'") % 2:
        return None
    return hits[0].start()


def _whole_call(stripped, name):
    """Ist die Zeile genau ein Aufruf von name (eine ganze Anweisung)?"""
    toks = api.tokenize(stripped)
    text = [t[1] for t in toks]
    while text and text[-1] == ";":
        text.pop()
    head = len(name.split(".")) * 2 - 1
    if "".join(text[:head]) != name or len(text) <= head or text[head] != "(":
        return False
    depth = 0
    for k in range(head, len(text)):
        if toks[k][0] != "s":
            depth += {"(": 1, ")": -1}.get(text[k], 0)
        if depth == 0:
            return k == len(text) - 1
    return False


def _guard(name):
    parts = name.split(".")
    return " and ".join(".".join(parts[:n]) for n in range(1, len(parts) + 1))


def fix_line(line, finding):
    """-> neue Zeile oder None, wenn keine Regel eindeutig passt."""
    info, name = finding.info, finding.name
    k = info.get("k")
    if finding.state not in (ps.BROKEN, ps.RISK) or finding.via:
        return None
    indent = line[:len(line) - len(line.lstrip())]
    stripped = line.strip()
    if k == "event":
        m = re.match(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):(RegisterEvent|RegisterUnitEvent)\(\s*(([\"'])"
                     + re.escape(name) + r"\4[^()]*)\)\s*;?$", stripped)
        if not m or finding.use != "event":
            return None
        return f"{indent}pcall({m[1]}.{m[2]}, {m[1]}, {m[3]})"
    if k not in ("removed", "moved", "locked", "vanished", "deprecated") or finding.use != "call":
        return None
    new = info.get("new")
    if new and info.get("exact"):      # Blizzard selbst setzt den alten Namen gleich dem neuen
        pos = _code_chain(line, name)
        if pos is None:
            return None
        repl = new
        if info.get("fresh"):          # den Ersatz gibt es im jetzigen Spielstand noch nicht
            repl = f"({_guard(new)} or {name})"
            if not line[:pos].strip():
                repl = ";" + repl
        return line[:pos] + repl + line[pos + len(name):]
    if k != "deprecated" and not new and _whole_call(stripped, name):
        return f"{indent}if {_guard(name)} then {stripped} end"
    return None


def _read_lines(path):
    text = path.read_bytes().decode("utf-8", errors="surrogateescape")
    return text, text.split("\n")


def plan(addons_dir, result):
    """Alle eindeutigen Reparaturen eines Addon-Ordners. Ohne freie Lizenz: keine."""
    addons_dir = Path(addons_dir)
    if not license_of(addons_dir / result.folder):
        return []
    fixes, seen, texts = [], set(), {}
    for f in result.findings:
        if (f.file, f.line) in seen or not f.file.lower().endswith(".lua"):
            continue
        if f.file not in texts:
            try:
                texts[f.file] = _read_lines(addons_dir / f.file)
            except OSError:
                texts[f.file] = ("", [])
        lines = texts[f.file][1]
        if not 0 < f.line <= len(lines):
            continue
        old = lines[f.line - 1].rstrip("\r")
        new = fix_line(old, f)
        if new and new != old:
            seen.add((f.file, f.line))
            fixes.append(Fix(result.folder, f.file, f.line, old, new, f.name))
    # nur Dateien, die vorher und nachher gueltiges Lua sind
    good = []
    for rel in sorted({f.file for f in fixes}):
        mine = sorted((f for f in fixes if f.file == rel), key=lambda f: f.line)
        text = texts[rel][0]
        if syntax_error(text) is None and syntax_error(_patched(text, mine)) is None:
            good += mine
    return good


def _patched(text, fixes):
    lines = text.split("\n")
    for f in fixes:
        cr = "\r" if lines[f.line - 1].endswith("\r") else ""
        if lines[f.line - 1].rstrip("\r") != f.old:
            raise OSError(_("Die Datei hat sich inzwischen geändert: {file}").format(file=f.file))
        lines[f.line - 1] = f.new + cr
    return "\n".join(lines)


def diff_text(addons_dir, fixes):
    """Aenderungen als Text im ueblichen Diff-Format (auch als .patch-Datei fuer den Autor)."""
    out = []
    for rel in sorted({f.file for f in fixes}):
        text = _read_lines(Path(addons_dir) / rel)[0]
        new = _patched(text, [f for f in fixes if f.file == rel])
        out += difflib.unified_diff(text.split("\n"), new.split("\n"), "a/" + rel, "b/" + rel, lineterm="")
    return "".join(line.rstrip("\r") + "\n" for line in out)


def export_patch(addons_dir, fixes, dest):
    data = diff_text(addons_dir, fixes).encode("utf-8", errors="surrogateescape")
    Path(dest).write_bytes(data)


# ---------------------------------------------------------------- Einspielen und zuruecknehmen

def _store(mgr):
    return Path(mgr.paths.config_dir) / STORE_NAME


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write_bytes(path, data):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".wfa-fix-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def applied(mgr):
    """-> {Ordner: {"backup": Satz, "files": {Datei: Pruefsumme}}} der eingespielten Reparaturen, die noch drin sind."""
    data = api._load_json(_store(mgr)).get(str(mgr.addons_dir), {})
    out = {}
    for folder, rec in data.items():
        for rel, sha in rec.get("files", {}).items():
            try:
                if _sha((mgr.addons_dir / rel).read_bytes()) == sha:
                    out.setdefault(folder, {"backup": rec["backup"], "files": {}})["files"][rel] = sha
            except OSError:
                pass
    return out


def apply(mgr, fixes):
    """Spielt die Reparaturen ein. Die betroffenen Addon-Ordner kommen vorher in einen Sicherungssatz."""
    name = _("Patch-Reparatur")
    if not fixes:
        return Result("patchfix", name, False, _("Nichts zu reparieren."))
    folders = sorted({f.folder for f in fixes})
    for folder in folders:
        if (mgr.addons_dir / folder).is_symlink():
            return Result("patchfix", name, False,
                          _("{folder} ist nur verknüpft und wird nicht verändert.").format(folder=folder))
        if not license_of(mgr.addons_dir / folder):
            return Result("patchfix", name, False,
                          _("{folder} hat keine freie Lizenz und wird nicht verändert.").format(folder=folder))
    with mgr._apply_lock:
        try:
            changed = {}
            for rel in sorted({f.file for f in fixes}):
                text = _read_lines(mgr.addons_dir / rel)[0]
                new = _patched(text, [f for f in fixes if f.file == rel])
                if syntax_error(new) is not None:
                    raise OSError(_("Die Reparatur wäre kein gültiges Lua: {file}").format(file=rel))
                changed[rel] = new.encode("utf-8", errors="surrogateescape")
            bdir = mgr._new_backup_dir()
            for folder in folders:
                shutil.copytree(mgr.addons_dir / folder, bdir / folder, symlinks=True)
            data = api._load_json(_store(mgr))
            mine = data.setdefault(str(mgr.addons_dir), {})
            # Vor dem Schreiben merken, damit auch ein abgebrochener Lauf zuruecknehmbar bleibt
            for rel, raw in changed.items():
                folder = rel.split("/")[0]
                rec = mine.get(folder)
                if not rec or rec.get("backup") != bdir.name:
                    old = applied(mgr).get(folder, {})
                    rec = mine[folder] = {"backup": bdir.name, "files": {}, "before": old.get("backup")}
                rec["files"][rel] = _sha(raw)
            api._save_json(_store(mgr), data)
            for rel, raw in changed.items():
                _write_bytes(mgr.addons_dir / rel, raw)
            mgr._prune_backups()
        except OSError as e:
            return Result("patchfix", name, False, str(e))
    return Result("patchfix", name, True,
                  ngettext("1 Stelle repariert.", "{n} Stellen repariert.", len(fixes)).format(n=len(fixes)),
                  bdir.name)


def undo(mgr, folder):
    """Nimmt die letzte Reparatur eines Addons zurueck, solange die Dateien seitdem unveraendert sind."""
    name = _("Patch-Reparatur")
    rec = applied(mgr).get(folder)
    if not rec:
        return Result("patchfix", name, False, _("Es gibt nichts zurückzunehmen."))
    source = mgr.paths.backups / rec["backup"]
    with mgr._apply_lock:
        try:
            if not all((source / rel).is_file() for rel in rec["files"]):
                return Result("patchfix", name, False,
                              _("Die Sicherung ist nicht mehr da. Installiere das Addon neu."))
            for rel in rec["files"]:
                _write_bytes(mgr.addons_dir / rel, (source / rel).read_bytes())
            data = api._load_json(_store(mgr))
            data.get(str(mgr.addons_dir), {}).pop(folder, None)
            api._save_json(_store(mgr), data)
        except OSError as e:
            return Result("patchfix", name, False, str(e))
    return Result("patchfix", name, True, _("Reparatur zurückgenommen."))

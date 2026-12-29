"""Reparaturen zu den Funden der Patch-Pruefung: nur eindeutige Regeln, nur bei freier Lizenz, mit Vorschau,
Syntaxpruefung, Sicherung und Ruecknahme. Ein Addon-Update ueberschreibt sie. GUI-frei."""
from __future__ import annotations

import difflib
import hashlib
import os
import re
import shutil
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

import wfa_patchapi as api
import wfa_patchscan as ps
from wfa_base import KEEP_MARK, Result
from wfa_i18n import N_, _, ngettext
from wfa_toc import parse_toc

STORE_NAME = "patchfix.json"

# ---------------------------------------------------------------- Lizenz
# Positivliste: nur exakte SPDX-Angaben und ganze, bekannte Lizenztexte. Alles andere gilt als nicht frei, denn die
# Reparatur aendert fremde Dateien.

_LICENSE_FILE = re.compile(r"^(licen[cs]e|copying|unlicense)(\.(txt|md|lesser))?$", re.I)
_OTHER_LICENSE = re.compile(r"^(licen[cs]e|copying|unlicense)", re.I)
_CLOSED = re.compile(r"all\s+rights\s+reserved|\bARR\b|proprietary", re.I)
_SEE_FILE = re.compile(r"^see\s+(the\s+)?(licen[cs]e|copying)(\.(txt|md))?(\s+file)?\.?$", re.I)


def _spdx():
    out = {}
    for name in ("MIT", "MIT License", "ISC", "Zlib", "Unlicense", "CC0-1.0", "BSD-2-Clause", "BSD-3-Clause",
                 "Apache-2.0", "MPL-2.0"):
        out[name.lower()] = name.split()[0].split("-")[0]
    for family, versions in (("GPL", ("2.0", "3.0")), ("LGPL", ("2.1", "3.0")), ("AGPL", ("3.0",))):
        for v in versions:
            for tail in ("", "-only", "-or-later", "+"):
                out[f"{family}-{v}{tail}".lower()] = family
            out[f"{family}v{v.removesuffix('.0')}".lower()] = family
    return out


_SPDX = _spdx()

# SHA-256 ganzer Lizenztexte nach _normal(), jeweils mit und ohne Anhang
_TEXT_HASHES = {
    "67994dbfd5a9e88341fdb5d02182da5923e268e8f2dc8071d645ba04a14358eb": "GPL",
    "50673b0debd46f4658d5b6b8db651ed843886fe768265681618c143336d1fb1a": "GPL",
    "efe21aeffc44c38fbc8b359ec32d64ebbee8c29367f1c6033d490a91183945c6": "GPL",
    "1e51e4225626768307686e703fb2492d8fbaffa19e576b83a07748f7cf34c468": "GPL",
    "14641ef3dab2fc629047b55b523c0864dbf3376d3df4ce4dcdb5695ea00063d6": "LGPL",
    "571fdff5b966447191aa57abab485f55b4c705a78bf5a3620d94d66be4ea5ed8": "LGPL",
    "6054c6b7ad96b463b28daf8951144030f70b4dc701f4234d5aca34b1b1f39e28": "LGPL",
    "f30afd5dfac11b9ca26cd2c53a3c60eadc34155bc104d7d7a22e18aa80c6315e": "Apache",
    "bce3807bc210c58708224588605d463cb63affaad0ac002a8a88e301fd56cb58": "Apache",
    "583cbd5b3127397666e31a10f7e371c5c22c508c3a5ff44f5a3333b64fdec4e8": "MPL",
    "96bdc7f63190fb4bd1ae584b890300ed7517d858b34c945642a3b9b2f1612a5f": "CC0",
}

_PERMISSION = """permission is hereby granted free of charge to any person obtaining a copy of this software and
associated documentation files the software to deal in the software without restriction including without limitation
the rights to use copy modify merge publish distribute sublicense and or sell copies of the software and to permit
persons to whom the software is furnished to do so subject to the following conditions the above copyright notice and
this permission notice shall be included in all copies or substantial portions of the software the software is provided
as is without warranty of any kind express or implied including but not limited to the warranties of merchantability
fitness for a particular purpose and noninfringement in no event shall the authors or copyright holders be liable for
any claim damages or other liability whether in an action of contract tort or otherwise arising from out of or in
connection with the software or the use or other dealings in the software"""
_ISC = """permission to use copy modify and or distribute this software for any purpose with or without fee is hereby
granted provided that the above copyright notice and this permission notice appear in all copies the software is
provided as is and the author disclaims all warranties with regard to this software including all implied warranties of
merchantability and fitness in no event shall the author be liable for any special direct indirect or consequential
damages or any damages whatsoever resulting from loss of use data or profits whether in an action of contract
negligence or other tortious action arising out of or in connection with the use or performance of this software"""
_BSD_HEAD = """redistribution and use in source and binary forms with or without modification are permitted provided
that the following conditions are met"""
_BSD_2 = """redistributions of source code must retain the above copyright notice this list of conditions and the
following disclaimer redistributions in binary form must reproduce the above copyright notice this list of conditions
and the following disclaimer in the documentation and or other materials provided with the distribution"""
_BSD_TAIL = """this software is provided by the copyright holders and contributors as is and any express or implied
warranties including but not limited to the implied warranties of merchantability and fitness for a particular purpose
are disclaimed in no event shall the copyright holder or contributors be liable for any direct indirect incidental
special exemplary or consequential damages including but not limited to procurement of substitute goods or services
loss of use data or profits or business interruption however caused and on any theory of liability whether in contract
strict liability or tort including negligence or otherwise arising in any way out of the use of this software even if
advised of the possibility of such damage"""
_UNLICENSE = """this is free and unencumbered software released into the public domain anyone is free to copy modify
publish use compile sell or distribute this software either in source code form or as a compiled binary for any purpose
commercial or non commercial and by any means in jurisdictions that recognize copyright laws the author or authors of
this software dedicate any and all copyright interest in the software to the public domain we make this dedication for
the benefit of the public at large and to the detriment of our heirs and successors we intend this dedication to be an
overt act of relinquishment in perpetuity of all present and future rights to this software under copyright law the
software is provided as is without warranty of any kind express or implied including but not limited to the warranties
of merchantability fitness for a particular purpose and noninfringement in no event shall the authors be liable for any
claim damages or other liability whether in an action of contract tort or otherwise arising from out of or in
connection with the software or the use or other dealings in the software for more information please refer to"""
_ZLIB = """this software is provided as is without any express or implied warranty in no event will the authors be held
liable for any damages arising from the use of this software permission is granted to anyone to use this software for
any purpose including commercial applications and to alter it and redistribute it freely subject to the following
restrictions 1 the origin of this software must not be misrepresented you must not claim that you wrote the original
software if you use this software in a product an acknowledgment in the product documentation would be appreciated but
is not required 2 altered source versions must be plainly marked as such and must not be misrepresented as being the
original software 3 this notice may not be removed or altered from any source distribution"""


def _normal(text):
    """Nur die Woerter, klein, ohne Adressen: Umbruch, Satzzeichen und Anschriften aendern keine Lizenz."""
    words = " ".join(re.findall(r"[a-z0-9]+", re.sub(r"<?https?://\S+", " ", text.lower())))
    return re.sub(r"(51 franklin (st|street) fifth floor|59 temple place suite 330|675 mass ave) [a-z ]{0,30}"
                  r"(ma )?0\d{4}( \d{4})? usa", "", words).replace("  ", " ")


def _digests(text):
    full = _normal(text)
    head, mark, _rest = full.partition("end of terms and conditions")
    return [_sha(x.strip().encode()) for x in ([full, head + mark] if mark else [full])]


_BSD_3_MIDDLE = r"(3 )?neither the name of [a-z0-9 ]{1,60}? nor the names of (its )?contributors may be used to " \
                r"endorse or promote products derived from this software without specific prior written permission"
_TEMPLATES = [("MIT", re.escape(_normal(_PERMISSION))), ("ISC", re.escape(_normal(_ISC))),
              ("zlib", re.escape(_normal(_ZLIB))), ("Unlicense", re.escape(_normal(_UNLICENSE)) + r"( org)?"),
              ("BSD", re.escape(_normal(_BSD_HEAD)) + r" (1 )?"
               + re.escape(_normal(_BSD_2)).replace(re.escape("redistributions in binary"), "(2 )?redistributions in binary")
               + r" (" + _BSD_3_MIDDLE + r" )?" + re.escape(_normal(_BSD_TAIL)))]

# Kopfzeilen, die vor dem Text stehen duerfen: Titel und eine reine Urheberzeile mit Jahr
_TITLE = re.compile(r"^\W*((the )?(mit|isc|zlib)( license)?( \(mit\))?|(the )?unlicense|bsd [23][ -]clause( \S+){0,2} license)\W*$", re.I)
# Zeichen, Jahr(e), Name (hoechstens sechs Woerter, Punkt nur nach Initialen), allenfalls eine Mailadresse
_YEAR = r"(19|20)\d\d"
_HOLDER = re.compile(r"^\W*(copyright|\(c\)|©)(\s*(\(c\)|©))?\s*" + _YEAR + r"(\s*[-–,]\s*(" + _YEAR + r"|present))*,?"
                     r"(\s+by)?(\s+(\w\.|[\w'&_-]+,?)){0,6}(\s*<[^<>\s]+@[^<>\s]+>)?\.?$", re.I)
_CONDITION = re.compile(r"\b(not?|only|permi\w*|modif\w*|reserved|except|prohibit\w*|forbid\w*|use\w*|personal|private|"
                        r"\w*distribut\w*|(non)?commercial|bann?(ed)?|cop(y|ies|ying|ied)|sell|sale|upload\w*|without|must|may|keep|ask|"
                        r"nur|nicht|kein\w*|ohne|verboten|privat\w*)\b", re.I)


def _match_license(text):
    """-> Kurzname, wenn text als Ganzes eine bekannte freie Lizenz ist, sonst None."""
    h = _digests(text)[0]
    if h in _TEXT_HASHES:           # die GPL nennt selbst "proprietary": erst der ganze Text, dann die Sperrworte
        return _TEXT_HASHES[h]
    if _CLOSED.search(text):
        return None
    body = []
    for line in text.lstrip("\ufeff").splitlines():
        line = line.strip()
        holder = _HOLDER.match(line) and not _CONDITION.search(line)
        if not holder and not _TITLE.match(line):
            body.append(line)
    words = _normal("\n".join(body))
    for name, pattern in _TEMPLATES:
        if re.fullmatch(pattern, words):
            return name
    return None


def license_of(folder):
    """-> Kurzname der freien Lizenz oder None. Im Zweifel None: dann gibt es nur Hinweise."""
    folder = Path(folder)
    try:
        names = os.listdir(folder)
        stated, texts = [], []
        for n in names:
            if n.lower().endswith(".toc"):
                meta = parse_toc(folder / n)
                if any(_CLOSED.search(str(v)) for v in meta.values()):
                    return None
                stated += [meta[k].strip() for k in ("x-license", "license") if meta.get(k)]
            elif _OTHER_LICENSE.match(n) and (folder / n).is_file():
                if (folder / n).stat().st_size > 200_000:
                    return None
                text = (folder / n).read_text("utf-8", "replace")
                if _LICENSE_FILE.match(n):      # "LICENSE-LibX" gilt nur fuer eine Bibliothek
                    texts.append(text)
                elif re.search(r"all\s+rights\s+reserved", text, re.I):
                    return None
    except OSError:
        return None
    found = []
    for s in stated:
        if not _SEE_FILE.match(s):
            found.append(_SPDX.get(s.lower()))
    found += [_match_license(s) for s in texts]
    # jede Angabe muss fuer sich eindeutig frei sein
    return found[0] if found and all(found) else None


# ---------------------------------------------------------------- Lua-Syntaxpruefung (5.1)

class _Bad(Exception):
    pass


_BINARY = {"or": 1, "and": 2, "<": 3, ">": 3, "<=": 3, ">=": 3, "~=": 3, "==": 3, "..": 5, "+": 6, "-": 6,
           "*": 7, "/": 7, "%": 7, "^": 10}


class _Parser:
    def __init__(self, toks):
        self.t, self.i = toks, 0
        self.loops, self.vararg = 0, True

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

    def fail(self, at=None):
        at = self.i if at is None else at
        raise _Bad(self.t[max(0, min(at, len(self.t) - 1))][2] if self.t else 1)

    def block(self):
        while self.peek() not in ("", "end", "else", "elseif", "until"):
            if self.peek() in ("return", "break"):
                word = self.take()
                if word == "break" and not self.loops:
                    self.fail()
                if word == "return" and self.peek() not in ("", "end", "else", "elseif", "until", ";"):
                    self.explist()
                self.opt(";")
                return
            self.statement()
            self.opt(";")      # Lua 5.1 kennt keine leere Anweisung: nur einer, nur dahinter

    def loop(self):
        self.loops += 1
        self.block()
        self.loops -= 1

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
            self.loop()
            self.take("end")
        elif v == "do":
            self.take()
            self.block()
            self.take("end")
        elif v == "for":
            self.take()
            self.take("<n>")
            if self.opt("="):
                self.expr()
                self.take(",")
                self.expr()
                if self.opt(","):
                    self.expr()
            else:
                while self.opt(","):
                    self.take("<n>")
                self.take("in")
                self.explist()
            self.take("do")
            self.loop()
            self.take("end")
        elif v == "repeat":
            self.take()
            self.loop()
            self.take("until")
            self.expr()
        elif v == "function":
            self.take()
            self.take("<n>")
            while self.opt("."):
                self.take("<n>")
            if self.opt(":"):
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
        outer = self.loops, self.vararg
        self.loops, self.vararg = 0, False
        if self.peek() != ")":
            while True:
                if self.opt("..."):
                    self.vararg = True
                    break
                self.take("<n>")
                if not self.opt(","):
                    break
        self.take(")")
        self.block()
        self.take("end")
        self.loops, self.vararg = outer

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
            # 5.1 lehnt eine Klammer am Zeilenanfang als mehrdeutig ab
            if v == "(" and self.i and self.t[self.i][2] != self.t[self.i - 1][2] + self.t[self.i - 1][1].count("\n"):
                self.fail()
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
        elif v == "..." and not self.vararg:
            self.fail()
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


def _lex_error(text):
    """Was die Zerlegung stillschweigend hinnimmt: offene Zeichenketten und Kommentare, Zahlen wie 3a."""
    for m in api._TOKEN.finditer(text):
        v, bad = m.group(), False
        if m.group("s") is not None:
            body = v[1:-1]
            bad = len(v) < 2 or v[-1] != v[0] or (len(body) - len(body.rstrip("\\"))) % 2 == 1
        elif m.group("lc") is not None or m.group("ls") is not None:
            level = (m.group("lq") if m.group("lc") is not None else m.group("sq"))
            # 5.1 lehnt ein zweites "[[" in "[[ ... ]]" ab
            bad = not v.endswith("]" + level + "]") or (not level and "[[" in v.split("[[", 1)[1])
        elif m.group("d") is not None:
            bad = m.end() < len(text) and (text[m.end()].isalnum() or text[m.end()] in "_.")
        if bad:
            return text.count("\n", 0, m.start()) + 1
    return None


def syntax_error(text):
    """-> Zeilennummer des ersten Syntaxfehlers (Lua 5.1) oder None."""
    if text.startswith("\ufeff"):
        text = text[1:]
    text = text.replace("\r\n", "\n").replace("\r", "\n")     # fuer Lua ist auch ein einzelnes CR ein Umbruch
    bad = _lex_error(text)
    if bad:
        return bad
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
    guard: bool = False      # Absicherung: die Meldung bleibt aus, die Funktion entfaellt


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


def _has_comment(line):
    return any(m.lastgroup in ("c", "lc", "lq") for m in api._TOKEN.finditer(line))


def fix_line(line, finding):
    """-> neue Zeile oder None, wenn keine Regel eindeutig passt."""
    info, name = finding.info, finding.name
    k = info.get("k")
    if finding.state not in (ps.BROKEN, ps.RISK) or finding.via or finding.why == "branch" or _has_comment(line):
        return None
    indent = line[:len(line) - len(line.lstrip())]
    stripped = line.strip()
    # abgesichert wird nur, was sicher entfernt ist
    sure = finding.state == ps.BROKEN and not info.get("seen")
    if k == "event":
        m = re.match(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):(RegisterEvent|RegisterUnitEvent)\(\s*(([\"'])"
                     + re.escape(name) + r"\4[^()]*)\)\s*;?$", stripped)
        if not m or finding.use != "event" or not sure:
            return None
        return f"{indent}pcall({m[1]}.{m[2]}, {m[1]}, {m[3]})"
    if k not in ("removed", "moved", "locked", "vanished", "deprecated") or finding.use != "call":
        return None
    new = info.get("new")
    if new and info.get("exact"):      # Blizzard selbst setzt den alten Namen gleich dem neuen
        pos = _code_chain(line, name)
        return None if pos is None else line[:pos] + new + line[pos + len(name):]
    if k == "removed" and sure and not new and _whole_call(stripped, name):
        return f"{indent}if {_guard(name)} then {stripped} end"
    return None


GUARD_NOTE = N_("Absicherung: Die Fehlermeldung wird verhindert, die Funktion entfällt.")
# "Name-1.0" ist die uebliche Benennung eingebetteter Bibliotheken
_EMBEDDED = re.compile(r"^(lib.*|externals?|embeds?|ace3|herebedragons.*|.*-\d+\.\d+(\.lua)?)$", re.I)
_NOTICE = re.compile(r"copyright|©|\(c\)\s*\d{4}|licen[cs]|all\s+rights|spdx", re.I)
_BARRED = re.compile(r"do\s+not|don'?t\s|not\s+(be\s+)?(allowed|permitted)|prohibit|forbid|permission|redistribut|"
                     r"personal\s+use|reserved|nicht\s+(erlaubt|gestattet|ändern|verändern)|verboten", re.I)
_SPDX_LINE = re.compile(r"^\W*SPDX-License-Identifier:\s*(\S+)\s*\W*$", re.I)
HEAD_LINES = 60


def foreign_file(data, license_name):
    """Gehoert der Inhalt womoeglich jemand anderem als dem Addon (Bibliothek, eigener Vermerk)? Unklar = ja."""
    text = data.decode("utf-8", "replace")
    if "NewLibrary" in text:
        return True
    for m in api._TOKEN.finditer(text):
        if m.lastgroup not in ("c", "lc", "lq"):
            continue
        first = text.count("\n", 0, m.start())
        for k, line in enumerate(m.group().split("\n")):
            line = line.strip().lstrip("-[= ")
            spdx = _SPDX_LINE.match(line)
            if spdx and _SPDX.get(spdx[1].lower()) == license_name:
                continue
            if _NOTICE.search(line) or first + k < HEAD_LINES and _BARRED.search(line):
                return True
    return False


def safe_file(addons_dir, folder, rel):
    """-> Pfad einer Datei, die wirklich zum Addon folder gehoert und geaendert werden darf, sonst None."""
    addons_dir = Path(addons_dir)
    parts = rel.split("/")
    if (len(parts) < 2 or parts[0] != folder or "\\" in rel or os.path.isabs(rel)
            or any(p in ("", ".", "..") for p in parts)):
        return None
    try:
        cur = addons_dir
        for i, part in enumerate(parts):
            cur = cur / part
            if cur.is_symlink():
                return None
            # eingebettete Bibliotheken und Ordner mit eigener Lizenz deckt die Lizenz des Addons nicht ab
            if i and _EMBEDDED.match(part):
                return None
            if 0 < i < len(parts) - 1 and any(_OTHER_LICENSE.match(n) or n.lower().endswith(".toc")
                                              for n in os.listdir(cur)):
                return None
        if not stat.S_ISREG(os.lstat(cur).st_mode):
            return None
        return cur if cur.resolve() == addons_dir.resolve().joinpath(*parts) else None
    except OSError:
        return None


def _read_lines(path):
    text = path.read_bytes().decode("utf-8", errors="surrogateescape")
    return text, text.split("\n")


def plan(addons_dir, result):
    """Alle eindeutigen Reparaturen eines Addon-Ordners. Ohne freie Lizenz: keine."""
    addons_dir = Path(addons_dir)
    license_name = license_of(addons_dir / result.folder)
    if not license_name:
        return []
    fixes, seen, texts = [], set(), {}
    for f in result.findings:
        if (f.file, f.line) in seen or not f.file.lower().endswith(".lua"):
            continue
        if f.file not in texts:
            path = safe_file(addons_dir, result.folder, f.file)
            try:
                if path and foreign_file(path.read_bytes(), license_name):
                    path = None
                texts[f.file] = _read_lines(path) if path else ("", [])
            except OSError:
                texts[f.file] = ("", [])
        lines = texts[f.file][1]
        if not 0 < f.line <= len(lines):
            continue
        old = lines[f.line - 1].rstrip("\r")
        new = fix_line(old, f)
        if new and new != old:
            seen.add((f.file, f.line))
            guard = not (f.info.get("exact") and f.info.get("new") and f.use == "call")
            fixes.append(Fix(result.folder, f.file, f.line, old, new, f.name, guard))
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
        mine = [f for f in fixes if f.file == rel]
        path = safe_file(addons_dir, mine[0].folder, rel)
        if path is None:
            raise OSError(_("Diese Datei wird nicht verändert: {file}").format(file=rel))
        text = _read_lines(path)[0]
        new = _patched(text, mine)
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


def _release_backups(mgr):
    """Gibt Saetze frei, deren Reparatur nicht mehr aktiv ist (zurueckgenommen oder vom Update ersetzt)."""
    needed = {rec["backup"] for rec in applied(mgr).values()}
    for mark in Path(mgr.paths.backups).glob("*/" + KEEP_MARK):
        if mark.parent.name not in needed and mgr._mine(mark.parent):
            mark.unlink(missing_ok=True)


def _fail(message):
    return Result("patchfix", _("Patch-Reparatur"), False, message)


def _blocked(mgr, wow_ok):
    """Meldung, wenn wegen WoW nichts geschrieben werden darf, sonst None."""
    running = mgr.wow_running()
    if running:
        return _("WoW läuft. Bitte zuerst beenden.")
    if running is None and not wow_ok:
        return _("Ob WoW läuft, ist hier nicht feststellbar. Zur Sicherheit wird nichts geändert.")
    return None


def apply(mgr, fixes, wow_ok=False):
    """Spielt die Reparaturen ein. Die betroffenen Addon-Ordner kommen vorher in einen Sicherungssatz.
    wow_ok: der Nutzer hat bestaetigt, dass WoW beendet ist (wo es sich nicht feststellen laesst)."""
    if not fixes:
        return _fail(_("Nichts zu reparieren."))
    blocked = _blocked(mgr, wow_ok)
    if blocked:
        return _fail(blocked)
    folders = sorted({f.folder for f in fixes})
    done = applied(mgr)
    for folder in folders:
        if (mgr.addons_dir / folder).is_symlink():
            return _fail(_("{folder} ist nur verknüpft und wird nicht verändert.").format(folder=folder))
        if not license_of(mgr.addons_dir / folder):
            return _fail(_("{folder} hat keine freie Lizenz und wird nicht verändert.").format(folder=folder))
        if folder in done:      # sonst ginge der Stand vor der ersten Reparatur verloren
            return _fail(_("Für {folder} ist schon eine Reparatur eingespielt. Nimm sie zuerst zurück.")
                         .format(folder=folder))
    with mgr._apply_lock:
        written = {}
        try:
            paths, before, changed = {}, {}, {}
            for rel in sorted({f.file for f in fixes}):
                mine = [f for f in fixes if f.file == rel]
                path = safe_file(mgr.addons_dir, mine[0].folder, rel)
                if path is None or foreign_file(path.read_bytes(), license_of(mgr.addons_dir / mine[0].folder)):
                    raise OSError(_("Diese Datei wird nicht verändert: {file}").format(file=rel))
                paths[rel], before[rel] = path, path.read_bytes()
                new = _patched(before[rel].decode("utf-8", errors="surrogateescape"), mine)
                if syntax_error(new) is not None:
                    raise OSError(_("Die Reparatur wäre kein gültiges Lua: {file}").format(file=rel))
                changed[rel] = new.encode("utf-8", errors="surrogateescape")
            bdir = mgr._new_backup_dir()
            for folder in folders:
                shutil.copytree(mgr.addons_dir / folder, bdir / folder, symlinks=True)
            for rel, raw in before.items():
                copy = bdir / rel
                if copy.is_symlink() or copy.read_bytes() != raw:
                    raise OSError(_("Die Sicherung ist unvollständig. Nichts wurde geändert."))
            data = api._load_json(_store(mgr))
            store = data.setdefault(str(mgr.addons_dir), {})
            # Vor dem Schreiben merken, damit auch ein abgebrochener Lauf zuruecknehmbar bleibt
            for folder in folders:
                store[folder] = {"backup": bdir.name, "files": {}, "orig": {}}
            for rel, raw in changed.items():
                rec = store[rel.split("/")[0]]
                rec["files"][rel], rec["orig"][rel] = _sha(raw), _sha(before[rel])
            api._save_json(_store(mgr), data)
            _release_backups(mgr)
            (bdir / KEEP_MARK).write_text("", "utf-8")     # nicht von neueren Sicherungen verdraengen lassen
            for rel, raw in changed.items():
                if paths[rel].read_bytes() != before[rel]:
                    raise OSError(_("Die Datei hat sich inzwischen geändert: {file}").format(file=rel))
                _write_bytes(paths[rel], raw)
                written[paths[rel]] = before[rel]
            mgr._prune_backups()
        except OSError as e:
            stuck = []
            for path, raw in written.items():
                try:
                    _write_bytes(path, raw)
                except OSError:
                    stuck.append(path.relative_to(mgr.addons_dir).as_posix())
            if stuck:
                return _fail(_("Die Reparatur ist fehlgeschlagen und ließ sich nicht ganz zurückrollen. Noch geändert: "
                               "{files}. Wähle „Reparatur zurücknehmen“ oder kopiere die Dateien aus der Sicherung "
                               "{backup} zurück. Ursache: {error}")
                             .format(files=", ".join(stuck), backup=bdir, error=e))
            return _fail(str(e))
    text = ngettext("1 Stelle repariert.", "{n} Stellen repariert.", len(fixes)).format(n=len(fixes))
    if any(f.guard for f in fixes):
        text += " " + _(GUARD_NOTE)
    return Result("patchfix", _("Patch-Reparatur"), True, text, bdir.name)


def undo(mgr, folder, wow_ok=False):
    """Stellt den Stand vor der Reparatur wieder her. Erfolg nur, wenn jede Datei byte-gleich zurueck ist."""
    if folder not in applied(mgr):
        return _fail(_("Es gibt nichts zurückzunehmen."))
    blocked = _blocked(mgr, wow_ok)
    if blocked:
        return _fail(blocked)
    data = api._load_json(_store(mgr))
    rec = data[str(mgr.addons_dir)][folder]
    source = mgr.paths.backups / rec["backup"]
    with mgr._apply_lock:
        try:
            restore, other = [], []
            for rel, sha in rec["files"].items():
                path = safe_file(mgr.addons_dir, folder, rel)
                orig = rec.get("orig", {}).get(rel)
                now = _sha(path.read_bytes()) if path else None
                if now is not None and now == orig:
                    continue
                if now != sha:
                    other.append(rel)
                    continue
                copy = source / rel
                if not copy.is_file() or _sha(copy.read_bytes()) != orig:
                    return _fail(_("Die Sicherung ist nicht mehr da. Installiere das Addon neu."))
                restore.append((path, copy.read_bytes()))
            for path, raw in restore:
                _write_bytes(path, raw)
                if path.read_bytes() != raw:
                    raise OSError(_("Die Datei ließ sich nicht wiederherstellen: {file}").format(file=path.name))
            data[str(mgr.addons_dir)].pop(folder)
            api._save_json(_store(mgr), data)
            _release_backups(mgr)
        except OSError as e:
            return _fail(str(e))
    if other:
        return _fail(_("Nicht vollständig zurückgenommen. Seit der Reparatur geändert und unverändert gelassen: {files}")
                     .format(files=", ".join(other)))
    return Result("patchfix", _("Patch-Reparatur"), True, _("Reparatur zurückgenommen."))

"""Liest einzelne Tabellen aus einem MySQL-Dump (.sql oder .sql.gz), nur Standardbibliothek."""
from __future__ import annotations

import gzip
import re

_TOKEN = re.compile(r"'((?:[^'\\]|\\.|'')*)'|(NULL)|([-+0-9.eE]+)|([(),;])")
_ESC = re.compile(r"\\(.)|''")


def _unescape(s: str) -> str:
    return _ESC.sub(lambda m: "'" if m.group(1) is None else {"n": "\n", "r": "\r", "t": "\t", "0": ""}.get(
        m.group(1), m.group(1)), s)


def _number(s: str):
    try:
        return int(s)
    except ValueError:
        return float(s)


def tables(path, wanted):
    """-> {Tabelle: [dict je Zeile]} fuer die Tabellen in wanted."""
    wanted = set(wanted)
    cols, out = {}, {t: [] for t in wanted}
    create = insert = None
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            if create:
                s = line.lstrip()
                if s.startswith("`"):
                    cols[create].append(s.split("`")[1])
                elif s.startswith(")"):
                    create = None
                continue
            if insert is None:
                m = re.match(r"(CREATE TABLE|INSERT INTO|REPLACE INTO) `(\w+)`", line)
                if not m or m.group(2) not in wanted:
                    continue
                if m.group(1) == "CREATE TABLE":
                    create = m.group(2)
                    cols[create] = []
                    continue
                insert = (m.group(2), [])
                pos = line.find("VALUES")
                line = line[pos + 6:] if pos >= 0 else ""
            name, row = insert
            depth = 1 if row else 0
            for m in _TOKEN.finditer(line):
                text, null, num, punct = m.groups()
                if punct == "(":
                    depth = 1
                    row.clear()
                elif punct == ")":
                    if row:
                        out[name].append(dict(zip(cols[name], row)))
                    row.clear()
                    depth = 0
                elif punct == ";" and not depth:
                    insert = None
                    break
                elif punct:
                    continue
                elif depth:
                    row.append(_unescape(text) if text is not None else None if null else _number(num))
    missing = [t for t in wanted if t not in cols]
    if missing:
        raise ValueError("Tabellen fehlen im Dump: " + ", ".join(sorted(missing)))
    return out

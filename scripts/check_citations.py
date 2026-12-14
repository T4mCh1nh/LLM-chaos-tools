"""Check that docs/references.bib and the citations in docs/*.md agree (LC-002).

docs/references.bib is the single bibliography for the docs and the capstone reports.
The docs cite an entry by writing its key in square brackets, for example
``[basiri2016chaos]``. A key is lowercase letters and digits and contains a year.

What ``--check`` (the default, run by ``make docs-check``) reports:

* a malformed BibTeX file or a duplicate key;
* an entry without author, title, a four-digit year, or a doi or https url (every entry
  must point at the page that was opened to verify it);
* a key cited in docs/*.md that has no entry, and an entry that nothing cites;
* an unverified-reference marker (the warning sign) left in the background doc;
* a "References" list in the background doc that does not match the bibliography.

``--write`` regenerates that list between the two marker comments. Standard library
only, like scripts/check_layers.py.

Usage:
    uv run python scripts/check_citations.py            # check
    uv run python scripts/check_citations.py --write    # regenerate the References list

Exit status: 0 when everything agrees, 1 on a problem, 2 on a usage error.
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
BIB_NAME = "references.bib"
BACKGROUND = "01-background-related-work.md"
UNVERIFIED = "\u26a0"  # the warning sign that marked unverified references

START = (
    "<!-- references:start (generated from docs/references.bib by "
    "`uv run python scripts/check_citations.py --write`; do not edit by hand) -->"
)
END = "<!-- references:end -->"

REQUIRED = ("author", "title", "year")
CITE_RE = re.compile(r"(?<![\[!\w])\[([a-z][a-z0-9]*\d{4}[a-z0-9]*)\](?![(\[:])")
FENCE_RE = re.compile(r"^(```|~~~).*?^\1[ \t]*$", re.S | re.M)
CODE_RE = re.compile(r"`[^`\n]*`")
ENTRY_RE = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,")
FIELD_RE = re.compile(r"\s*([A-Za-z][\w-]*)\s*=\s*")
DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
YEAR_RE = re.compile(r"^\d{4}$")
ACCENTS = {"'": "\u0301", "`": "\u0300", '"': "\u0308", "^": "\u0302", "~": "\u0303"}
ACCENT_RE = re.compile(r"\{?\\(['`\"^~])\{?([A-Za-z])\}?\}?")


class BibError(ValueError):
    """The bibliography cannot be parsed."""


@dataclass(frozen=True)
class Problem:
    """One disagreement between the bibliography and the docs."""

    where: str
    message: str

    def format(self) -> str:
        return f"{self.where}: {self.message}"


@dataclass
class Entry:
    """One BibTeX entry. Field names are lowercased; values keep their braces."""

    kind: str
    key: str
    line: int
    fields: dict[str, str] = field(default_factory=dict)


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _read_value(text: str, pos: int) -> tuple[str, int]:
    """Read one field value starting at ``pos``; return it and the position after it."""
    if pos >= len(text):
        raise BibError(f"line {_line_of(text, pos)}: missing field value")
    opener = text[pos]
    if opener == "{":
        depth, i = 0, pos
        while i < len(text):
            if text[i] == "{" and text[i - 1] != "\\":
                depth += 1
            elif text[i] == "}" and text[i - 1] != "\\":
                depth -= 1
                if depth == 0:
                    return text[pos + 1 : i], i + 1
            i += 1
        raise BibError(f"line {_line_of(text, pos)}: unbalanced braces in a field value")
    if opener == '"':
        end = text.find('"', pos + 1)
        if end < 0:
            raise BibError(f"line {_line_of(text, pos)}: unterminated quoted value")
        return text[pos + 1 : end], end + 1
    m = re.match(r"[\w.-]+", text[pos:])
    if not m:
        raise BibError(f"line {_line_of(text, pos)}: cannot read a field value")
    return m.group(0), pos + m.end()


def parse_bib(text: str) -> list[Entry]:
    """Parse the subset of BibTeX this project uses: ``@kind{key, name = {value}, ...}``.

    Lines that start with ``%`` are comments. ``@comment``, ``@string`` and
    ``@preamble`` are not supported, so they are reported as errors.
    """
    text = re.sub(r"(?m)^[ \t]*%.*$", "", text)
    entries: list[Entry] = []
    pos = 0
    while True:
        at = text.find("@", pos)
        if at < 0:
            return entries
        m = ENTRY_RE.match(text, at)
        if not m:
            raise BibError(f"line {_line_of(text, at)}: expected '@kind{{key,'")
        kind = m.group(1).lower()
        if kind in {"comment", "string", "preamble"}:
            raise BibError(f"line {_line_of(text, at)}: @{kind} is not supported")
        entry = Entry(kind, m.group(2), _line_of(text, at))
        pos = m.end()
        while True:
            rest = text[pos:].lstrip()
            pos = len(text) - len(rest)
            if rest.startswith("}"):
                pos += 1
                break
            fm = FIELD_RE.match(text, pos)
            if not fm:
                raise BibError(f"line {_line_of(text, pos)}: expected 'name = value' or '}}'")
            value, pos = _read_value(text, fm.end())
            entry.fields[fm.group(1).lower()] = " ".join(value.split())
            rest = text[pos:].lstrip()
            pos = len(text) - len(rest)
            if rest.startswith(","):
                pos += 1
        entries.append(entry)


def plain(value: str) -> str:
    """Turn a BibTeX value into display text: accents resolved, braces dropped."""
    value = ACCENT_RE.sub(lambda m: m.group(2) + ACCENTS[m.group(1)], value)
    value = value.replace("{", "").replace("}", "").replace("--", "\u2013")
    return unicodedata.normalize("NFC", value)


def authors(value: str) -> str:
    """Short author list: ``A``, ``A and B``, or ``A et al.`` (surnames only)."""
    names = [n.strip() for n in re.split(r"\s+and\s+", value) if n.strip()]
    surnames: list[str] = []
    for name in names:
        if name.startswith("{") and name.endswith("}"):  # an organisation, kept whole
            surnames.append(plain(name))
        elif name == "others":
            surnames.append("others")
        else:
            surnames.append(plain(name.split(",")[0] if "," in name else name.split()[-1]))
    if not surnames:
        return ""
    if len(surnames) >= 3 or "others" in surnames:
        return f"{surnames[0]} et al."
    return " and ".join(surnames)


def _sentence(text: str) -> str:
    return text if text.endswith((".", "?", "!")) else f"{text}."


def render(entries: Iterable[Entry]) -> str:
    """Render the References list (Markdown) that goes between the markers."""
    lines: list[str] = []
    for e in sorted(entries, key=lambda e: e.key):
        f = e.fields
        venue = f.get("journal") or f.get("booktitle") or f.get("howpublished", "")
        names, title = authors(f.get("author", "")), plain(f.get("title", ""))
        parts = [f"**[{e.key}]** {_sentence(names)}", _sentence(title)]
        where = plain(venue)
        if "volume" in f and "journal" in f:
            where += f" {f['volume']}" + (f"({f['number']})" if "number" in f else "")
        if "pages" in f:
            where += f", pp. {plain(f['pages'])}"
        year = f.get("year", "")
        parts.append(f"*{where}*, {year}." if where else f"{year}.")
        links = []
        if "doi" in f:
            links.append(f"[doi:{f['doi']}](https://doi.org/{f['doi']})")
        if "url" in f:
            links.append(f"<{f['url']}>")
        parts.append(" · ".join(links))
        lines.append("- " + " ".join(parts))
    return "\n".join(lines)


def strip_code(text: str) -> str:
    """Blank out fenced and inline code, keeping line numbers."""
    text = FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    return CODE_RE.sub("", text)


def without_generated(text: str) -> str:
    """Drop the generated References block, keeping line numbers."""
    start, end = text.find(START), text.find(END)
    if start < 0 or end < start:
        return text
    block = text[start:end]
    return text[:start] + "\n" * block.count("\n") + text[end:]


def citations(text: str) -> list[tuple[str, int]]:
    """Return ``(key, line)`` for every ``[key]`` citation outside code and the list."""
    body = strip_code(without_generated(text))
    return [(m.group(1), _line_of(body, m.start())) for m in CITE_RE.finditer(body)]


def check_entries(entries: Sequence[Entry], where: str) -> list[Problem]:
    problems: list[Problem] = []
    seen: set[str] = set()
    for e in entries:
        loc = f"{where}:{e.line}"
        if e.key in seen:
            problems.append(Problem(loc, f"duplicate key '{e.key}'"))
        seen.add(e.key)
        for name in REQUIRED:
            if not e.fields.get(name):
                problems.append(Problem(loc, f"'{e.key}' has no {name}"))
        if e.fields.get("year") and not YEAR_RE.match(e.fields["year"]):
            problems.append(Problem(loc, f"'{e.key}' year is not four digits"))
        doi, url = e.fields.get("doi"), e.fields.get("url")
        if not doi and not url:
            problems.append(Problem(loc, f"'{e.key}' needs a doi or url that was checked"))
        if doi and not DOI_RE.match(doi):
            problems.append(Problem(loc, f"'{e.key}' doi '{doi}' is not a bare DOI (10.xxxx/...)"))
        if url and not url.startswith("https://"):
            problems.append(Problem(loc, f"'{e.key}' url must start with https://"))
    return problems


def expected_background(text: str, entries: Sequence[Entry]) -> str | None:
    """Return the background doc with a fresh References list, or None if no markers."""
    start, end = text.find(START), text.find(END)
    if start < 0 or end < start:
        return None
    return f"{text[: start + len(START)]}\n\n{render(entries)}\n\n{text[end:]}"


def check(docs: Path) -> list[Problem]:
    """Check the bibliography in ``docs`` against every Markdown file under it."""
    bib_path, background = docs / BIB_NAME, docs / BACKGROUND

    def rel(path: Path) -> str:
        return path.relative_to(docs.parent).as_posix()

    if not bib_path.is_file():
        return [Problem(rel(bib_path), "missing")]
    try:
        entries = parse_bib(bib_path.read_text(encoding="utf-8"))
    except BibError as exc:
        return [Problem(rel(bib_path), str(exc))]
    problems = check_entries(entries, rel(bib_path))
    keys = {e.key for e in entries}

    cited: set[str] = set()
    for md in sorted(p for p in docs.rglob("*.md") if "site" not in p.relative_to(docs).parts):
        for key, line in citations(md.read_text(encoding="utf-8")):
            cited.add(key)
            if key not in keys:
                problems.append(Problem(f"{rel(md)}:{line}", f"cites [{key}], not in {BIB_NAME}"))
    for e in entries:
        if e.key not in cited:
            problems.append(Problem(f"{rel(bib_path)}:{e.line}", f"'{e.key}' is never cited"))

    if not background.is_file():
        return [*problems, Problem(rel(background), "missing")]
    text = background.read_text(encoding="utf-8")
    for no, row in enumerate(text.splitlines(), 1):
        if UNVERIFIED in row:
            problems.append(Problem(f"{rel(background)}:{no}", "unverified reference marker"))
    fresh = expected_background(text, entries)
    if fresh is None:
        problems.append(Problem(rel(background), "no References markers"))
    elif fresh != text:
        problems.append(Problem(rel(background), "References list is stale: run --write"))
    return problems


def write(docs: Path) -> bool:
    """Regenerate the References list. Return False if the markers are missing."""
    background = docs / BACKGROUND
    text = background.read_text(encoding="utf-8")
    fresh = expected_background(text, parse_bib((docs / BIB_NAME).read_text(encoding="utf-8")))
    if fresh is None:
        return False
    if fresh != text:
        background.write_text(fresh, encoding="utf-8", newline="\n")
    return True


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--docs", type=Path, default=DOCS, help="docs folder (default: docs/)")
    parser.add_argument("--write", action="store_true", help="regenerate the References list")
    args = parser.parse_args(argv)
    docs: Path = args.docs.resolve()
    if not docs.is_dir():
        print(f"not a directory: {docs}", file=sys.stderr)
        return 2
    if args.write:
        try:
            ok = write(docs)
        except BibError as exc:
            print(f"{BIB_NAME}: {exc}", file=sys.stderr)
            return 1
        if not ok:
            print(f"{BACKGROUND}: add the References markers first", file=sys.stderr)
            return 1
    problems = check(docs)
    for p in problems:
        print(p.format())
    if problems:
        print(f"{len(problems)} citation problem(s).")
        return 1
    print(f"Citations OK: {BIB_NAME} matches the docs.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

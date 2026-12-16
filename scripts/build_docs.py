# /// script
# requires-python = ">=3.10"
# dependencies = ["markdown>=3.6", "pygments>=2.18"]
# ///
"""Render docs/**/*.md into a static HTML site under docs/site/.

Markdown is the source of truth (ADR-0005); never edit docs/site/ by hand.

English is the original. Vietnamese translations (LC-056) mirror the English paths
under docs/vi/ (and README.vi.md next to README.md); they are rendered under
docs/site/vi/ with a language switch on every page. Both the build and --check fail
when a translation has no English original, when a pair lacks the switch line that
links one to the other, when a Vietnamese page has a broken relative link, or when its
References list differs from the English one.

Usage:
    uv run scripts/build_docs.py            # build
    uv run scripts/build_docs.py --check    # exit 1 if docs/site/ is stale (CI)
"""

from __future__ import annotations

import argparse
import html
import io
import os
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

import markdown
from pygments.formatters import HtmlFormatter

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SITE = DOCS / "site"
PROJECT = "LLM-Chaos"
VI = "vi"  # folder under docs/ that mirrors the English pages in Vietnamese
LANGS = ("en", VI)
README_EN, README_VI = ROOT / "README.md", ROOT / "README.vi.md"

# (folder relative to docs/, sidebar section title). "" = top-level docs.
SECTIONS: list[tuple[str, str]] = [
    ("", "Project docs"),
    ("adr", "Architecture decisions"),
    ("spikes", "Spikes"),
    ("vibe", "Vibe coding"),
    ("capstone", "Capstone"),
]

# Interface strings per language. Section titles are keyed by SECTIONS folder.
UI: dict[str, dict[str, str]] = {
    "en": {
        "": "Project docs",
        "adr": "Architecture decisions",
        "spikes": "Spikes",
        "vibe": "Vibe coding",
        "capstone": "Capstone",
        "source": "source",
        "generated": "generated, do not edit",
        "missing": "No Vietnamese version yet",
        "fallback": "Not translated yet: English page",
    },
    VI: {
        "": "Tài liệu dự án",
        "adr": "Quyết định kiến trúc",
        "spikes": "Spike",
        "vibe": "Vibe coding",
        "capstone": "Capstone",
        "source": "nguồn",
        "generated": "được sinh tự động, không sửa tay",
        "missing": "Chưa có bản tiếng Việt",
        "fallback": "Chưa dịch: trang tiếng Anh",
    },
}
LANG_LABEL = {"en": "EN", VI: "VI"}

MERMAID_RE = re.compile(r"^```mermaid[ \t]*\r?\n(.*?)^```[ \t]*$", re.S | re.M)
TITLE_RE = re.compile(r"^#\s+(.+?)\s*$", re.M)
HREF_RE = re.compile(r'\b(href|src)="([^"]+)"')
TASK_RE = re.compile(r"<li>(<p>)?\[( |x|X)\]\s")
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
# The first line of a translated pair. The link points at the other language.
SWITCH_RE = re.compile(
    r"^(?:\*\*English\*\* \| \[Tiếng Việt\]\(([^)\s]+)\)"
    r"|\[English\]\(([^)\s]+)\) \| \*\*Tiếng Việt\*\*)[ \t]*\r?\n(?:[ \t]*\r?\n)*"
)
ID_RE = re.compile(r'\bid="([^"]+)"')
REFS_RE = re.compile(r"<!-- references:start.*?<!-- references:end -->", re.S)


@dataclass(frozen=True)
class Page:
    src: Path  # absolute path of the .md file
    rel: PurePosixPath  # relative to docs/, e.g. adr/0001-x.md or vi/adr/0001-x.md
    out: PurePosixPath  # relative to docs/site/, e.g. adr/0001-x.html
    title: str
    folder: str  # SECTIONS key
    lang: str
    key: PurePosixPath  # the same for both languages, e.g. adr/0001-x.md


def out_path(rel: PurePosixPath) -> PurePosixPath:
    name = "index.html" if rel.name.lower() == "readme.md" else f"{rel.stem}.html"
    return rel.parent / name


def plain(text: str) -> str:
    """Strip inline Markdown from a heading for use as a page title."""
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return text.replace("*", "").strip()


def lang_root(lang: str) -> Path:
    return DOCS if lang == "en" else DOCS / lang


def collect() -> list[Page]:
    """All pages, English first, each language in sidebar order."""
    pages: list[Page] = []
    for lang in LANGS:
        root = lang_root(lang)
        for folder, _ in SECTIONS:
            base = root / folder if folder else root
            if not base.is_dir():
                continue
            files = sorted(base.glob("*.md"), key=lambda p: (p.name.lower() != "readme.md", p.name))
            for f in files:
                key = PurePosixPath(f.relative_to(root).as_posix())
                rel = PurePosixPath(f.relative_to(DOCS).as_posix())
                m = TITLE_RE.search(f.read_text(encoding="utf-8"))
                title = plain(m.group(1)) if m else f.stem
                pages.append(Page(f, rel, out_path(rel), title, folder, lang, key))
    return pages


def site_pages(pages: list[Page], lang: str) -> list[Page]:
    """The sidebar of one language: the English order, translated where possible."""
    own = {p.key: p for p in pages if p.lang == lang}
    english = [p for p in pages if p.lang == "en"]
    keys = {p.key for p in english}
    # A translation without an English original still renders; the check reports it.
    return [own.get(p.key, p) for p in english] + [p for p in own.values() if p.key not in keys]


def counterpart(pages: list[Page], page: Page) -> Page | None:
    other = VI if page.lang == "en" else "en"
    return next((p for p in pages if p.lang == other and p.key == page.key), None)


def relpath(target: Path, start: Path) -> str:
    return os.path.relpath(target, start).replace(os.sep, "/")


def protect_mermaid(text: str) -> str:
    def repl(m: re.Match[str]) -> str:
        code = html.escape(m.group(1).rstrip())
        return f'\n\n<div class="mermaid-wrap"><pre class="mermaid">{code}</pre></div>\n\n'

    return MERMAID_RE.sub(repl, text)


def rewrite_links(body: str, page: Page, known: dict[PurePosixPath, PurePosixPath]) -> str:
    out_dir = SITE / page.out.parent

    def repl(m: re.Match[str]) -> str:
        attr, url = m.group(1), html.unescape(m.group(2))
        if SCHEME_RE.match(url) or url.startswith(("#", "/")):
            return m.group(0)
        path, _, frag = url.partition("#")
        if not path:
            return m.group(0)
        target = (page.src.parent / path).resolve()
        try:
            rel_docs = PurePosixPath(target.relative_to(DOCS).as_posix())
        except ValueError:
            rel_docs = None
        if rel_docs is not None and rel_docs in known:
            new = relpath(SITE / known[rel_docs], out_dir)
        else:
            new = relpath(target, out_dir)
            if target.is_dir():
                new += "/"
        if frag:
            new += "#" + frag
        return f'{attr}="{html.escape(new, quote=True)}"'

    return HREF_RE.sub(repl, body)


def render_tasks(body: str) -> str:
    def repl(m: re.Match[str]) -> str:
        checked = " checked" if m.group(2) in "xX" else ""
        p = m.group(1) or ""
        return f'<li class="task">{p}<input type="checkbox" disabled{checked}> '

    return TASK_RE.sub(repl, body)


def nav_html(pages: list[Page], current: Page) -> str:
    out_dir = SITE / current.out.parent
    ui = UI[current.lang]
    parts: list[str] = []
    for folder, _ in SECTIONS:
        items = [p for p in pages if p.folder == folder]
        if not items:
            continue
        title = html.escape(ui[folder])
        parts.append(f'<div class="nav-section"><div class="nav-title">{title}</div><ul>')
        for p in items:
            href = relpath(SITE / p.out, out_dir)
            cls = ' class="active"' if p == current else ""
            tag = ""
            if p.lang != current.lang:
                tag = f' <span class="lang-tag" title="{html.escape(ui["fallback"])}">EN</span>'
            parts.append(f'<li><a{cls} href="{href}">{html.escape(p.title)}{tag}</a></li>')
        parts.append("</ul></div>")
    return "\n".join(parts)


def switch_html(current: Page, other: Page | None) -> str:
    """The EN | VI switch in the top bar."""
    out_dir = SITE / current.out.parent
    cells = []
    for lang in LANGS:
        label = LANG_LABEL[lang]
        if lang == current.lang:
            cells.append(f'<span class="on" aria-current="true">{label}</span>')
        elif other is not None:
            href = relpath(SITE / other.out, out_dir)
            cells.append(f'<a href="{href}" hreflang="{lang}" lang="{lang}">{label}</a>')
        else:
            note = html.escape(UI[current.lang]["missing"])
            cells.append(f'<span class="off" title="{note}">{label}</span>')
    return '<nav class="langs" aria-label="Language">' + "".join(cells) + "</nav>"


def pager_html(pages: list[Page], current: Page) -> str:
    i = pages.index(current)
    out_dir = SITE / current.out.parent
    cells = []
    if i > 0:
        prev = pages[i - 1]
        cells.append(
            f'<a class="prev" href="{relpath(SITE / prev.out, out_dir)}">← {html.escape(prev.title)}</a>'
        )
    else:
        cells.append("<span></span>")
    if i < len(pages) - 1:
        nxt = pages[i + 1]
        cells.append(
            f'<a class="next" href="{relpath(SITE / nxt.out, out_dir)}">{html.escape(nxt.title)} →</a>'
        )
    return "".join(cells)


TEMPLATE = """<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · {project} docs</title>
<link rel="stylesheet" href="{assets}/style.css">
<link rel="stylesheet" href="{assets}/pygments.css">
</head>
<body>
<header class="topbar">
  <a class="brand" href="{home}">{project}<span>docs</span></a>
  <span class="src">{source}: <code>docs/{src}</code> · {generated}</span>
  {switch}
</header>
<div class="layout">
  <nav class="sidebar">{nav}</nav>
  <main class="content">
    <article>{body}</article>
    <footer class="pager">{pager}</footer>
  </main>
  <aside class="toc">{toc}</aside>
</div>
<script type="module">
  if (document.querySelector("pre.mermaid")) {{
    try {{
      const {{ default: mermaid }} = await import("https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs");
      const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
      mermaid.initialize({{ startOnLoad: false, theme: dark ? "dark" : "neutral", securityLevel: "strict" }});
      await mermaid.run({{ querySelector: "pre.mermaid" }});
    }} catch (e) {{
      document.body.classList.add("mermaid-offline");
    }}
  }}
</script>
</body>
</html>
"""

CSS = """:root {
  --bg: #ffffff; --fg: #1d2330; --muted: #5d6677; --line: #e3e7ee; --panel: #f6f8fb;
  --accent: #c2410c; --accent-soft: #fff1e8; --code-bg: #f3f5f8; --link: #1d4ed8;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg: #0f1218; --fg: #e3e7ee; --muted: #9aa3b2; --line: #262c37; --panel: #151a22;
    --accent: #fb923c; --accent-soft: #2a1a10; --code-bg: #161b24; --link: #7aa7ff;
  }
}
* { box-sizing: border-box; }
html { scroll-padding-top: 64px; }
body { margin: 0; background: var(--bg); color: var(--fg);
  font: 16px/1.65 system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif; }
a { color: var(--link); text-decoration: none; }
a:hover { text-decoration: underline; }
.topbar { position: sticky; top: 0; z-index: 10; display: flex; align-items: center; gap: 16px;
  height: 52px; padding: 0 20px; background: var(--bg); border-bottom: 1px solid var(--line); }
.brand { font-weight: 700; font-size: 18px; color: var(--fg); }
.brand span { margin-left: 6px; font-weight: 500; color: var(--accent); }
.topbar .src { margin-left: auto; color: var(--muted); font-size: 13px; }
.layout { display: grid; grid-template-columns: 270px minmax(0, 1fr) 230px; min-height: calc(100vh - 52px); }
.sidebar { position: sticky; top: 52px; height: calc(100vh - 52px); overflow-y: auto;
  padding: 18px 14px; border-right: 1px solid var(--line); background: var(--panel); font-size: 14px; }
.nav-section { margin-bottom: 18px; }
.nav-title { text-transform: uppercase; letter-spacing: .06em; font-size: 11px; font-weight: 700;
  color: var(--muted); margin: 0 8px 6px; }
.sidebar ul { list-style: none; margin: 0; padding: 0; }
.sidebar li a { display: block; padding: 4px 8px; border-radius: 6px; color: var(--fg); }
.sidebar li a:hover { background: var(--line); text-decoration: none; }
.sidebar li a.active { background: var(--accent-soft); color: var(--accent); font-weight: 600; }
.content { padding: 28px 48px 60px; min-width: 0; }
article { max-width: 900px; }
.toc { position: sticky; top: 52px; height: calc(100vh - 52px); overflow-y: auto;
  padding: 24px 16px; font-size: 13px; border-left: 1px solid var(--line); }
.toc::before { content: "On this page"; display: block; font-weight: 700; color: var(--muted);
  text-transform: uppercase; font-size: 11px; letter-spacing: .06em; margin-bottom: 8px; }
.toc ul { list-style: none; margin: 0; padding-left: 10px; }
.toc > div > ul { padding-left: 0; }
.toc li { margin: 3px 0; }
.toc a { color: var(--muted); }
h1, h2, h3, h4 { line-height: 1.3; margin: 1.6em 0 .6em; }
h1 { font-size: 2em; margin-top: .2em; }
h2 { font-size: 1.45em; padding-bottom: .3em; border-bottom: 1px solid var(--line); }
h3 { font-size: 1.15em; }
.headerlink { margin-left: 6px; color: var(--muted); opacity: 0; font-weight: 400; }
h1:hover .headerlink, h2:hover .headerlink, h3:hover .headerlink, h4:hover .headerlink { opacity: 1; }
p, ul, ol, table, pre, blockquote { margin: 0 0 1em; }
code { font: 0.88em/1.5 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  background: var(--code-bg); padding: .12em .35em; border-radius: 4px; }
pre { background: var(--code-bg); padding: 14px 16px; border-radius: 8px; overflow-x: auto;
  border: 1px solid var(--line); }
pre code { background: none; padding: 0; font-size: 13.5px; }
.highlight { background: var(--code-bg) !important; border-radius: 8px; }
.highlight pre { background: transparent; }
blockquote { margin-left: 0; padding: 10px 16px; border-left: 4px solid var(--accent);
  background: var(--accent-soft); border-radius: 0 8px 8px 0; }
blockquote p:last-child { margin-bottom: 0; }
table { border-collapse: collapse; width: 100%; display: block; overflow-x: auto; font-size: 14.5px; }
th, td { border: 1px solid var(--line); padding: 7px 10px; text-align: left; vertical-align: top; }
th { background: var(--panel); font-weight: 600; }
td:first-child { white-space: nowrap; }
tr:nth-child(even) td { background: color-mix(in srgb, var(--panel) 55%, transparent); }
li.task { list-style: none; margin-left: -1.3em; }
li.task input { margin-right: 6px; }
hr { border: 0; border-top: 1px solid var(--line); margin: 2em 0; }
.mermaid-wrap { margin: 0 0 1.2em; padding: 12px; border: 1px solid var(--line); border-radius: 8px;
  background: var(--panel); overflow-x: auto; }
pre.mermaid { background: transparent; border: 0; margin: 0; text-align: center; }
body.mermaid-offline pre.mermaid { text-align: left; white-space: pre; }
body.mermaid-offline .mermaid-wrap::before { content: "Diagram source (Mermaid could not load: offline?)";
  display: block; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
html[lang="vi"] .toc::before { content: "Trên trang này"; }
html[lang="vi"] body.mermaid-offline .mermaid-wrap::before {
  content: "Mã nguồn sơ đồ (không tải được Mermaid: đang offline?)"; }
.langs { display: flex; border: 1px solid var(--line); border-radius: 6px; overflow: hidden;
  font-size: 13px; font-weight: 600; }
.langs > * { padding: 3px 10px; color: var(--muted); }
.langs > * + * { border-left: 1px solid var(--line); }
.langs .on { background: var(--accent-soft); color: var(--accent); }
.langs a:hover { background: var(--line); text-decoration: none; }
.langs .off { opacity: .45; cursor: not-allowed; }
.lang-tag { margin-left: 4px; padding: 0 4px; border: 1px solid var(--line); border-radius: 4px;
  font-size: 10px; font-weight: 600; color: var(--muted); vertical-align: 1px; }
.pager { display: flex; justify-content: space-between; gap: 16px; max-width: 900px;
  margin-top: 48px; padding-top: 16px; border-top: 1px solid var(--line); font-size: 14px; }
@media (max-width: 1200px) { .layout { grid-template-columns: 250px minmax(0, 1fr); } .toc { display: none; } }
@media (max-width: 800px) {
  .layout { grid-template-columns: 1fr; }
  .sidebar { position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--line); }
  .content { padding: 20px; }
  .topbar .src { display: none; }
}
"""


def pygments_css() -> str:
    light = HtmlFormatter(style="default").get_style_defs(".highlight")
    dark = HtmlFormatter(style="monokai").get_style_defs(".highlight")
    return f"{light}\n@media (prefers-color-scheme: dark) {{\n{dark}\n}}\n"


def build(pages: list[Page]) -> dict[Path, str]:
    known = {p.rel: p.out for p in pages}
    sites = {lang: site_pages(pages, lang) for lang in LANGS}
    outputs: dict[Path, str] = {
        SITE / "assets" / "style.css": CSS,
        SITE / "assets" / "pygments.css": pygments_css(),
    }
    for page in pages:
        md = markdown.Markdown(
            extensions=["extra", "toc", "codehilite", "sane_lists"],
            extension_configs={
                "toc": {"permalink": "#", "toc_depth": "2-3"},
                "codehilite": {"guess_lang": False, "css_class": "highlight"},
            },
        )
        source = protect_mermaid(SWITCH_RE.sub("", page.src.read_text(encoding="utf-8"), 1))
        body = render_tasks(rewrite_links(md.convert(source), page, known))
        toc = md.toc if "<li>" in md.toc else ""  # type: ignore[attr-defined]
        toc = rewrite_links(toc, page, known)
        out_dir = SITE / page.out.parent
        site = sites[page.lang]
        ui = UI[page.lang]
        outputs[SITE / page.out] = TEMPLATE.format(
            lang=page.lang,
            title=html.escape(page.title),
            project=PROJECT,
            assets=relpath(SITE / "assets", out_dir),
            home=relpath(SITE / site[0].out, out_dir),
            source=ui["source"],
            generated=ui["generated"],
            switch=switch_html(page, counterpart(pages, page)),
            src=page.rel.as_posix(),
            nav=nav_html(site, page),
            body=body,
            pager=pager_html(site, page),
            toc=toc,
        )
    return outputs


def switch_line(src: Path, other: Path) -> str:
    """The first line a page of a translated pair must start with."""
    link = relpath(other, src.parent)
    if src.name == README_VI.name or src.is_relative_to(DOCS / VI):
        return f"[English]({link}) | **Tiếng Việt**"
    return f"**English** | [Tiếng Việt]({link})"


@cache
def render_plain(src: Path) -> str:
    """A page body as HTML, with the heading ids the site uses (for link checks)."""
    text = protect_mermaid(src.read_text(encoding="utf-8"))
    return str(markdown.markdown(text, extensions=["extra", "toc", "sane_lists"]))


def broken_links(src: Path, generated: set[Path]) -> Iterable[str]:
    """Relative links in a Markdown file that point at no file, or at no anchor of a page."""
    for m in HREF_RE.finditer(render_plain(src)):
        url = html.unescape(m.group(2))
        if SCHEME_RE.match(url) or url.startswith("/"):
            continue
        path, _, frag = url.partition("#")
        target = (src.parent / unquote(path)).resolve() if path else src
        missing = not (target.exists() or target in generated)
        anchored = target.suffix == ".md" and not missing
        if missing or (frag and anchored and frag not in ID_RE.findall(render_plain(target))):
            yield url


def check_translations(pages: list[Page], generated: set[Path]) -> tuple[list[str], int]:
    """Return the problems with the Vietnamese pages and the untranslated count."""
    problems: list[str] = []
    pairs: list[tuple[Path, Path | None]] = [(README_EN, README_VI if README_VI.exists() else None)]
    vi_root = DOCS / VI
    for page in pages:
        if page.lang == "en":
            vi_page = vi_root / page.key
            pairs.append((page.src, vi_page if vi_page.is_file() else None))
    for orphan in sorted(vi_root.rglob("*.md")) if vi_root.is_dir() else []:
        if not (DOCS / orphan.relative_to(vi_root)).is_file():
            problems.append(f"{orphan.relative_to(ROOT).as_posix()}: no English original")

    def where(p: Path) -> str:
        return p.relative_to(ROOT).as_posix()

    for en, vi in pairs:
        en_text = en.read_text(encoding="utf-8")
        if vi is None:
            if SWITCH_RE.match(en_text):
                problems.append(f"{where(en)}: language switch, but no Vietnamese version")
            continue
        vi_text = vi.read_text(encoding="utf-8")
        for src, other, text in ((en, vi, en_text), (vi, en, vi_text)):
            want = switch_line(src, other)
            first = text.split("\n", 1)[0].rstrip()
            if first != want:
                problems.append(f"{where(src)}: first line must be `{want}`")
        en_refs, vi_refs = REFS_RE.findall(en_text), REFS_RE.findall(vi_text)
        if en_refs != vi_refs:
            problems.append(
                f"{where(vi)}: References list differs from {where(en)} (copy it verbatim)"
            )
        for url in broken_links(vi, generated):
            problems.append(f"{where(vi)}: broken link {url}")
    untranslated = sum(1 for _, vi in pairs if vi is None)
    return problems, untranslated


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--check", action="store_true", help="fail if docs/site/ is out of date")
    args = parser.parse_args()
    if isinstance(sys.stdout, io.TextIOWrapper):  # Vietnamese text on a cp1252 console
        sys.stdout.reconfigure(encoding="utf-8")

    pages = collect()
    outputs = build(pages)
    problems, untranslated = check_translations(pages, {p.resolve() for p in outputs})
    for problem in problems:
        print(f"translation: {problem}")
    note = f"{untranslated} English page(s) have no Vietnamese version yet."
    if args.check:
        stale = [
            p
            for p, text in outputs.items()
            if not p.exists() or p.read_text(encoding="utf-8") != text
        ]
        extra = (
            [p for p in SITE.rglob("*") if p.is_file() and p not in outputs]
            if SITE.exists()
            else []
        )
        for p in stale:
            print(f"stale:   {p.relative_to(ROOT)}")
        for p in extra:
            print(f"orphan:  {p.relative_to(ROOT)}")
        if stale or extra:
            print("docs/site is out of date: run `make docs`.")
        if stale or extra or problems:
            return 1
        print(f"docs/site is up to date ({len(outputs)} files). {note}")
        return 0

    if SITE.exists():
        for p in SITE.rglob("*"):
            if p.is_file() and p not in outputs:
                p.unlink()
    for path, text in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Built {len(outputs) - 2} pages into {SITE.relative_to(ROOT)}/. {note}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

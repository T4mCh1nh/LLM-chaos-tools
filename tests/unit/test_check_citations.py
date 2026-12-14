"""Tests for scripts/check_citations.py, the bibliography check of LC-002.

Each case writes a small fake ``docs/`` folder (a .bib file, the background doc and
sometimes another page) and checks what the checker reports.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import check_citations as cc

GOOD_BIB = """% a comment line, ignored
@article{alpha2020thing,
  author  = {Alpha, Ann and Beta, Bob and Gamma, Gil},
  title   = {A {GPU} Thing},
  journal = {Journal of Things},
  volume  = {3},
  number  = {2},
  pages   = {10--20},
  year    = {2020},
  doi     = {10.1000/xyz.1},
}

@misc{delta2021page,
  author       = {{Delta Lab}},
  title        = "A web page",
  howpublished = {Blog},
  year         = 2021,
  url          = {https://example.org/page},
}
"""


def background(body: str = "", refs: str | None = None) -> str:
    """A background doc that cites both entries; ``refs`` replaces the generated list."""
    if refs is None:
        refs = cc.render(cc.parse_bib(GOOD_BIB))
    return (
        "# 01 · Background\n\n"
        f"Things [alpha2020thing] and pages [delta2021page].\n{body}\n"
        f"## References\n\n{cc.START}\n\n{refs}\n\n{cc.END}\n"
    )


def make_docs(root: Path, bib: str = GOOD_BIB, doc01: str | None = None, **pages: str) -> Path:
    docs = root / "docs"
    docs.mkdir()
    (docs / cc.BIB_NAME).write_text(bib, encoding="utf-8")
    (docs / cc.BACKGROUND).write_text(background() if doc01 is None else doc01, encoding="utf-8")
    for name, text in pages.items():
        (docs / f"{name}.md").write_text(text, encoding="utf-8")
    return docs


def messages(docs: Path) -> list[str]:
    return [p.format() for p in cc.check(docs)]


# --------------------------------------------------------------------------- parser


def test_parse_bib_reads_braced_quoted_and_bare_values() -> None:
    entries = cc.parse_bib(GOOD_BIB)

    assert [(e.kind, e.key, e.line) for e in entries] == [
        ("article", "alpha2020thing", 2),
        ("misc", "delta2021page", 13),
    ]
    assert entries[0].fields["title"] == "A {GPU} Thing"
    assert entries[1].fields["title"] == "A web page"
    assert entries[1].fields["year"] == "2021"
    assert entries[1].fields["author"] == "{Delta Lab}"


@pytest.mark.parametrize(
    ("bib", "expected"),
    [
        pytest.param("@article{k2020,\n  title = {open\n", "unbalanced braces", id="braces"),
        pytest.param('@misc{k2020, title = "open}\n', "unterminated quoted", id="quote"),
        pytest.param("@misc{k2020, title = }\n", "cannot read a field value", id="no-value"),
        pytest.param("@misc{k2020, = {x}}\n", "expected 'name = value'", id="no-name"),
        pytest.param("@misc k2020\n", "expected '@kind{key,'", id="no-key"),
        pytest.param("@string{foo = {bar}}\n", "expected '@kind{key,'", id="string-no-key"),
        pytest.param("@comment{k2020, x = {y}}\n", "@comment is not supported", id="comment"),
    ],
)
def test_parse_bib_rejects_malformed_input(bib: str, expected: str) -> None:
    with pytest.raises(cc.BibError, match=expected):
        cc.parse_bib(bib)


# --------------------------------------------------------------------------- formatting


def test_plain_resolves_accents_and_dashes() -> None:
    assert cc.plain(r"{D{\'e}j{\`a}Vu}: x--y") == "D\u00e9j\u00e0Vu: x\u2013y"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Alpha, Ann", "Alpha"),
        ("Ann Alpha and Bob Beta", "Alpha and Beta"),
        ("Alpha, Ann and Beta, Bob and Gamma, Gil", "Alpha et al."),
        ("Alpha, Ann and others", "Alpha et al."),
        ("He, Horace and {Thinking Machines Lab}", "He and Thinking Machines Lab"),
    ],
)
def test_authors_shortens_the_list(value: str, expected: str) -> None:
    assert cc.authors(value) == expected


def test_render_formats_venue_pages_and_links() -> None:
    lines = cc.render(cc.parse_bib(GOOD_BIB)).splitlines()

    assert lines == [
        "- **[alpha2020thing]** Alpha et al. A GPU Thing. "
        "*Journal of Things 3(2), pp. 10\u201320*, 2020. "
        "[doi:10.1000/xyz.1](https://doi.org/10.1000/xyz.1)",
        "- **[delta2021page]** Delta Lab. A web page. *Blog*, 2021. <https://example.org/page>",
    ]


def test_citations_skip_code_links_and_the_generated_list() -> None:
    text = (
        "Cite [alpha2020thing] here.\n"
        "Code `[beta2020x]` and a [link](https://x) and [gamma2020y](#anchor).\n"
        "```text\n[delta2020z]\n```\n"
        "Task [x] and footnote [^1] and a year-less [label].\n"
        f"{cc.START}\n- **[epsilon2020w]**\n{cc.END}\n"
        "Again [alpha2020thing]."
    )

    assert cc.citations(text) == [("alpha2020thing", 1), ("alpha2020thing", 10)]


# --------------------------------------------------------------------------- check


def test_check_accepts_consistent_docs(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, other="See [alpha2020thing].\n")

    assert messages(docs) == []


@pytest.mark.parametrize(
    ("bib", "expected"),
    [
        pytest.param(
            GOOD_BIB.replace("  doi     = {10.1000/xyz.1},\n", ""),
            "docs/references.bib:2: 'alpha2020thing' needs a doi or url that was checked",
            id="no-link",
        ),
        pytest.param(
            GOOD_BIB.replace("{10.1000/xyz.1}", "{https://doi.org/10.1000/xyz.1}"),
            "'alpha2020thing' doi 'https://doi.org/10.1000/xyz.1' is not a bare DOI",
            id="doi-as-url",
        ),
        pytest.param(
            GOOD_BIB.replace("https://example.org", "http://example.org"),
            "'delta2021page' url must start with https://",
            id="http-url",
        ),
        pytest.param(
            GOOD_BIB.replace("  title   = {A {GPU} Thing},\n", ""),
            "'alpha2020thing' has no title",
            id="no-title",
        ),
        pytest.param(
            GOOD_BIB.replace("year         = 2021", "year = {n.d.}"),
            "'delta2021page' year is not four digits",
            id="bad-year",
        ),
        pytest.param(
            GOOD_BIB
            + "@misc{zeta2022x, author = {Z}, title = {T}, year = {2022}, url = {https://z}}\n",
            "docs/references.bib:20: 'zeta2022x' is never cited",
            id="uncited",
        ),
        pytest.param("@misc{k2020, title = }", "docs/references.bib: line 1:", id="malformed"),
    ],
)
def test_check_reports_bibliography_problems(tmp_path: Path, bib: str, expected: str) -> None:
    docs = make_docs(tmp_path, bib=bib)

    found = [m for m in messages(docs) if "References list is stale" not in m]
    assert len(found) == 1, found
    assert expected in found[0]


def test_check_reports_duplicate_keys(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, bib=GOOD_BIB.replace("@misc{delta2021page", "@misc{alpha2020thing"))

    found = [m for m in messages(docs) if "References list is stale" not in m]
    assert found == [
        "docs/references.bib:13: duplicate key 'alpha2020thing'",
        f"docs/{cc.BACKGROUND}:3: cites [delta2021page], not in references.bib",
    ]


def test_check_reports_a_citation_without_entry(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, other="# Other\n\nSee [omega2019q].\n")

    assert messages(docs) == ["docs/other.md:3: cites [omega2019q], not in references.bib"]


def test_check_ignores_the_generated_site(tmp_path: Path) -> None:
    docs = make_docs(tmp_path)
    (docs / "site").mkdir()
    (docs / "site" / "page.md").write_text("[omega2019q]\n", encoding="utf-8")

    assert messages(docs) == []


def test_check_reports_unverified_marker(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, doc01=background(body="A claim \u26a0\n"))

    assert messages(docs) == [f"docs/{cc.BACKGROUND}:4: unverified reference marker"]


def test_check_reports_stale_references(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, doc01=background(refs="- hand-edited"))

    assert messages(docs) == [f"docs/{cc.BACKGROUND}: References list is stale: run --write"]


def test_check_reports_missing_markers(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, doc01="# 01\n\n[alpha2020thing] [delta2021page]\n")

    assert messages(docs) == [f"docs/{cc.BACKGROUND}: no References markers"]


def test_check_reports_missing_files(tmp_path: Path) -> None:
    docs = make_docs(tmp_path)
    (docs / cc.BACKGROUND).unlink()
    assert messages(docs)[-1] == f"docs/{cc.BACKGROUND}: missing"

    (docs / cc.BIB_NAME).unlink()
    assert messages(docs) == ["docs/references.bib: missing"]


# --------------------------------------------------------------------------- write and main


def test_write_regenerates_the_list(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, doc01=background(refs="- hand-edited"))

    assert cc.write(docs) is True
    assert messages(docs) == []
    before = (docs / cc.BACKGROUND).read_text(encoding="utf-8")
    assert cc.write(docs) is True  # idempotent
    assert (docs / cc.BACKGROUND).read_text(encoding="utf-8") == before


def test_main_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    docs = make_docs(tmp_path, doc01=background(refs="- hand-edited"))

    assert cc.main(["--docs", str(docs)]) == 1
    assert "1 citation problem(s)." in capsys.readouterr().out
    assert cc.main(["--docs", str(docs), "--write"]) == 0
    assert cc.main(["--docs", str(docs)]) == 0
    assert cc.main(["--docs", str(tmp_path / "nope")]) == 2


def test_main_write_without_markers_fails(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, doc01="# 01\n")

    assert cc.main(["--docs", str(docs), "--write"]) == 1


def test_main_write_with_broken_bib_fails(tmp_path: Path) -> None:
    docs = make_docs(tmp_path, bib="@misc{k2020, title = }")

    assert cc.main(["--docs", str(docs), "--write"]) == 1


def test_repository_docs_are_consistent() -> None:
    assert [p.format() for p in cc.check(cc.DOCS)] == []

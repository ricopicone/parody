r"""A cross-reference written as a bare key, ``[@go]``, prints as a reference.

System Dynamics writes every section and chapter reference this way
(``[@b4]``, never ``[b4]{.hashref}``), and references exercises by id the same
way (``[@quadrilateral]``). print.lua passed the five pandoc-crossref prefixes
through and sent the box family to ``\cref``, but every OTHER key went to
``\autocite``. biblatex has no entry ``go``, so the PDF printed the raw id in
brackets, "[go]": 184 of them in v0.11.4. The web resolved the same keys all
along, through parody-web's numbering.

A key is a label when the book defines one by that name. Most of the targets
live in another section, and chapter labels are not in any section at all
(main.tex emits them), so the filter cannot learn the set by looking at the one
section it converts. The build takes a census of the whole book first and
hands it over in ``PARODY_LABELS``.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pypandoc
import pytest

from parody.writers.latex import build_pdf

FILTER = Path(__file__).parent.parent / "parody" / "filters" / "print.lua"
PANDOC_FROM = "markdown-markdown_in_html_blocks+raw_tex+tex_math_dollars"


def run(md, census=None, tmp_path=None, mode=None):
    """(stdout, stderr) of print.lua over ``md``; ``census`` is the dict the
    build writes to PARODY_LABELS."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("PARODY_LABELS", "PARODY_LABEL_CENSUS")}
    if census is not None:
        path = tmp_path / "labels.json"
        path.write_text(json.dumps(census), encoding="utf-8")
        env["PARODY_LABELS"] = str(path)
    to = "latex"
    if mode == "census":
        env["PARODY_LABEL_CENSUS"] = "1"
        to = "plain"
    proc = subprocess.run(
        [pypandoc.get_pandoc_path(), "-f", PANDOC_FROM, "-t", to,
         f"--lua-filter={FILTER}", "--wrap=none"],
        input=md, capture_output=True, text=True, env=env, check=True)
    return proc.stdout, proc.stderr


SECTION = """\
## Normal trees {#normal-trees h="go"}

::: {#quadrilateral .exercise h="qd"}
A quadrilateral.
:::

See [@go], and [@Go] begins a sentence. Problem [@quadrilateral] repeats
[@Rowell1997, sec. 2.2].
"""


def test_keys_the_section_defines_are_references():
    out, _ = run(SECTION)
    assert r"\cref{go}" in out, out
    assert r"\Cref{go}" in out, out
    assert r"\cref{quadrilateral}" in out, out
    # the locator as citer always set it (pandoc's no-break space included)
    assert re.search(r"\\autocite\[[^\]]*sec\.\s?2\.2\]\{Rowell1997\}", out), out
    for raw in ("{go}", "{Go}", "{quadrilateral}"):
        assert r"\autocite[]" + raw not in out, out


def test_keys_another_section_defines_come_from_the_census(tmp_path):
    md = "As [@b4] shows, and [@Iu] says, [@Rowell1997] agrees.\n"
    out, _ = run(md, {"labels": ["b4", "iu"], "bibkeys": ["Rowell1997"]},
                 tmp_path)
    assert r"\cref{b4}" in out, out
    assert r"\Cref{iu}" in out, out
    assert r"\autocite[]{Rowell1997}" in out, out


def test_without_a_census_an_unknown_key_is_still_a_citation():
    out, _ = run("See [@doe2020] and [@b4].\n")
    assert r"\autocite[]{doe2020}" in out, out
    assert r"\autocite[]{b4}" in out, out


def test_a_key_that_is_neither_stays_a_citation(tmp_path):
    out, _ = run("See [@zz].\n", {"labels": ["b4"], "bibkeys": []}, tmp_path)
    assert r"\autocite[]{zz}" in out, out


def test_several_labels_group_like_cref(tmp_path):
    out, _ = run("See [@b4; @iu].\n", {"labels": ["b4", "iu"], "bibkeys": []},
                 tmp_path)
    assert r"\cref{b4,iu}" in out, out


def test_a_label_and_a_citation_together(tmp_path):
    out, _ = run("See [@b4; @Rowell1997].\n",
                 {"labels": ["b4"], "bibkeys": ["Rowell1997"]}, tmp_path)
    assert r"\cref{b4}" in out, out
    assert r"\autocite[]{Rowell1997}" in out, out
    assert "{b4,Rowell1997}" not in out


def test_a_typed_key_after_a_bare_one_joins_the_reference(tmp_path):
    # {#eq:x} is pandoc-crossref's, not an element id the census can see; the
    # prefix says what it is
    out, _ = run("See [@b4; @eq:x].\n", {"labels": ["b4"], "bibkeys": []},
                 tmp_path)
    assert r"\cref{b4,eq:x}" in out, out


def test_a_key_that_is_both_stays_a_citation_and_says_so(tmp_path):
    out, err = run("See [@b4].\n", {"labels": ["b4"], "bibkeys": ["b4"]},
                   tmp_path)
    assert r"\autocite[]{b4}" in out, out
    assert "b4" in err and "bibliography" in err, err


def test_a_label_inside_a_box_is_a_reference(tmp_path):
    md = '::: {.infobox title="Note"}\nSee [@b4].\n:::\n'
    out, _ = run(md, {"labels": ["b4"], "bibkeys": []}, tmp_path)
    assert r"\cref{b4}" in out, out


def test_a_label_inside_an_exercise_is_a_reference(tmp_path):
    md = "::: {#x1 .exercise}\nAs in [@b4].\n:::\n"
    out, _ = run(md, {"labels": ["b4"], "bibkeys": []}, tmp_path)
    assert r"\cref{b4}" in out, out


def test_a_prefixed_id_neither_list_knows_is_a_reference_when_labelled(tmp_path):
    # System Dynamics' headings carry ids like lec:graphs2; "has a colon" was
    # never "is a citation" for those either.
    out, _ = run("See [@lec:graphs2].\n",
                 {"labels": ["lec:graphs2"], "bibkeys": ["book:pinker"]},
                 tmp_path)
    assert r"\cref{lec:graphs2}" in out, out
    out, _ = run("See [@book:pinker].\n",
                 {"labels": ["lec:graphs2"], "bibkeys": ["book:pinker"]},
                 tmp_path)
    assert r"\autocite[]{book:pinker}" in out, out


def test_a_phrase_before_the_key_takes_the_number_only(tmp_path):
    # parody-web: "[Chapter @go]" names the kind already, so the reference
    # contributes only its number.
    out, _ = run("[Chapter @go] begins.\n", {"labels": ["go"], "bibkeys": []},
                 tmp_path)
    assert r"Chapter~\ref{go}" in out, out


def test_the_words_around_a_reference_are_typeset_not_pasted(tmp_path):
    # raw, a % would comment out the rest of the line
    out, _ = run("[see @go, at 50%] here.\n", {"labels": ["go"], "bibkeys": []},
                 tmp_path)
    assert r"see~\ref{go}" in out and r"50\%" in out, out


def test_the_census_lists_what_print_labels():
    md = """\
---
hash: fm
id: front-id
---

# Title {#sec-id h="sh"}

## Sub {shortid="short"}

::: {#ex-id .exercise h="eh"}
Body.
:::

![Cap](a.png){#fig-id}

[inline]{.label}
"""
    out, _ = run(md, mode="census")
    got = set(out.split())
    assert {"fm", "front-id", "sec-id", "sh", "short", "ex-id", "eh",
            "fig-id", "inline"} <= got, got


# The build -----------------------------------------------------------------

PARODY_YAML = """\
title: Bare Keys
slug: bare
authors: [Tester]
chapters:
  - slug: one
    title: Chapter One
    hash: o1
    sections: [alpha]
  - slug: two
    title: Chapter Two
    hash: go
    sections: [beta]
"""

ALPHA = """\
---
title: Alpha
hash: aa
---

# Alpha {#alpha h="aa"}

Chapter [@go] has [@b4], and problem [@quadrilateral] repeats [@Rowell1997].
"""

BETA = """\
---
title: Beta
hash: b4
---

# Beta {#beta h="b4"}

::: {#quadrilateral .exercise h="quadrilateral"}
A quadrilateral.
:::
"""

BIB = """\
@book{Rowell1997,
  title = {System Dynamics},
  author = {Rowell, Derek and Wormley, David N.},
  year = {1997},
}
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "bare"
    for ch, name, text in (("one", "alpha", ALPHA), ("two", "beta", BETA)):
        (root / "chapters" / ch).mkdir(parents=True)
        (root / "chapters" / ch / f"{name}.md").write_text(text)
    (root / "parody.yaml").write_text(PARODY_YAML)
    (root / "book.bib").write_text(BIB)
    return root


@pytest.fixture
def no_tex(monkeypatch):
    monkeypatch.setattr("parody.writers.latex.shutil.which", lambda *a, **k: None)


def test_the_build_resolves_keys_defined_elsewhere_in_the_book(project, no_tex):
    build_pdf(project)
    tex = (project / "build" / "print" / "sections" / "one" / "alpha.tex").read_text()
    assert r"\cref{go}" in tex, tex          # a chapter: main.tex labels it
    assert r"\cref{b4}" in tex, tex          # a section in another chapter
    assert r"\cref{quadrilateral}" in tex, tex
    assert r"\autocite[]{Rowell1997}" in tex, tex
    assert "PARODY_LABELS" not in os.environ   # restored after the build

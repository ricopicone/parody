"""The print keeps one option of each variant dimension (print.lua first pass)."""

import json
import os
from contextlib import contextmanager
from pathlib import Path

import pypandoc
import pytest

from parody.cli import main
from parody.publish import publish
from parody.writers.pagemap import write_sidecar

FILTERS = Path(__file__).parent.parent / "parody" / "filters"
PRINT_FROM = "markdown-markdown_in_html_blocks+raw_tex+tex_math_dollars"

SECTION = """\
Before.

::: {.analysis-matlab}
MATLAB-ONLY block [pidtune]{.index}
:::

::: {.analysis-python}
PYTHON-ONLY block
:::

Inline [MATLAB-SPAN]{.analysis-matlab}[PYTHON-SPAN]{.analysis-python} end.
"""

FIGS = """\
::: {.analysis-matlab}
![Plot](a.png){#fig:x}
:::

::: {.analysis-python}
![Plot](a.png){#fig:x}
:::
"""

KEEP_PY = ("analysis-python", "analysis-matlab")


@contextmanager
def variant_env(keep, drop):
    saved = {k: os.environ.get(k) for k in
             ("PARODY_VARIANT_KEEP", "PARODY_VARIANT_DROP")}
    os.environ["PARODY_VARIANT_KEEP"] = keep
    os.environ["PARODY_VARIANT_DROP"] = drop
    try:
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def latex(md, keep="analysis-python", drop="analysis-matlab"):
    with variant_env(keep, drop):
        return pypandoc.convert_text(
            md, "latex", format=PRINT_FROM,
            extra_args=[f"--lua-filter={FILTERS / 'print.lua'}", "--wrap=none"])


def test_print_keeps_selected_option():
    out = latex(SECTION)
    assert "MATLAB-ONLY" not in out and "MATLAB-SPAN" not in out
    assert "PYTHON-ONLY" in out and "PYTHON-SPAN" in out
    assert "analysis-python" not in out


def test_other_option_selected():
    out = latex(SECTION, keep="analysis-matlab", drop="analysis-python")
    assert "MATLAB-ONLY" in out and "PYTHON-ONLY" not in out


def test_index_entry_in_dropped_block_absent():
    assert "pidtune" not in latex(SECTION)
    assert "pidtune" in latex(SECTION, keep="analysis-matlab",
                              drop="analysis-python")


def test_same_figure_id_in_both_options_labelled_once(tmp_path):
    from parody.writers.latex import have_tool, section_to_latex

    assert latex(FIGS).count("\\includegraphics") == 1
    if not have_tool("pandoc-crossref"):
        pytest.skip("pandoc-crossref not installed")
    (tmp_path / "a.png").write_bytes(b"x")
    md = tmp_path / "s.md"
    md.write_text(FIGS)
    with variant_env("analysis-python", "analysis-matlab"):
        section_to_latex(md, tmp_path / "s.tex")
    assert (tmp_path / "s.tex").read_text().count("{fig:x}") == 1


def test_no_variants_env_keeps_everything():
    out = latex(SECTION, keep="", drop="")
    assert "MATLAB-ONLY" in out and "PYTHON-ONLY" in out


def test_extra_classes_survive_unwrap_rules():
    md = "::: {.analysis-python .solutions-only}\nPYBODY\n:::\n"
    out = latex(md)
    assert "PYBODY" in out and "analysis-python" not in out
    assert "\\ifdefined\\issolution" in out


# --- build_pdf / print_env / CLI / publish ---------------------------------

YAML = """\
title: V Test
slug: v-test
authors: [Tester]
schema: 2
variants:
  analysis:
    label: Analysis
    options: {matlab: MATLAB, python: Python}
    default: matlab
chapters:
  - slug: one
    title: Chapter One
    sections: [alpha]
"""


def _book(root, yaml=YAML):
    (root / "chapters" / "one").mkdir(parents=True)
    (root / "parody.yaml").write_text(yaml)
    (root / "chapters" / "one" / "alpha.md").write_text(
        "---\ntitle: Alpha\nslug: alpha\n---\n\n# Alpha\n\nBody.\n")
    return root


def test_print_env_sets_keep_and_drop(tmp_path):
    from parody.config import load_project
    from parody.writers.latex import print_env

    book = _book(tmp_path / "v-test")
    project = load_project(book)
    build = tmp_path / "b"
    build.mkdir()
    with print_env(project, book, build, "blank", project.meta,
                   variants={"analysis": "python"}):
        assert os.environ["PARODY_VARIANT_KEEP"] == "analysis-python"
        assert os.environ["PARODY_VARIANT_DROP"] == "analysis-matlab"
    assert "PARODY_VARIANT_KEEP" not in os.environ or \
        os.environ["PARODY_VARIANT_KEEP"] != "analysis-python"
    with print_env(project, book, build, "blank", project.meta):
        assert os.environ["PARODY_VARIANT_KEEP"] == "analysis-matlab"


def test_print_env_empty_without_variants(tmp_path):
    from parody.config import load_project
    from parody.writers.latex import print_env

    book = _book(tmp_path / "plain", YAML.split("variants:")[0]
                 + "chapters:" + YAML.split("chapters:")[1])
    project = load_project(book)
    build = tmp_path / "b"
    build.mkdir()
    with print_env(project, book, build, "blank", project.meta):
        assert os.environ["PARODY_VARIANT_KEEP"] == ""
        assert os.environ["PARODY_VARIANT_DROP"] == ""


def test_cli_pdf_variant_flag(tmp_path, monkeypatch, capsys):
    book = _book(tmp_path / "v-test")
    calls = []
    monkeypatch.setattr("parody.writers.latex.build_pdf",
                        lambda *a, **kw: calls.append(kw))
    assert main(["pdf", str(book), "--no-execute",
                 "--variant", "analysis=python"]) == 0
    assert calls[0]["variants"] == {"analysis": "python"}
    assert main(["pdf", str(book), "--no-execute",
                 "--variant", "analysis=octave"]) == 1
    out = capsys.readouterr().out
    assert "✗" in out and "matlab, python" in out


def _fake_pdf(monkeypatch):
    calls = []

    def fake(project_dir, output_pdf=None, **kw):
        calls.append({"output_pdf": Path(output_pdf), **kw})
        Path(output_pdf).parent.mkdir(parents=True, exist_ok=True)
        Path(output_pdf).write_bytes(b"%PDF-1.7\n")
        return Path(output_pdf)

    monkeypatch.setattr("parody.publish.build_pdf", fake)
    return calls


def test_publish_names_non_default_variant(tmp_path, monkeypatch):
    book = _book(tmp_path / "v-test")
    calls = _fake_pdf(monkeypatch)
    publish(book, tmp_path / "out", convert_jupytext=False, pdf_only=True,
            variants={"analysis": "python"})
    assert calls[0]["output_pdf"].name == "v-test.analysis-python.pdf"
    assert calls[0]["variants"] == {"analysis": "python"}
    assert calls[0]["build_dir"].name == "print.analysis-python"


def test_publish_default_variant_keeps_plain_name(tmp_path, monkeypatch):
    book = _book(tmp_path / "v-test")
    calls = _fake_pdf(monkeypatch)
    publish(book, tmp_path / "out", convert_jupytext=False, pdf_only=True)
    assert calls[0]["output_pdf"].name == "v-test.pdf"
    assert calls[0]["build_dir"].name == "print"


def test_sidecar_records_variants(tmp_path, monkeypatch):
    monkeypatch.setattr("parody.writers.pagemap.pdf_page_count", lambda p: 3)
    pdf = tmp_path / "b.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")
    side = write_sidecar(pdf, {}, variants={"analysis": "python"})
    assert json.loads(side.read_text())["variants"] == {"analysis": "python"}
    side = write_sidecar(pdf, {})
    assert "variants" not in json.loads(side.read_text())


def test_publish_non_default_variant_leaves_default_artifact(tmp_path, monkeypatch):
    book = _book(tmp_path / "v-test")
    calls = _fake_pdf(monkeypatch)
    out = tmp_path / "out"
    publish(book, out, convert_jupytext=False, pdf_only=False)
    artifact = out / "v-test.json"
    before = artifact.read_bytes()
    written = publish(book, out, convert_jupytext=False,
                      variants={"analysis": "python"})
    assert artifact.read_bytes() == before
    assert [p.name for p in written] == ["v-test.analysis-python.pdf"]
    publish(book, out, convert_jupytext=False, skip_pdf=True,
            variants={"analysis": "python"})
    assert artifact.read_bytes() == before
    assert len(calls) == 2


def test_build_pdf_default_output_name_has_variant_suffix(tmp_path, monkeypatch):
    from parody.writers import latex as L

    book = _book(tmp_path / "v-test")
    made = tmp_path / "made.pdf"
    made.write_bytes(b"%PDF-1.7\n")
    monkeypatch.setattr(L, "run_latexmk", lambda *a, **k: made)
    monkeypatch.setattr(L, "_report_log_problems", lambda *a, **k: None)
    assert L.build_pdf(book, pagemap=False).name == "v-test.pdf"
    assert L.build_pdf(book, pagemap=False,
                       variants={"analysis": "python"}).name == \
        "v-test.analysis-python.pdf"
    assert L.build_pdf(book, pagemap=False, solutions=True,
                       variants={"analysis": "python"}).name == \
        "v-test-solutions.analysis-python.pdf"

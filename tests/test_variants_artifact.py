"""Variants in the web artifact: both options kept, dimensions declared."""

import pytest
import yaml

from parody.build import build_project
from parody.cli import main
from parody.variants import environment_with_variant_class

from test_editions import write_project, write_section
from test_staff_only import web

DECL = {"analysis": {"label": "Analysis",
                     "options": {"matlab": "MATLAB", "python": "Python"},
                     "default": "matlab"}}

BLOCKS = ("::: {.analysis-matlab}\nM.\n:::\n\n"
          "::: {.analysis-python}\nP.\n:::\n")


def project(tmp_path, bodies, declare=True):
    d = write_project(tmp_path, editions=None, with_versioning=False)
    meta = yaml.safe_load((d / "parody.yaml").read_text())
    meta["schema"] = 2
    if declare:
        meta["variants"] = DECL
    (d / "parody.yaml").write_text(yaml.safe_dump(meta))
    slugs = []
    for i, body in enumerate(bodies):
        write_section(d, "introduction", f"s{i}", body)
        slugs.append(f"s{i}")
    meta["chapters"][0]["sections"] = slugs
    (d / "parody.yaml").write_text(yaml.safe_dump(meta))
    return d


def build(tmp_path, bodies, declare=True):
    d = project(tmp_path, bodies, declare)
    out = tmp_path / "a.json"
    art = build_project(d, out, convert_jupytext=False)
    return art, out


def sections(art):
    return {s["slug"]: s for c in art["chapters"] for s in c["sections"]}


def test_web_keeps_both_options():
    h = web(BLOCKS)
    assert '<div class="analysis-matlab">' in h
    assert '<div class="analysis-python">' in h
    assert '<span class="analysis-python">x</span>' in web("[x]{.analysis-python}\n")


def test_artifact_declares_variants_and_section_dimensions(tmp_path):
    art, _ = build(tmp_path, [BLOCKS, "Plain."])
    assert art["variants"] == DECL
    s = sections(art)
    assert s["s0"]["variants"] == ["analysis"]
    assert "variants" not in s["s1"]


def test_book_without_variants_unchanged(tmp_path):
    art, _ = build(tmp_path, [BLOCKS], declare=False)
    assert "variants" not in art
    assert all("variants" not in s for s in sections(art).values())


def test_variant_class_on_environment_is_an_error(tmp_path):
    body = '::: {.infobox .analysis-python title="X"}\nHi.\n:::\n'
    with pytest.raises(Exception) as e:
        build(tmp_path, [body])
    assert "s0.md" in str(e.value) and "own div" in str(e.value)


def test_environment_check_returns_line_and_message():
    md = 'Text\n\n::: {.example .analysis-matlab}\nx\n:::\n\n::: {.analysis-matlab}\n:::\n'
    found = environment_with_variant_class(md, ["analysis-matlab"])
    assert [n for n, _ in found] == [3]
    assert "put .analysis-matlab on its own div around the example" in found[0][1]


def dup(a, b):
    return (f"::: {{.analysis-matlab}}\n![A](x.png){{#fig:one}}\n:::\n\n"
            f"::: {{.analysis-{a}}}\n![B](x.png){{#fig:one}}\n:::\n") if b else ""


def test_duplicate_id_across_options_not_warned(tmp_path, capsys):
    build(tmp_path, [dup("python", True)])
    assert "declared" not in capsys.readouterr().err


def test_duplicate_id_same_option_warned(tmp_path, capsys):
    build(tmp_path, [dup("matlab", True)])
    assert "id 'fig:one' is declared 2 times" in capsys.readouterr().err


def test_duplicate_id_outside_blocks_warned(tmp_path, capsys):
    body = ("::: {.analysis-matlab}\n![A](x.png){#fig:one}\n:::\n\n"
            "![B](x.png){#fig:one}\n")
    build(tmp_path, [body])
    assert "id 'fig:one' is declared 2 times" in capsys.readouterr().err


def test_heading_anchor_title_uses_default_option(tmp_path):
    body = ("## Using [MATLAB]{.analysis-matlab}[Python]{.analysis-python}"
            " {#using}\n\nText.\n")
    art, _ = build(tmp_path, [body])
    a = {x["id"]: x for x in sections(art)["s0"]["anchors"]}
    assert a["using"]["title"] == "Using MATLAB"


def test_schema_accepts_variants(tmp_path):
    _, out = build(tmp_path, [BLOCKS, "Plain."])
    assert main(["check", str(out)]) == 0


# --- the environment list tracks filter.lua ---------------------------------

# Div classes the filter dispatches on that keep an added class, so they are
# not environments in the sense of the build error.
KEEPS_EXTRA_CLASSES = {
    "solutions-only",  # returned unchanged in a solutions build, dropped whole otherwise
    "tabset",          # copies its extra classes onto the wrapper ("tab" children too)
}


def test_environment_classes_track_filter_div_dispatch():
    import re
    from pathlib import Path

    from parody.variants import ENVIRONMENT_CLASSES

    lua = (Path(__file__).parent.parent / "parody" / "filters"
           / "filter.lua").read_text()
    start = lua.index("function Div(el)")
    body = lua[start:lua.index("\nfunction ", start + 1)]
    dispatched = set(re.findall(r'el\.classes:includes\("([\w-]+)"\)', body))
    assert dispatched, "found no classes in filter.lua's Div dispatch"
    assert dispatched - KEEPS_EXTRA_CLASSES == set(ENVIRONMENT_CLASSES)


@pytest.mark.parametrize("cls", ["cloze", "blank", "editable-table",
                                 "exercise-solution"])
def test_newly_listed_classes_are_errors(cls):
    md = f"::: {{.{cls} .analysis-python}}\nx\n:::\n"
    found = environment_with_variant_class(md, ["analysis-python"])
    assert [n for n, _ in found] == [1]

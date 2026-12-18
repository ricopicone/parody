"""parody check --variants: variant markup mistakes in section sources."""

import yaml

from parody.build import build_project
from parody.cli import main
from parody.variants import normalize_variants
from parody.variantcheck import check_project_variants, check_section_variants

from test_editions import write_project, write_section

DECL = {"analysis": {"label": "Analysis",
                     "options": {"matlab": "MATLAB", "python": "Python"},
                     "default": "matlab"}}
DIMS = normalize_variants(DECL)


def check(text):
    return check_section_variants(text, DIMS)


def messages(text):
    return [m for _, m in check(text)]


def test_clean_section():
    assert check("::: {.analysis-matlab}\nM\n:::\n\n"
                 "::: {.analysis-python}\nP\n:::\n\nUse [a]{.analysis-matlab}.\n") == []


def test_heading_inside_block():
    text = "::: {.analysis-python}\n## Oops\n:::\n"
    assert check(text) == [
        (2, "heading inside .analysis-python block; headings stay outside")]


def test_heading_inside_nested_block():
    text = ("::: {.analysis-python}\n::: {.infobox}\n# H\n:::\n:::\n")
    assert [m for _, m in check(text)] == [
        "heading inside .analysis-python block; headings stay outside"]


def test_heading_in_code_ignored():
    text = "::: {.analysis-python}\n```python\n# comment\n```\n:::\n"
    assert check(text) == []


def test_unknown_option_div_and_span():
    text = "::: {.analysis-octave}\nx\n:::\n\nA [b]{.analysis-julia}.\n"
    assert check(text) == [
        (1, "unknown option .analysis-octave (options: matlab, python)"),
        (5, "unknown option .analysis-julia (options: matlab, python)")]


def test_undeclared_dimension_class_ignored():
    assert check("::: {.other-thing}\nx\n:::\n") == []


def test_numbered_items_differ():
    text = ("::: {.analysis-matlab}\n![c](a.png){#fig:a}\n:::\n\n"
            "::: {.analysis-python}\ntext\n:::\n")
    assert check(text) == [
        (1, "numbered items differ between options: "
            "matlab [fig:a] vs python []")]


def test_matching_items_ok():
    text = ("::: {.analysis-matlab}\n![c](a.png){#fig:a}\n:::\n\n"
            "::: {.analysis-python}\n![c](b.png){#fig:a}\n:::\n")
    assert check(text) == []


def test_numbered_item_kinds_and_order():
    text = ("::: {.analysis-matlab}\n$$ x $$ {#eq:q}\n\n```{#lst:l .matlab}\n"
            "x\n```\n:::\n\n"
            "::: {.analysis-python}\n```{#lst:l .python}\nx\n```\n\n"
            "$$ x $$ {#eq:q}\n:::\n")
    assert [m for _, m in check(text)] == [
        "numbered items differ between options: "
        "matlab [eq:q, lst:l] vs python [lst:l, eq:q]"]


def test_items_concatenate_across_blocks():
    text = ("::: {.analysis-matlab}\n![c](a.png){#fig:a}\n:::\n\ntext\n\n"
            "::: {.analysis-matlab}\n![c](a.png){#fig:b}\n:::\n\n"
            "::: {.analysis-python}\n![c](a.png){#fig:a}\n\n"
            "![c](a.png){#fig:b}\n:::\n")
    assert check(text) == []


def test_environment_rule():
    text = "::: {.infobox .analysis-python}\nx\n:::\n"
    assert check(text) == [
        (1, "put .analysis-python on its own div around the infobox")]


def test_raw_html_class():
    text = 'A\n\n<div class="note analysis-python">x</div>\n'
    assert check(text) == [
        (3, "variant class .analysis-python in raw HTML; "
            "use a fenced div or a span")]


def test_html_class_in_code_ignored():
    text = ('```html\n<div class="analysis-python">x</div>\n```\n\n'
            'Use `<div class="analysis-python">` here.\n')
    assert check(text) == []


def test_code_block_attribute():
    text = "```{.python .analysis-python}\nx = 1\n```\n"
    assert check(text) == [
        (1, "variant class .analysis-python on a code block; "
            "wrap it in a fenced div")]


def test_commented_out_unbalanced_fence_does_not_shift_lines():
    text = ("<!-- draft\n```matlab\nx = 1\n``` -->\n\n"
            "::: {.analysis-python}\n## Oops\n:::\n")
    assert check(text) == [
        (7, "heading inside .analysis-python block; headings stay outside")]


def test_commented_out_variant_ignored():
    text = ("<!--\n::: {.analysis-octave}\n## H\n:::\n"
            '<div class="analysis-python">\n-->\n')
    assert check(text) == []


# --- fix wave ----------------------------------------------------------------

def test_fence_after_text_line_needs_blank_line():
    text = "Some text\n::: {.analysis-matlab}\nM\n:::\n"
    assert check(text) == [(2, "variant fence needs a blank line before it")]


def test_fence_after_blank_line_ok():
    assert check("Some text\n\n::: {.analysis-matlab}\nM\n:::\n") == []


def test_fence_directly_inside_another_fence_ok():
    text = "::: {.infobox}\n::: {.analysis-matlab}\nM\n:::\n:::\n"
    assert check(text) == []


def test_fence_nesting_is_a_div_in_pandoc():
    import json
    import shutil
    import subprocess

    import pytest
    if not shutil.which("pandoc"):
        pytest.skip("pandoc missing")
    src = "::: {.infobox}\n::: {.analysis-matlab}\nM\n:::\n:::\n"
    ast = json.loads(subprocess.run(
        ["pandoc", "-f", "markdown", "-t", "json"], input=src, text=True,
        capture_output=True, check=True).stdout)
    inner = ast["blocks"][0]["c"][1][0]
    assert inner["t"] == "Div" and "analysis-matlab" in inner["c"][0][1]


NUM = "numbered item without an id inside .analysis-python block; give it an id"


def only_python(body):
    return ("::: {.analysis-python}\n" + body + ":::\n")


def test_example_id_in_one_option_only_is_flagged():
    text = ("::: {.analysis-matlab}\n::: {#exa:a .example}\nx\n:::\n:::\n\n"
            "::: {.analysis-python}\ny\n:::\n")
    assert [m for _, m in check(text)] == [
        "numbered items differ between options: matlab [exa:a] vs python []"]


def test_definition_and_theorem_ids_count():
    for prefix in ("def", "thm", "lem", "cor", "prp", "exe", "cmt"):
        text = (f"::: {{.analysis-matlab}}\n::: {{#{prefix}:a}}\nx\n:::\n:::\n\n"
                "::: {.analysis-python}\ny\n:::\n")
        assert "numbered items differ" in messages(text)[0], prefix


def test_idless_figure_flagged():
    assert check(only_python("![cap](a.png)\n")) == [(2, NUM)]


def test_idless_figure_with_other_attrs_flagged():
    assert check(only_python("![cap](a.png){width=50%}\n")) == [(2, NUM)]


def test_figure_with_id_or_without_caption_ok():
    assert NUM not in messages(only_python("![cap](a.png){#fig:a}\n"))
    assert check(only_python("![](a.png)\n")) == []


def test_idless_table_caption_flagged():
    body = "| a | b |\n|---|---|\n| 1 | 2 |\n\nTable: Caption\n"
    assert check(only_python(body)) == [(6, NUM)]
    body = "| a | b |\n|---|---|\n| 1 | 2 |\n\n: Caption\n"
    assert check(only_python(body)) == [(6, NUM)]
    body = "| a | b |\n|---|---|\n| 1 | 2 |\n\n: Caption {#tbl:a}\n"
    assert NUM not in messages(only_python(body))


def test_idless_numbered_box_flagged():
    assert check(only_python("::: {.example}\nx\n:::\n")) == [(2, NUM)]
    assert check(only_python("::: {.example #exa:a}\nx\n:::\n")) == [
        (1, "numbered items differ between options: "
            "matlab [] vs python [exa:a]")]
    assert check(only_python("::: {.infobox}\nx\n:::\n")) == []


def test_idless_figure_outside_blocks_ok():
    assert check("![cap](a.png)\n") == []


INLINE = "variant class .analysis-python on %s; use a span or a fenced div"


def test_variant_class_on_inline_code():
    assert check("Use `ct.tf()`{.python .analysis-python} here.\n") == [
        (1, INLINE % "inline code")]


def test_variant_class_on_image_link_heading():
    assert check("![c](a.png){.analysis-python}\n") == [(1, INLINE % "an image")]
    assert check("[x](http://a){.analysis-python}\n") == [(1, INLINE % "a link")]
    assert check("## Setup {#ps .analysis-python}\n") == [
        (1, INLINE % "a heading")]


def test_heading_ending_in_variant_span_is_fine():
    # pandoc reads these as a Header holding Spans, with no heading attributes.
    assert check("### Tuning with [MATLAB]{.analysis-matlab}"
                 "[Python]{.analysis-python}\n") == []
    assert check("## Using [MATLAB]{.analysis-matlab} \n") == []
    # Attributes after the last span are the heading's own.
    assert check("## Setup{.analysis-python}\n") == [(1, INLINE % "a heading")]
    assert check("## [a]{.x} {.analysis-python}\n") == [
        (1, INLINE % "a heading")]


def test_span_containing_code_is_fine():
    assert check("A [`x`{.python}]{.analysis-python} b.\n") == []
    assert check("A [see `x` and [y](http://a)]{.analysis-python} b.\n") == []
    assert check("Use `x`{.python} and [a]{.analysis-matlab}.\n") == []


def test_unknown_option_on_nested_bracket_span():
    assert check("[see [qy]{.hashref}]{.analysis-pyton}\n") == [
        (1, "unknown option .analysis-pyton (options: matlab, python)")]


def test_hash_line_in_display_math_is_not_a_heading():
    text = "::: {.analysis-python}\n$$\n# x\n= 1\n$$\n:::\n"
    assert check(text) == []
    text = "::: {.analysis-python}\n$$ a $$\n\n## H\n:::\n"
    assert [m for _, m in check(text)] == [
        "heading inside .analysis-python block; headings stay outside"]


# --- project and CLI ---------------------------------------------------------

BAD = "::: {.analysis-python}\n## Oops\n:::\n"
GOOD = "::: {.analysis-matlab}\nM\n:::\n\n::: {.analysis-python}\nP\n:::\n"


def project(tmp_path, body, fork_body=None):
    d = write_project(tmp_path, editions=None, with_versioning=False)
    meta = yaml.safe_load((d / "parody.yaml").read_text())
    meta["variants"] = DECL
    meta["editions"] = [{"id": "ed1"}, {"id": "ed2"}]
    meta["chapters"][0]["sections"] = ["x"]
    (d / "parody.yaml").write_text(yaml.safe_dump(meta))
    write_section(d, "introduction", "x", body)
    if fork_body is not None:
        write_section(d, "introduction", "x", fork_body, filename="x.ed2.md")
    return d


def test_project_check_includes_forks(tmp_path):
    d = project(tmp_path, GOOD, fork_body=BAD)
    problems = check_project_variants(d)
    assert len(problems) == 1
    assert problems[0].startswith("chapters/introduction/x.ed2.md:")
    assert problems[0].endswith(
        "heading inside .analysis-python block; headings stay outside")


def test_cli_check_variants(tmp_path, capsys):
    d = project(tmp_path, BAD)
    assert main(["check", "--variants", str(d)]) == 1
    out = capsys.readouterr().out
    assert "✗ chapters/introduction/x.md:" in out
    assert "heading inside .analysis-python block" in out


def test_cli_check_variants_clean(tmp_path, capsys):
    d = project(tmp_path, GOOD)
    assert main(["check", "--variants", str(d)]) == 0
    assert "✓ variants:" in capsys.readouterr().out


def test_build_warns(tmp_path, capsys):
    d = project(tmp_path, BAD)
    art = build_project(d, tmp_path / "a.json", convert_jupytext=False)
    assert art["chapters"]
    assert "chapters/introduction/x.md:" in capsys.readouterr().out

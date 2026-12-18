"""The `variants:` declaration in parody.yaml and option selection."""

import pytest
import yaml

from parody.config import ProjectLayoutError, load_project
from parody.variants import (
    Dimension, normalize_variants, select_variants, variant_classes,
)
from tests.test_editions import write_project

BLOCK = {"analysis": {"options": {"matlab": "MATLAB", "python": "Python"},
                      "default": "matlab"}}


def test_normalize_full():
    d = normalize_variants(BLOCK)
    assert d["analysis"] == Dimension(
        "analysis", "Analysis", {"matlab": "MATLAB", "python": "Python"}, "matlab")
    assert d["analysis"].option_class("python") == "analysis-python"


def test_normalize_defaults_first_option_and_absent_key():
    raw = {"analysis": {"options": {"python": "Python", "matlab": "MATLAB"}}}
    assert normalize_variants(raw)["analysis"].default == "python"
    assert normalize_variants(None) == {}


def test_normalize_label():
    raw = {"analysis": {"label": "Language",
                        "options": {"matlab": "MATLAB", "python": "Python"}}}
    assert normalize_variants(raw)["analysis"].label == "Language"


@pytest.mark.parametrize("raw, words", [
    ({"Analysis": {"options": {"a": "A", "b": "B"}}}, "Analysis"),
    ({"analysis": {"options": {"mat-lab": "M", "py": "P"}}}, "mat-lab"),
    ({"analysis": {"options": {"matlab": "MATLAB"}}}, "two"),
    ({"analysis": {"options": {"a": "A", "b": "B"}, "default": "c"}}, "not one of"),
    ({"analysis": {"options": ["matlab", "python"]}}, "options"),
    (["analysis"], "variants"),
    ({"analysis": {"options": {"a": "A", "b": "B"}, "default": ["a"]}}, "not one of"),
    ({"analysis": {"options": {"a": "A", "b": "B"}, "defualt": "a"}}, "defualt"),
    ({"analysis": {"options": {"a": None, "b": "B"}}}, "non-empty label"),
    ({"analysis": {"options": {"a": "", "b": "B"}}}, "non-empty label"),
])
def test_normalize_errors(raw, words):
    with pytest.raises(ProjectLayoutError, match=words):
        normalize_variants(raw)


def test_select():
    dims = normalize_variants(BLOCK)
    assert select_variants(dims, None) == {"analysis": "matlab"}
    assert select_variants(dims, []) == {"analysis": "matlab"}
    assert select_variants(dims, ["analysis=python"]) == {"analysis": "python"}
    for bad, words in [(["octave=x"], "unknown variant dimension"),
                       (["analysis=octave"], "matlab, python"),
                       (["analysis=python", "analysis=matlab"], "twice"),
                       (["analysis"], "DIMENSION=OPTION")]:
        with pytest.raises(ProjectLayoutError, match=words):
            select_variants(dims, bad)


def test_variant_classes():
    assert variant_classes(normalize_variants(BLOCK)) == {
        "analysis-matlab": ("analysis", "matlab"),
        "analysis-python": ("analysis", "python")}
    assert variant_classes({}) == {}


def test_load_project_reads_variants(tmp_path):
    d = write_project(tmp_path)
    meta = yaml.safe_load((d / "parody.yaml").read_text())
    meta["variants"] = BLOCK
    (d / "parody.yaml").write_text(yaml.safe_dump(meta))
    assert load_project(d).variants["analysis"].default == "matlab"


def test_load_project_without_variants(tmp_path):
    assert load_project(write_project(tmp_path)).variants == {}

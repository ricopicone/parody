"""`::: {.exercise badge="Hardware required"}`: a short label on a problem.

Like `.starred`, a badge is a modifier. It has no counter and no environment of
its own, and it composes with `.lab` and `.starred`. Its words are the book's,
so they travel as the attribute's value.
"""

import re

from test_starred_exercises import latex, web


def test_web_box_carries_the_badge():
    out = web('::: {.exercise .lab h="ab" title="T" badge="Hardware required"}\nBody.\n:::\n')
    assert 'data-badge="Hardware required"' in re.sub(r"\s+", " ", out)
    assert 'data-lab="1"' in out


def test_web_box_has_no_badge_attribute_without_one():
    assert "badge" not in web('::: {.exercise h="ab" title="T"}\nBody.\n:::\n')
    assert "badge" not in web('::: {.exercise h="ab" badge=""}\nBody.\n:::\n')


def test_web_badge_is_escaped():
    out = web('::: {.exercise h="ab" badge="R&D <lab>"}\nBody.\n:::\n')
    assert 'data-badge="R&amp;D &lt;lab&gt;"' in re.sub(r"\s+", " ", out)


def test_print_opens_the_body_with_the_badge():
    out = latex('::: {.exercise .lab h="ab" badge="Hardware required"}\nBody.\n:::\n')
    assert "\\parodybadge{Hardware required}Body." in out
    assert "\\begin{labexercise}[ID=ab,hash=ab]" in out


def test_print_defines_the_macro_before_the_problem():
    # A book may have its own copy of a print profile, made before the macro.
    out = latex('::: {.exercise h="ab" badge="Hardware required"}\nBody.\n:::\n')
    assert out.index("\\providecommand{\\parodybadge}") < out.index("\\begin{exercise}")


def test_print_badge_is_escaped():
    out = latex('::: {.exercise h="ab" badge="R&D 50%"}\nBody.\n:::\n')
    assert "\\parodybadge{R\\&D 50\\%}" in out


def test_print_leaves_an_ordinary_exercise_alone():
    assert "parodybadge" not in latex('::: {.exercise h="ab"}\nBody.\n:::\n')


def test_star_and_badge_compose():
    md = '::: {.exercise .starred h="ab" badge="Hardware required"}\nBody.\n:::\n'
    out = re.sub(r"\s+", " ", web(md))
    assert 'data-starred="1"' in out and 'data-badge="Hardware required"' in out
    assert "\\parodystarmark{}\\parodybadge{Hardware required}Body." in latex(md)

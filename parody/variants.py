"""Reader-selectable variants (e.g. analysis language: MATLAB | Python).

A book declares dimensions under ``variants:`` in parody.yaml. Each option
gets the CSS class ``<dimension>-<option>``; a build selects one option per
dimension (the default when none is requested).
"""

import re
from dataclasses import dataclass

from .config import ProjectLayoutError

_NAME = re.compile(r"^[a-z][a-z0-9]*$")


@dataclass(frozen=True)
class Dimension:
    name: str
    label: str
    options: dict[str, str]  # option key -> display label
    default: str

    def option_class(self, option):
        return f"{self.name}-{option}"


def normalize_variants(raw):
    """Parse the ``variants:`` mapping into ``{name: Dimension}``."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ProjectLayoutError(
            "variants: must be a mapping of dimension name to its settings")
    dims = {}
    for name, spec in raw.items():
        if not isinstance(name, str) or not _NAME.match(name):
            raise ProjectLayoutError(
                f"variant dimension name {name!r} must match [a-z][a-z0-9]*")
        spec = spec or {}
        if not isinstance(spec, dict):
            raise ProjectLayoutError(
                f"variants.{name} must be a mapping with options")
        extra = sorted(set(spec) - {"label", "options", "default"}, key=str)
        if extra:
            raise ProjectLayoutError(
                f"variants.{name}: unknown key(s) "
                f"{', '.join(map(str, extra))} (valid: label, options, default)")
        options = spec.get("options")
        if not isinstance(options, dict):
            raise ProjectLayoutError(
                f"variants.{name}.options must be a mapping of option key "
                "to label")
        if len(options) < 2:
            raise ProjectLayoutError(
                f"variants.{name}.options needs at least two options")
        for key in options:
            if not isinstance(key, str) or not _NAME.match(key):
                raise ProjectLayoutError(
                    f"variants.{name}: option key {key!r} must match "
                    "[a-z][a-z0-9]*")
        for key, lab in options.items():
            if lab is None or not str(lab).strip():
                raise ProjectLayoutError(
                    f"variants.{name}: option {key!r} needs a non-empty label")
        default = spec.get("default", next(iter(options)))
        if not isinstance(default, str) or default not in options:
            raise ProjectLayoutError(
                f"variants.{name}.default {default!r} is not one of its "
                f"options: {', '.join(options)}")
        dims[name] = Dimension(
            name=name,
            label=str(spec.get("label") or name.capitalize()),
            options={k: str(v) for k, v in options.items()},
            default=default)
    return dims


def select_variants(dimensions, requested):
    """Resolve ``DIMENSION=OPTION`` strings to ``{dimension: option}``.

    Dimensions not requested take their default.
    """
    chosen = {}
    for item in requested or []:
        name, sep, option = item.partition("=")
        if not sep or not name or not option:
            raise ProjectLayoutError(
                f"variant {item!r} must be written DIMENSION=OPTION")
        if name not in dimensions:
            raise ProjectLayoutError(
                f"unknown variant dimension {name!r} "
                f"(valid: {', '.join(dimensions) or 'none declared'})")
        if name in chosen:
            raise ProjectLayoutError(
                f"variant dimension {name!r} given twice")
        if option not in dimensions[name].options:
            raise ProjectLayoutError(
                f"unknown option {option!r} for variant {name!r} "
                f"(valid: {', '.join(dimensions[name].options)})")
        chosen[name] = option
    return {n: chosen.get(n, d.default) for n, d in dimensions.items()}


def variant_classes(dimensions):
    """Map each option class name to its (dimension, option)."""
    return {d.option_class(o): (n, o)
            for n, d in dimensions.items() for o in d.options}


# Classes whose filter.lua handler rebuilds the div (or replaces it, or the
# solution extractor unwraps it) with a fixed class list, so a variant class on
# the same div is dropped without notice. tests/test_variants_artifact.py scans
# filter.lua's Div dispatch so this list cannot drift from it.
#
# Deliberately not here: "solutions-only" (returned unchanged in a solutions
# build, dropped whole otherwise) and "tabset" (copies its extra classes to the
# wrapper; its "tab" children copy theirs too).
ENVIRONMENT_CLASSES = ("infobox", "definition", "comment", "theorem", "lemma",
                       "corollary", "proposition", "exercise", "example",
                       "subfigures", "subtables", "cloze", "blank",
                       "editable-table", "exercise-solution")


def environment_with_variant_class(md_text, classes):
    """Fenced divs that carry both an environment class and a variant class.

    Returns ``[(line_number, message)]`` (1-based). The environment handlers
    rebuild their div, so the variant class would vanish; the variant must sit
    on its own div around the environment.
    """
    from .writers.artifact import _fence_has_class, _scan_fenced_divs

    classes = list(classes)
    lines = md_text.split("\n")
    found = []
    for open_index, _close, attrs in _scan_fenced_divs(lines):
        env = next((e for e in ENVIRONMENT_CLASSES
                    if _fence_has_class(attrs, e)), None)
        var = next((c for c in classes if _fence_has_class(attrs, c)), None)
        if env and var:
            found.append((open_index + 1,
                          f"put .{var} on its own div around the {env}"))
    return found


_SPAN = re.compile(r"\[([^\[\]]*)\]\{([^}]*)\}")
_CLASS_ATTR = re.compile(r'class="([^"]*)"')


def default_option_text(text, dimensions):
    """Resolve variant spans in ``text`` to the default option's text."""
    classes = variant_classes(dimensions)

    def pick(m):
        found = [classes[c] for c in re.findall(r"\.([\w-]+)", m.group(2))
                 if c in classes]
        if not found:
            return m.group(0)
        keep = all(dimensions[d].default == o for d, o in found)
        return m.group(1) if keep else ""

    return re.sub(r"\s+", " ", _SPAN.sub(pick, text)).strip()


def html_dimensions(html_texts, dimensions):
    """Sorted dimensions whose option classes occur in the HTML strings."""
    classes = variant_classes(dimensions)
    found = set()
    for html in html_texts:
        for attr in _CLASS_ATTR.findall(html):
            for c in attr.split():
                if c in classes:
                    found.add(classes[c][0])
    return sorted(found)

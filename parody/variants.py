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

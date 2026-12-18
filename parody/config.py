"""Project configuration: detect and load content layouts.

Two layouts are supported:

- **parody** (Phase 2 content repos, from `parody init`)::

    parody.yaml            title, slug, authors, chapters list
    chapters/<ch>/<sec>.md (+ optional <sec>_code.py jupytext sources)
    assets/

- **legacy** (System A, homepage-django notebooks-source)::

    __meta.yaml
    _chapter_<slug>.yaml
    chapter_<slug>/<sec>.md

The legacy layout is handled byte-for-byte by the verbatim-ported
writers.artifact.convert_notebook; this module only identifies it.
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Chapter:
    slug: str
    title: str
    directory: Path
    section_slugs: list = field(default_factory=list)
    hash: str = ""  # stable short hash (schema v2 / hashref target)
    appendix: bool = False  # renders after \appendix (A.1, B.1 numbering)
    # draft: authored and NUMBERED, but not yet released. Omitted from print and
    # hidden on the web from readers the access policy excludes. It keeps its
    # chapter number so releasing chapters one at a time never renumbers the book.
    draft: bool = False


@dataclass
class Project:
    directory: Path
    layout: str  # "parody" | "legacy"
    slug: str
    meta: dict
    chapters: list = field(default_factory=list)
    bibliography: Path | None = None
    editions: list = field(default_factory=list)  # edition-aware build (P1)
    # translations: key (TranslationConfig), or None for a book that isn't
    # translated. See parody/translate/languages.py.
    translations: object = None
    # variants: dimension name -> parody.variants.Dimension (reader-selectable
    # options such as analysis language); {} for a book that declares none.
    variants: dict = field(default_factory=dict)


class ProjectLayoutError(Exception):
    pass


def detect_layout(project_dir):
    project_dir = Path(project_dir)
    if (project_dir / "parody.yaml").is_file():
        return "parody"
    if (project_dir / "__meta.yaml").is_file():
        return "legacy"
    raise ProjectLayoutError(
        f"{project_dir} is not a parody project: no parody.yaml (content repo) "
        "or __meta.yaml (legacy notebook) found"
    )


def normalize_editions(raw):
    """Parse the ``editions:`` list into ordered, normalized dicts.

    Each edition declares an ``id`` and the active version ``tracks`` to build
    with (e.g. ``{ts: T1, ds: D1}``); ``title`` labels the web switcher and
    ``default`` marks the edition shown first (the latest). Order is
    significant — when no edition flags ``default``, the last (latest) wins.
    Returns ``[]`` for books that don't use editions (single-artifact build).
    """
    editions = []
    for ed in raw or []:
        if not isinstance(ed, dict) or "id" not in ed:
            raise ProjectLayoutError(
                "each entry under editions: needs an 'id' (e.g. "
                "- id: ed1\\n    tracks: {ts: T1, ds: D1})")
        editions.append({
            "id": str(ed["id"]),
            "title": ed.get("title", ""),
            "tracks": dict(ed.get("tracks") or {}),
            "default": bool(ed.get("default", False)),
            # draft: build the edition but keep it owner-only on the web until
            # released (parody-web hides it from the public + can flip it live).
            "draft": bool(ed.get("draft", False)),
        })
    if editions and not any(e["default"] for e in editions):
        editions[-1]["default"] = True
    return editions


def _find_bibliography(project_dir):
    book_bib = project_dir / "book.bib"
    if book_bib.is_file():
        return book_bib
    bibs = sorted(project_dir.glob("*.bib"))
    return bibs[0] if bibs else None


def load_project(project_dir):
    project_dir = Path(project_dir)
    layout = detect_layout(project_dir)

    if layout == "legacy":
        with open(project_dir / "__meta.yaml", encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}
        chapters = []
        for ch_slug in meta.get("chapter_slugs", []):
            ch_yaml = project_dir / f"_chapter_{ch_slug}.yaml"
            with open(ch_yaml, encoding="utf-8") as f:
                ch_meta = yaml.safe_load(f) or {}
            chapters.append(Chapter(
                slug=ch_slug,
                title=ch_meta.get("title", ""),
                directory=project_dir / f"chapter_{ch_slug}",
                section_slugs=ch_meta.get("section_slugs", []),
            ))
        return Project(
            directory=project_dir, layout="legacy",
            slug=project_dir.name, meta=meta, chapters=chapters,
            bibliography=_find_bibliography(project_dir),
        )

    # Imported here, not at the top: parody.translate imports this module.
    from .translate.languages import normalize_translations
    from .variants import normalize_variants

    with open(project_dir / "parody.yaml", encoding="utf-8") as f:
        meta = yaml.safe_load(f) or {}

    slug = meta.get("slug") or project_dir.name
    authors = meta.get("authors", meta.get("author", []))
    if isinstance(authors, str):
        authors = [authors]
    meta["author"] = authors

    chapters = []
    for ch in meta.get("chapters", []):
        ch_slug = ch["slug"]
        sections = ch.get("sections", [])
        chapters.append(Chapter(
            slug=ch_slug,
            title=ch.get("title", ""),
            directory=project_dir / "chapters" / ch_slug,
            section_slugs=sections,
            hash=str(ch.get("hash", "") or ""),
            appendix=bool(ch.get("appendix", False)),
            draft=bool(ch.get("draft", False)),
        ))

    return Project(
        directory=project_dir, layout="parody",
        slug=slug, meta=meta, chapters=chapters,
        bibliography=_find_bibliography(project_dir),
        editions=normalize_editions(meta.get("editions")),
        translations=normalize_translations(meta.get("translations")),
        variants=normalize_variants(meta.get("variants")),
    )


# Cloze (fill-in-the-blank) rendering mode. `blank` hides answers behind
# rules (student handout), `key` shows them accented (instructor copy),
# `full` renders them as ordinary text (publication build). Orthogonal to
# --solutions: a published student book wants clozes filled and exercise
# solutions hidden. Default `blank` so a build can never leak by omission.
CLOZE_MODES = ("blank", "key", "full")


def resolve_cloze_mode(meta, override=None):
    """CLI override > parody.yaml `cloze.default` > "blank"."""
    value = override or (meta.get("cloze") or {}).get("default") or "blank"
    if value not in CLOZE_MODES:
        raise ValueError(
            f"unknown cloze mode {value!r} (expected one of: "
            + ", ".join(CLOZE_MODES) + ")")
    return value

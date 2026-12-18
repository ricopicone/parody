"""Check a book's Markdown sources for variant markup mistakes.

Variants (see variants.py) are fenced divs and spans carrying a class
``<dimension>-<option>``. These checks catch the mistakes the build would
otherwise swallow without a word. Everything inside ``<!-- … -->`` is skipped.
"""

import re
from pathlib import Path

from .variants import environment_with_variant_class, variant_classes

_NUMBERED = ("fig", "tbl", "eq", "lst", "al", "alg")
_CODE_FENCE = re.compile(r"^(`{3,}|~{3,})(.*)$")
_INLINE_CODE = re.compile(r"(`+)(?:(?!\1).)+?\1")
_SPAN = re.compile(r"\[[^\[\]]*\]\{([^}]*)\}")
_ATTR_BLOCK = re.compile(r"\{([^{}]*)\}")
_CLASS_TOKEN = re.compile(r"(?<![-\w])\.([A-Za-z][\w-]*)")
_ID = re.compile(r"(?<![-\w])#((?:%s):[\w:.-]+)" % "|".join(_NUMBERED))
_HTML_CLASS = re.compile(r"<[A-Za-z][^<>]*?\bclass\s*=\s*([\"'])(.*?)\1")
_HEADING = re.compile(r"^#{1,6} ")


def _unknown_option(token, dimensions):
    """(dimension, option) when ``token`` is ``<declared dim>-<undeclared>``."""
    for name, dim in dimensions.items():
        prefix = name + "-"
        if token.startswith(prefix) and token[len(prefix):] \
                and token[len(prefix):] not in dim.options:
            return dim
    return None


def check_section_variants(md_text, dimensions):
    """Problems in one section source as ``[(line, message)]`` (1-based)."""
    from .writers.artifact import _mask_html_comments, _scan_fenced_divs

    if not dimensions:
        return []
    classes = variant_classes(dimensions)
    found = set()
    masked = _mask_html_comments(md_text)
    lines = masked.split("\n")

    # Classify every line: 'open' (code fence line, with its info string),
    # 'code' (content) or 'text'.
    kinds = []
    in_code, fence_char, fence_len = False, None, 0
    for line in lines:
        s = line.strip()
        m = _CODE_FENCE.match(s)
        if m:
            run, info = m.group(1), m.group(2).strip()
            if not in_code:
                in_code, fence_char, fence_len = True, run[0], len(run)
                kinds.append(("open", info))
            else:
                if run[0] == fence_char and len(run) >= fence_len and not info:
                    in_code = False
                kinds.append(("code", ""))
            continue
        kinds.append(("code", "") if in_code else ("text", line))

    def flag_classes(i, attrs):
        for token in _CLASS_TOKEN.findall(attrs):
            dim = _unknown_option(token, dimensions)
            if dim:
                found.add((i + 1, f"unknown option .{token} (options: "
                                  f"{', '.join(dim.options)})"))

    ids_at = {}  # line index -> numbered-item ids written on that line
    for i, (kind, text) in enumerate(kinds):
        if kind == "open":
            flag_classes(i, text)
            for token in _CLASS_TOKEN.findall(text):
                if token in classes:
                    found.add((i + 1, f"variant class .{token} on a code "
                                      "block; wrap it in a fenced div"))
            ids_at[i] = _ID.findall(text)
        elif kind == "text":
            plain = _INLINE_CODE.sub("", text)
            for m in _SPAN.finditer(plain):
                flag_classes(i, m.group(1))
            for m in _HTML_CLASS.finditer(plain):
                for token in m.group(2).split():
                    if token in classes:
                        found.add((i + 1, f"variant class .{token} in raw "
                                          "HTML; use a fenced div or a span"))
            ids_at[i] = [x for blk in _ATTR_BLOCK.findall(plain)
                         for x in _ID.findall(" " + blk)]

    # Fenced divs: variant blocks, headings, unknown options on div attributes.
    from .writers.artifact import _fence_has_class

    blocks = {}  # dimension -> {option -> [ids]}; filled in source order
    first_block = {}
    for open_i, close_i, attrs in _scan_fenced_divs(lines):
        flag_classes(open_i, attrs)
        for cls, (dim, option) in classes.items():
            if not _fence_has_class(attrs, cls):
                continue
            first_block.setdefault(dim, open_i + 1)
            ids = blocks.setdefault(dim, {o: [] for o in dimensions[dim].options})
            for j in range(open_i, close_i + 1):
                ids[option].extend(ids_at.get(j, []))
            for j in range(open_i + 1, close_i):
                if kinds[j][0] == "text" and _HEADING.match(lines[j]):
                    found.add((j + 1, f"heading inside .{cls} block; "
                                      "headings stay outside"))

    for dim, per_option in blocks.items():
        lists = list(per_option.values())
        if any(lists) and any(x != lists[0] for x in lists):
            shown = " vs ".join(f"{o} [{', '.join(v)}]"
                                for o, v in per_option.items())
            found.add((first_block[dim],
                       f"numbered items differ between options: {shown}"))

    found.update(environment_with_variant_class(md_text, classes))
    return sorted(found)


def section_files(project):
    """Every section source: shared files and per-edition forks."""
    editions = [e["id"] for e in project.editions]
    for chapter in project.chapters:
        for slug in chapter.section_slugs:
            for name in [f"{slug}.md"] + [f"{slug}.{e}.md" for e in editions]:
                path = chapter.directory / name
                if path.is_file():
                    yield path


def check_project_variants(project_dir):
    """Problems in a project as ``path:line: message`` (path from the project)."""
    from .config import load_project

    project = load_project(project_dir)
    if project.layout != "parody" or not project.variants:
        return []
    root = Path(project.directory)
    out = []
    for path in section_files(project):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(root).as_posix()
        out += [f"{rel}:{line}: {msg}"
                for line, msg in check_section_variants(text, project.variants)]
    return out

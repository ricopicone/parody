"""JSON artifact writer.

Ported verbatim from homepage-django teaching/scripts/convert_notebook_md_to_json.py
(Phase 1 of the seed plan). Golden tests assert semantic identity with the
ancestor's committed notebooks_data/*.json; keep changes here parity-safe.
"""

import os
import sys
import yaml
import json
import pypandoc
from pathlib import Path
import subprocess
import re
import shutil
from datetime import datetime, timezone

from .. import __version__

# Artifact schema version; homepage-django's import_notebooks validates against
# this. Bump only with a matching importer change (see its NOTEBOOKS_SPLIT_PLAN.md).
SCHEMA_VERSION = 1


def _warn(message):
    """A build-time warning about content that will be silently missing.

    On stderr rather than through this module's usual `print`, so it survives a
    build whose stdout is being captured and lands in the same stream as
    filter.lua's dropped-raw-LaTeX warnings — the two report the same class of
    problem (source that reaches no reader) and are meant to be read together.
    """
    print(f"⚠️  {message}", file=sys.stderr)


# Every place an id is DECLARED: a heading's {#sec-x}, a div's
# ::: {#exa:x .example}, a bare []{#id} placeholder. One match per declaration
# site, which is what makes counting them meaningful — the anchor scans below
# each see some sites twice (a typed id-first div matches both), so counting
# there would call every such div a duplicate.
# The id class is \w (Unicode) plus pandoc's punctuation, matching the v2 anchor
# scan below: an accented id is a real id, and one declared twice is silently
# lossy in exactly the same way (#576).
_ID_DECL_RE = re.compile(r'\{#([\w:.-]+)[^}]*\}')


def _warn_duplicate_ids(markdown_content, variants=None):
    """Report ids declared more than once in one section.

    A duplicate is silently lossy: anchor extraction keeps the first and skips
    the rest, so the later environment loses the short hash that was its
    cross-reference handle and ends up with no number, no target and no label —
    while the page renders with a duplicate id, which is invalid HTML. RTC
    shipped exactly this: two ::: {#exa:operator-precedence-2 .example} blocks,
    the second of which went unnumbered on rtcbook.org.

    A warning rather than a DuplicateHashError. Short hashes are generated and
    unique by construction, so a collision there is a bug in parody and rightly
    fatal; ids are hand-written, and a book that has carried a duplicate for
    years should still build while someone decides which one to rename.
    """
    # Commented-out and fenced-code text is not a declaration. These books keep
    # superseded attribute blocks around in comments (<!---{#intro h="l7"} --->
    # sits right under the heading that replaced it), which would otherwise make
    # a false duplicate of nearly every migrated heading. Mask comments first:
    # fences hide inside them (see _mask_html_comments), so a fence pass run on
    # the raw text desynchronises.
    text = _mask_html_comments(markdown_content)
    text = re.sub(r'^(\s*)(`{3,}|~{3,}).*?^\1?\2.*?$',
                  lambda m: re.sub(r'[^\n]', '', m.group(0)),
                  text, flags=re.S | re.M)
    seen = {}
    contexts = {}
    blocks = _variant_blocks(text, variants) if variants else []
    for m in _ID_DECL_RE.finditer(text):
        seen[m.group(1)] = seen.get(m.group(1), 0) + 1
        if blocks:
            line = text.count('\n', 0, m.start())
            ctx = {}
            for first, last, dim, option in blocks:
                if first <= line <= last:
                    ctx[dim] = option
            contexts.setdefault(m.group(1), []).append(ctx)
    for anchor_id, n in seen.items():
        if n > 1:
            # Repeats that each sit in a different option of one dimension are
            # alternatives, only one of which a reader ever sees.
            ctxs = contexts.get(anchor_id, [])
            if any(all(d in c for c in ctxs)
                   and len({c[d] for c in ctxs}) == len(ctxs)
                   for d in {d for c in ctxs for d in c}):
                continue
            _warn(f"id '{anchor_id}' is declared {n} times; only the first is "
                  f"anchored — the rest get no number and no cross-reference "
                  f"target, and the page carries a duplicate id")


def _variant_blocks(text, variants):
    """(first_line, last_line, dimension, option) for each fenced div that
    carries a variant option class."""
    from ..variants import variant_classes
    classes = variant_classes(variants)
    out = []
    for first, last, attrs in _scan_fenced_divs(text.split('\n')):
        for cls, (dim, option) in classes.items():
            if _fence_has_class(attrs, cls):
                out.append((first, last, dim, option))
    return out


def get_source_commit(path):
    """Git commit hash of the repo containing the notebook sources, if any."""
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=path, capture_output=True, text=True, timeout=10,
        ).stdout.strip() or None
    except Exception:
        return None

def load_yaml(path):
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)

def convert_jupytext_files_in_directory(directory):
    """
    Convert all jupytext Python files in a directory to markdown with execution.
    """
    from ..readers.jupytext_converter_api import convert_directory_with_api_execution

    directory = Path(directory)

    # Use cache file in the directory
    cache_file = directory / '.jupytext_cache.json'

    results = convert_directory_with_api_execution(
        directory,
        recursive=True,
        timeout=300,  # 5 minute timeout
        cache_file=cache_file,
        force=False
    )

    if results['failed_files']:
        failed = ", ".join(str(f) for f in results['failed_files'])
        raise RuntimeError(f"jupytext conversion failed for: {failed}")

    return results['converted_files'] + results['cached_files']

def is_jupytext_file(file_path):
    """
    Check if a Python file is in jupytext format by looking for cell markers.
    """
    from ..readers.jupytext_converter_api import is_jupytext_file as check_jupytext
    return check_jupytext(file_path) is not None

def convert_jupytext_to_markdown(input_path, output_path):
    """
    Convert a jupytext Python file to markdown with execution.
    """
    from ..readers.jupytext_converter_api import convert_jupytext_with_api_execution

    try:
        success, result_path, was_cached = convert_jupytext_with_api_execution(
            input_path, output_path, timeout=300
        )

        if success:
            status = "⚡ Cached" if was_cached else "✓ Converted"
            print(f"{status} jupytext file: {input_path} → {result_path}")
            return True
        else:
            print(f"⚠️  Could not convert jupytext file {input_path}")
            return False

    except Exception as e:
        print(f"⚠️  Error converting jupytext file {input_path}: {e}")
        return False

def clean_markdown_output(md_path):
    """
    Clean up the markdown output from nbconvert.
    Note: This is now handled by the execution-based converter.
    """
    # This function is kept for backward compatibility but the actual
    # cleaning is now done in jupytext_converter_api.py
    pass

def extract_download_code_paths(markdown_content):
    """
    Extract paths from .link-code or .download-code fenced code blocks.
    Example: ```{.download-code path="file.py"}
    Returns a list of paths (strings).
    """
    paths = []
    pattern = re.compile(r"```\{[^}]*\.(?:link-code|download-code)[^}]*\}")
    for match in pattern.finditer(markdown_content):
        header = match.group(0)
        path_match = re.search(r"path\s*=\s*['\"]([^'\"]+)['\"]", header)
        if path_match:
            paths.append(path_match.group(1))
    return paths

def get_section_download_paths(chapter_dir, section_slug, section_file=None):
    section_path = chapter_dir / (section_file or f"{section_slug}.md")
    with open(section_path, "r", encoding="utf-8") as f:
        raw = f.read()

    if raw.startswith("---"):
        _, _, content = raw.split("---", 2)
    else:
        content = raw

    return extract_download_code_paths(content)

def copy_selected_code_files_to_media(notebook_dir, notebook_slug, requested_files, media_root=None):
    """
    Copy only the code files referenced by .link-code/.download-code blocks.
    requested_files is a set of (chapter_slug, relative_path) tuples.
    Returns the number of files copied.

    media_root: directory containing the media/ tree. In the ancestor this was
    the Django project root; in parody it is a caller-supplied output location.
    When None, no files are copied (the JSON artifact does not depend on this
    side effect).
    """
    if media_root is None:
        return 0
    notebook_dir = Path(notebook_dir)
    media_notebooks_dir = Path(media_root) / "media" / "notebooks" / notebook_slug

    files_copied = 0
    for chapter_slug, rel_path in sorted(requested_files):
        # Absolute media-hierarchy paths point at shared assets that already
        # live in the served media tree; there is nothing to copy from the
        # source tree (the lua filter passes the href through unchanged).
        if rel_path.startswith(("notebooks/", "media/")):
            continue
        chapter_dir = notebook_dir / chapter_slug
        src_path = chapter_dir / rel_path
        if not src_path.exists():
            fallback_path = Path(rel_path)
            if fallback_path.exists():
                src_path = fallback_path
            else:
                print(f"  ⚠️  Skipping missing code file: {rel_path}")
                continue

        dest_path = media_notebooks_dir / chapter_slug / rel_path
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_path, dest_path)
        files_copied += 1
        print(f"  📄 Copied {rel_path} → media/notebooks/{notebook_slug}/{chapter_slug}/")

    return files_copied

def _post_process_html_for_anchors(html):
    """
    Post-process HTML to convert {#prefix:id} patterns to proper HTML id attributes.
    Handles equations, tables, and other elements that need IDs.
    """
    # For equations: add id attribute to span wrapper
    # Pattern: {#eq:label} after closing bracket or }
    html = re.sub(
        r'\{#eq:([A-Za-z0-9_-]+)\}',
        lambda m: f'<span id="eq:{m.group(1)}"></span>',
        html
    )

    # For tables: add id to the table element if not present
    # Pattern: {#tbl:label} - find preceding table and add id to it
    def add_table_id(html_content, tbl_id, match_start):
        """Helper to add id to table tag"""
        # Find the table opening tag before this position
        table_start = html_content.rfind('<table', 0, match_start)
        if table_start != -1:
            # Find the end of the opening tag
            tag_end = html_content.find('>', table_start)
            if tag_end != -1 and f'id="tbl:{tbl_id}"' not in html_content[table_start:tag_end+1]:
                # Insert id into the table tag
                new_table_tag = html_content[table_start:tag_end].replace('<table', f'<table id="tbl:{tbl_id}"', 1)
                html_new = html_content[:table_start] + new_table_tag + html_content[tag_end:]
                return html_new
        return html_content

    # Process all {#tbl:id} patterns
    for match in re.finditer(r'\{#tbl:([A-Za-z0-9_-]+)\}', html):
        tbl_id = match.group(1)
        html = add_table_id(html, tbl_id, match.start())

    # Remove all remaining {#tbl:id} placeholders
    html = re.sub(r'\{#tbl:[A-Za-z0-9_-]+\}', '', html)

    # Display equations carrying a raw \label{eq:..} (migrated from LaTeX
    # equation/align environments, which pandoc keeps inside the math) get an
    # empty anchor span after the math — the same scroll/cross-ref carrier the
    # {#eq:..} attribute form produces above. A block may carry several labels
    # (one per aligned line); each gets its own anchor.
    #
    # The \label{eq:..}s are KEPT in place so the web renderer can drop a \tag at
    # the right row (one per numbered line of an aligned/subequations block); the
    # book's MathJax config maps \label to a no-op, so a leftover never breaks
    # typesetting. Each label also gets a trailing anchor as a scroll/cross-ref
    # carrier, emitted in document order.
    def _anchor_math_labels(mo):
        block = mo.group(0)
        ids = re.findall(r'\\label\{(eq:[A-Za-z0-9_:-]+)\}', block)
        if not ids:
            return block
        return block + ''.join(f'<span id="{i}"></span>' for i in ids)
    html = re.sub(r'<span class="math display">.*?</span>',
                  _anchor_math_labels, html, flags=re.S)

    return html

# Short-hash attribute on headings/divs: h=xx, h="xx", hash='xx' (meta/rtc
# style; the stable permalink/cross-ref/QR key, distinct from the anchor id).
_HASH_ATTR_RE = re.compile(r'''(?:^|\s)h(?:ash)?=(?:"([^"]*)"|'([^']*)'|([^\s}]+))''')


def _attr_hash(attr_text):
    if not attr_text:
        return None
    m = _HASH_ATTR_RE.search(attr_text)
    if not m:
        return None
    return next((g for g in m.groups() if g), None)


def extract_anchor_ids(markdown_content, with_hashes=False, variants=None):
    """
    Extract all {#id} patterns from markdown content with context.
    Returns a list of anchor objects with id, type, level (for headings), and title.

    Supports:
    - Headings: ## Title {#id}
    - Figures: ![caption](path){#fig:label}
    - Tables: Table: caption {#tbl:label}
    - Equations: $$ ... $$ {#eq:label}
    - Definitions: ::: {.definition #def:label}
    - Comments: ::: {.comment #cmt:label}
    - Theorems: ::: {.theorem #thm:label}

    with_hashes (schema v2): also match headings/divs that carry extra
    attributes (id-first divs, ``h=xx`` short hashes, ``.example`` divs) and
    attach a "hash" key to anchors that declare one; HTML-commented content
    is skipped (commented-out headings created phantom anchors whose hashes
    collided with the live ones). Schema-v1 extraction is deliberately
    untouched: it is pinned by golden parity with the ancestor.
    """
    if with_hashes:
        markdown_content = re.sub(r"<!--.*?-->", "", markdown_content,
                                  flags=re.S)
    anchors = []

    # Pattern for headings with IDs: ## Title {#id}
    # v2 takes the id as \w (Unicode) plus pandoc's punctuation, not ASCII only:
    # pandoc auto-ids keep the source's letters, so an accented title yields an
    # accented id (## Thévenin's theorem {#thévenins-theorem}). Under the ASCII
    # class such a heading matched nothing and vanished from the anchor list —
    # no number, no cross-ref target, and every sibling after it numbered one
    # too low, because the renderer counts headings off this list (#576).
    if with_hashes:
        heading_pattern = r'^(#{1,6})\s+(.+?)\s+\{#([\w:.-]+)((?:\s[^}]*)?)\}\s*$'
    else:
        heading_pattern = r'^(#{1,6})\s+(.+?)\s+\{#([A-Za-z0-9_-]+)\}\s*$'

    # Pattern for typed anchors: {#prefix:label} or {#prefix-label}
    # (figures, tables, equations, definitions, comments, theorems, exercises,
    # examples). Allow attributes like width, height after the label.
    #
    # The label admits a colon of its own: a migrated book writes
    # {#fig:totoro:01}, and a label class without ':' matched only "totoro",
    # recording the anchor as `fig:totoro` — so the reference to fig:totoro:01
    # never resolved, the number attached to an id nobody wrote, and two
    # figures in one section (…:01, …:02) collapsed onto a single anchor.
    typed_pattern = r'\{#(fig|tbl|eq|def|cmt|thm|exe|exa)([:\-])([A-Za-z0-9_:-]+)([^}]*)\}'

    # Pattern for div environments: ::: {.type ... #id ...}
    # Captures the environment type and the ID. Handles both
    # {.definition #id ...} and {.definition title="..." #id ...}.
    # This scan runs in every schema version; the richer attribute-parsing scan
    # further down (hashes, lab flags, titles) is v2-only. `example` belongs
    # here because consumers number examples from a v1 artifact.
    div_pattern = r':::[ \t]+\{\.(definition|comment|theorem|exercise|example)\s+[^}]*?#([A-Za-z0-9_:-]+)[^}]*?\}'

    # Pattern for standalone IDs without type prefix
    standalone_pattern = r'\{#([A-Za-z0-9_-]+)\}'

    lines = markdown_content.split('\n')
    found_ids = set()
    _warn_duplicate_ids(markdown_content, variants)

    # Extract headings with IDs
    for line in lines:
        heading_match = re.match(heading_pattern, line)
        if heading_match:
            level = len(heading_match.group(1))  # Count # symbols
            title = heading_match.group(2).strip()
            if variants:
                from ..variants import default_option_text
                title = default_option_text(title, variants)
            anchor_id = heading_match.group(3)

            if anchor_id not in found_ids:
                anchor = {
                    'id': anchor_id,
                    'type': 'heading',
                    'level': level,
                    'title': title
                }
                if with_hashes:
                    h = _attr_hash(heading_match.group(4))
                    if h:
                        anchor['hash'] = h
                anchors.append(anchor)
                found_ids.add(anchor_id)

    # Extract typed anchors, from markdown {#tbl:..} AND from raw-HTML
    # <table>/<figure id="tbl:.."> blocks (single-source complex tables written
    # directly as HTML). Scanned together so they stay in document order, which
    # the per-chapter numbering relies on.
    type_map = {
        'fig': 'figure', 'tbl': 'table', 'eq': 'equation', 'def': 'definition',
        'cmt': 'comment', 'thm': 'theorem', 'exe': 'exercise',
        # Examples are numbered by consumers, so an `exa:` id must resolve in
        # every schema version. The div-class scan further down only runs under
        # with_hashes (v2); an explicit id prefix works everywhere, which is
        # what authored `::: {.example #exa:…}` blocks rely on.
        'exa': 'example',
    }
    # A figure may declare itself by CLASS rather than by id prefix:
    # ![cap](x.pdf){#brew_1 .figure}. The prefix scan above cannot see it, so
    # the figure got no anchor at all — no number and no cross-reference
    # target on the web — while print numbered it from the same source.
    figure_class_pattern = (
        r'\]\([^)\s]*\)\{#(?!(?:fig|tbl)[:\-])(?P<figid>[A-Za-z0-9_:.-]+)'
        r'(?P<figattr>(?:[^}]|\n)*?\.figure(?:[^}]|\n)*?)\}')
    typed_re = (
        typed_pattern
        + r'|<(?:table|figure)\b[^>]*\bid="((?:fig|tbl)[:\-][A-Za-z0-9_-]+)"'
        + r'|\\label\{(eq:[A-Za-z0-9_:-]+)\}')
    if with_hashes:
        # a \begin{subequations} group is ONE equation anchor (the parent number),
        # registered here so it counts in document order with the plain equations;
        # its rows are lettered by the renderer. An unlabelled group gets the same
        # synthetic id _unwrap_subequations assigns (Nth unlabelled group). The
        # parent \label is consumed here so it is not also taken as a plain eq.
        typed_re += (r'|\\begin\{subequations\}'
                     r'(?:[ \t]*\\label\{(eq:[A-Za-z0-9_:-]+)\})?')
    # last: its groups come after the optional subequations group
    typed_re += "|" + figure_class_pattern
    typed_or_html = re.compile(typed_re)
    subeq_n = [0]
    for match in typed_or_html.finditer(markdown_content):
        if match.group(1):                       # markdown {#prefix:label}
            anchor_id = f"{match.group(1)}{match.group(2)}{match.group(3)}"
            prefix, attr = match.group(1), match.group(4)
        elif match.group(5):                     # raw-HTML id="tbl:.."
            anchor_id = match.group(5)
            prefix, attr = re.split(r'[:\-]', anchor_id, maxsplit=1)[0], ''
        elif match.group(6):                     # \label{eq:..} in display math
            anchor_id = match.group(6)
            prefix, attr = 'eq', ''
        elif match.group('figid'):               # ![cap](x.pdf){#id .figure}
            anchor_id = match.group('figid')
            prefix, attr = 'fig', match.group('figattr')
        else:                                    # \begin{subequations}[\label{..}]
            parent = match.group(7)
            if not parent:
                subeq_n[0] += 1
                parent = f"eq:subeqs-{subeq_n[0]}"
            anchor_id, prefix, attr = parent, 'eq', ''

        if anchor_id not in found_ids:
            anchor = {
                'id': anchor_id,
                'type': type_map.get(prefix, 'anchor'),
                'level': None,
                'title': None
            }
            if with_hashes:
                h = _attr_hash(attr)
                if h:
                    anchor['hash'] = h
            anchors.append(anchor)
            found_ids.add(anchor_id)

    # Extract div environment anchors: ::: {.definition #id}
    # v2 parses the attribute block instead of pattern-matching it, so
    # id-first divs (::: {#chortle .exercise h="x"}) and .example divs are
    # found and their hashes captured.
    class_type_map = {
        'definition': 'definition',
        'comment': 'comment',
        'theorem': 'theorem',
        # theorem's siblings: print has boxed them all along, and filter.lua
        # now does too, so they need anchors to be numbered and referred to
        'lemma': 'lemma',
        'corollary': 'corollary',
        'proposition': 'proposition',
        # v1 too: consumers number examples from a v1 artifact, so an
        # ::: {.example #exa:…} block must resolve to type "example" rather
        # than falling through to the generic "anchor". exercise/infobox stay
        # v2-only — the v1 div_pattern scan above already covers exercises.
        'example': 'example',
    }
    if with_hashes:
        class_type_map = dict(class_type_map, exercise='exercise',
                              infobox='infobox')
        div_matches = []
        for m in re.finditer(r'^:{3,}\s*\{([^}]*)\}', markdown_content,
                             flags=re.MULTILINE):
            attr_text = m.group(1)
            idm = re.search(r'#([A-Za-z0-9_:-]+)', attr_text)
            div_classes = re.findall(r'\.([A-Za-z0-9_-]+)', attr_text)
            env_class = next((c for c in div_classes if c in class_type_map), None)
            # ::: {.exercise .lab} is a lab problem: its own per-chapter counter
            # and an "L"-prefixed number ("Problem L4.1") in the renderer. This
            # only reflects the raw class list here; it is scoped to exercise
            # anchors below once the anchor's final type is resolved.
            is_lab = 'lab' in div_classes
            # ::: {.exercise .starred} is a marked problem — harder, or set to a
            # different cohort. Unlike .lab it is a MODIFIER, not a kind: no
            # counter of its own, and it composes with .lab. Scoped to exercise
            # anchors below for the same reason .lab is.
            is_starred = 'starred' in div_classes
            # infoboxes are cross-referenced by their title, not a number, so
            # carry it through to the anchor (see numbering.py).
            tm = re.search(r'title="([^"]*)"', attr_text)
            title = tm.group(1) if tm else None
            if idm and env_class:
                div_matches.append((env_class, idm.group(1),
                                    _attr_hash(attr_text), title, is_lab,
                                    is_starred))
            elif env_class:
                # hash-only env (::: {.exercise h="8y"}): no explicit #id, so key
                # the anchor on its short hash. The filter renders the box with
                # id=hash, so cross-refs ([8y]{.hashref}) resolve and scroll to it.
                h = _attr_hash(attr_text)
                if h:
                    div_matches.append((env_class, h, h, title, is_lab,
                                        is_starred))
    else:
        div_matches = [(m.group(1), m.group(2), None, None, False, False)
                       for m in re.finditer(div_pattern, markdown_content)]

    for (env_class, full_id, div_hash, div_title, div_lab,
            div_starred) in div_matches:
        anchor_id = full_id
        anchor_type = class_type_map.get(env_class, 'anchor')

        # Allow optional colon-prefixed IDs to override type, but keep the full id intact
        if ':' in full_id:
            prefix, _ = full_id.split(':', 1)
            type_map = {
                'def': 'definition',
                'cmt': 'comment',
                'thm': 'theorem',
                'exe': 'exercise',
                'exa': 'example',
            }
            anchor_type = type_map.get(prefix, anchor_type)

        # An id-first typed div (::: {#exa:x .example}) is matched by the typed
        # scan above AS WELL, so reaching this already-seen is the normal case,
        # not a duplicate. Genuine duplicates are reported once, up front, by
        # _warn_duplicate_ids.
        if anchor_id in found_ids:
            continue

        anchor = {
            'id': anchor_id,
            'type': anchor_type,
            'level': None,
            'title': div_title
        }
        if div_hash:
            anchor['hash'] = div_hash
        # lab is exercise-only: ::: {.example .lab} or ::: {.infobox .lab}
        # must not be stamped, even though div_lab was computed from the
        # raw class list before the anchor's final type was resolved.
        if div_lab and anchor_type == 'exercise':
            anchor['lab'] = True
        # Same guard, same reason: ::: {.example .starred} is an example that
        # happens to carry the class, not a starred problem. Omitted rather
        # than set False, so an unstarred book's artifact is unchanged.
        if div_starred and anchor_type == 'exercise':
            anchor['starred'] = True
        anchors.append(anchor)
        found_ids.add(anchor_id)

    # Also find standalone IDs (not on headings, not typed) as generic anchors
    for match in re.finditer(standalone_pattern, markdown_content):
        anchor_id = match.group(1)

        # Skip if already found as heading or typed anchor
        if anchor_id in found_ids:
            continue

        # Check if this is part of a heading (already handled)
        is_heading = False
        for line in lines:
            if anchor_id in line and re.match(heading_pattern, line):
                is_heading = True
                break

        if not is_heading:
            anchors.append({
                'id': anchor_id,
                'type': 'anchor',  # Generic anchor
                'level': None,
                'title': None
            })
            found_ids.add(anchor_id)

    return anchors

# --- fenced-div scanning ---------------------------------------------------
# Pandoc opens a fenced div with a run of >= 3 colons plus an attribute block
# and closes it with a bare colon run; it pairs them by nesting, not by length,
# so `::::` and `:::` are interchangeable and authors mix them freely. The
# extractors below were originally regexes keyed to one exact spelling
# (`::: {.exercise #exe:…}` with a bare `::: {.exercise-solution}` closer),
# which no parody-native book writes — every such book shipped empty
# `solutions`/`problems` buckets until this was rewritten to scan fences.

_FENCE_OPEN = re.compile(r'^(:{3,})[ \t]*\{(.*)\}[ \t]*$')
# Pandoc's brace-less shorthand: `::: exercise-solution` is `{.exercise-solution}`.
# systems-parody writes every div this way. Missing it is worse than just losing
# those divs — an unrecognised opener leaves its closing `:::` to be read as the
# closer of the enclosing div, so the surrounding structure decodes wrong too.
_FENCE_OPEN_WORD = re.compile(r'^(:{3,})[ \t]+([A-Za-z][A-Za-z0-9_-]*)[ \t]*$')
_FENCE_CLOSE = re.compile(r'^:{3,}[ \t]*$')


def _fence_has_class(attrs, name):
    """True if the attribute block carries `.name` as a whole class token, so
    `.exercise` does not match `.exercise-solution`."""
    return re.search(r'(?<![-\w])\.' + re.escape(name) + r'(?![-\w])',
                     attrs) is not None


def _fence_attr(attrs, name):
    m = re.search(r'(?<![-\w])' + re.escape(name)
                  + r'=(?:"([^"]*)"|\'([^\']*)\'|([^\s}]+))', attrs)
    if not m:
        return None
    return m.group(1) or m.group(2) or m.group(3)


def _fence_identity(attrs):
    """The key filter.lua's `exercise()` gives this div: the explicit
    identifier when there is one, otherwise the `h=` short hash. The bucket key
    doubles as an anchor link target, so the two MUST agree."""
    m = re.search(r'#([A-Za-z0-9_:.-]+)', attrs)
    if m:
        return m.group(1)
    return _fence_attr(attrs, 'h')


_CODE_FENCE = re.compile(r'^(`{3,}|~{3,})(.*)$')


def _mask_html_comments(text):
    """Blank the inside of <!-- … --> spans, keeping every newline so line
    indices still address the original text.

    Commented-out content is not content — and, more sharply, these books wrap
    code fences in comments (`<!-- ``` c … ``` -->`). The opening fence hides
    behind the `<!--` while the closing one starts the line, so a scanner that
    just toggles on ``` desynchronises and treats the rest of the file as code.
    """
    return re.sub(r'<!--.*?-->',
                  lambda m: re.sub(r'[^\n]', ' ', m.group(0)),
                  text, flags=re.S)


def _scan_fenced_divs(lines):
    """Every fenced div as (open_index, close_index, attrs).

    Colon runs inside a fenced code block are content, not fences — a solution
    holding a listing would otherwise close the div early. Code fences follow
    the CommonMark rule: any run of >= 3 backticks/tildes opens a block, and
    only a bare run of the same character and at least the same length closes
    it, so ```` ```{=latex} ```` inside a block stays content.
    """
    scan = _mask_html_comments('\n'.join(lines)).split('\n')
    spans, stack = [], []
    in_code, fence_char, fence_len = False, None, 0
    for i, line in enumerate(scan):
        s = line.strip()
        m = _CODE_FENCE.match(s)
        if m:
            run, info = m.group(1), m.group(2).strip()
            if not in_code:
                in_code, fence_char, fence_len = True, run[0], len(run)
            elif run[0] == fence_char and len(run) >= fence_len and not info:
                in_code, fence_char, fence_len = False, None, 0
            continue
        if in_code:
            continue
        m = _FENCE_OPEN.match(s)
        if m:
            stack.append((i, m.group(2)))
            continue
        m = _FENCE_OPEN_WORD.match(s)
        if m:
            stack.append((i, '.' + m.group(2)))
        elif _FENCE_CLOSE.match(s) and stack:
            open_index, attrs = stack.pop()
            spans.append((open_index, i, attrs))
    spans.sort()
    return spans


def _iter_exercises(lines):
    """(key, attrs, open_index, close_index) for each identifiable exercise div,
    plus the full span list so callers can look inside without rescanning."""
    spans = _scan_fenced_divs(lines)
    found = []
    for open_index, close_index, attrs in spans:
        if not _fence_has_class(attrs, 'exercise'):
            continue
        key = _fence_identity(attrs)
        if key is not None:
            found.append((key, attrs, open_index, close_index))
    return found, spans


def extract_exercise_solutions(content):
    """
    Extract exercise solutions from exercise-solution divs.
    Returns a tuple: (content_without_solutions, solutions_dict)
    where solutions_dict maps exercise IDs to their solution HTML and metadata.
    Each solution entry is a dict with 'content', 'title', and optionally other metadata.
    """
    lines = content.split('\n')
    exercises, spans = _iter_exercises(lines)

    solutions = {}
    cuts = []
    for key, attrs, open_index, close_index in exercises:
        for sol_open, sol_close, sol_attrs in spans:
            if not (open_index < sol_open and sol_close < close_index):
                continue
            if not _fence_has_class(sol_attrs, 'exercise-solution'):
                continue
            solutions[key] = {
                'content': '\n'.join(lines[sol_open + 1:sol_close]).strip(),
                'title': _fence_attr(attrs, 'title'),
                # read off the EXERCISE's attrs, not the solution's: the mark
                # belongs to the problem and the solution inherits it.
                'starred': _fence_has_class(attrs, 'starred'),
            }
            cuts.append((sol_open, sol_close))
            break

    # Drop the solution divs, last first so earlier indices stay valid.
    for sol_open, sol_close in sorted(cuts, reverse=True):
        del lines[sol_open:sol_close + 1]

    return '\n'.join(lines), solutions

def extract_exercise_problems(content):
    """
    Extract exercise problem-statement bodies from `.exercise` divs, keyed the
    way the renderer keys them (explicit id, else the `h=` hash).

    Intended to run on the output of `extract_exercise_solutions`, so any nested
    `::: {.exercise-solution}` div has already been removed; the body captured
    here is therefore just the problem statement.

    Returns a dict mapping exercise IDs to {'title': str|None, 'content': markdown_body}.
    """
    lines = content.split('\n')
    exercises, _ = _iter_exercises(lines)
    return {
        key: {
            'title': _fence_attr(attrs, 'title'),
            'content': '\n'.join(lines[open_index + 1:close_index]).strip(),
            'starred': _fence_has_class(attrs, 'starred'),
        }
        for key, attrs, open_index, close_index in exercises
    }


def _unwrap_web_markdown_blocks(md):
    """The web half of a {=latex}/{=markdown} dual-source pair is a raw
    ```{=markdown} block, which pandoc DROPS in html output. Unwrap such blocks
    so their content is parsed as ordinary markdown (and renders); the {=latex}
    half still drops on the web. Print does the reverse via print.lua."""
    return re.sub(r'^```\{=markdown\}[ \t]*\n(.*?)\n```[ \t]*$',
                  lambda m: m.group(1), md, flags=re.S | re.M)


def _unwrap_subequations(md):
    r"""LaTeX \begin{subequations} groups a run of aligned equations under one
    number with lettered rows (3.5a, 3.5b, …). pandoc drops the environment in
    html output (the math vanishes), so rewrite each group as a fenced div the
    web renderer understands:

        ::: {.subequations #eq:parent}
        \begin{align} … \end{align}
        :::

    The parent \label (if any) becomes the div id — the whole-group cross-ref
    target ("equation (3.5)"); the inner \label{eq:..}s stay in the math for the
    renderer to turn into per-row \tags. An unlabelled group still gets a
    synthetic id so it numbers in document order (it is just never referenced)."""
    n = [0]

    def repl(mo):
        parent, inner = mo.group(1), mo.group(2)
        if not parent:
            n[0] += 1
            parent = f"eq:subeqs-{n[0]}"
        return f"\n::: {{.subequations #{parent}}}\n{inner.strip()}\n:::\n"

    return re.sub(
        r'\\begin\{subequations\}(?:[ \t]*\\label\{(eq:[A-Za-z0-9_:-]+)\})?'
        r'(.*?)\\end\{subequations\}',
        repl, md, flags=re.S)


def convert_solution_to_html(solution_markdown, chapter_dir, cloze_mode=None,
                             solutions=False):
    """Convert solution markdown content to HTML using pypandoc.

    cloze_mode overrides PARODY_CLOZE_MODE for this one run. Solutions pass
    "full": blanking the answer inside an answer key is nonsense. Problem
    bodies pass nothing and keep the build's ambient mode.

    solutions=True marks the run as answer-key content (PARODY_SOLUTIONS), so
    the filter keeps `.solutions-only` blocks. It is off by default: every
    other caller feeds reader-visible html.
    """
    import os
    import tempfile

    filter_path = Path(__file__).parent.parent / "filters" / "filter.lua"

    # Create a temporary file for the solution content
    with tempfile.NamedTemporaryFile(mode='w', suffix='.md', delete=False,
                                     dir=chapter_dir) as temp_file:
        temp_file.write(_unwrap_subequations(
            _unwrap_web_markdown_blocks(solution_markdown)))
        temp_file.flush()

        saved_mode = os.environ.get("PARODY_CLOZE_MODE")
        if cloze_mode is not None:
            os.environ["PARODY_CLOZE_MODE"] = cloze_mode
        saved_solutions = os.environ.get("PARODY_SOLUTIONS")
        if solutions:
            os.environ["PARODY_SOLUTIONS"] = "1"
        try:
            html = pypandoc.convert_file(
                temp_file.name, 'html+raw_tex',
                format='markdown-smart-markdown_in_html_blocks+raw_tex+tex_math_dollars+grid_tables',
                extra_args=[
                    f"--lua-filter={filter_path}",
                    "--wrap=none",
                    "--mathjax",
                ]
            )
        finally:
            if cloze_mode is not None:
                if saved_mode is None:
                    os.environ.pop("PARODY_CLOZE_MODE", None)
                else:
                    os.environ["PARODY_CLOZE_MODE"] = saved_mode
            if solutions:
                if saved_solutions is None:
                    os.environ.pop("PARODY_SOLUTIONS", None)
                else:
                    os.environ["PARODY_SOLUTIONS"] = saved_solutions
            try:
                os.unlink(temp_file.name)
            except:
                pass

    # Post-process HTML
    html = _post_process_html_for_anchors(html)
    return html

def resolve_section_draft(declared, chapter_draft):
    """Whether a section is effectively a draft.

    One rule, in one place, because BOTH producers need it — the artifact
    writer and the print writer — and a second copy is how they drift.
    ``declared`` is the section's own front-matter ``draft:`` (None when it says
    nothing): absent inherits the chapter, an explicit value overrides it in
    either direction, so a draft section can sit in a released chapter and a
    released section in a draft one.
    """
    return bool(chapter_draft) if declared is None else bool(declared)


def load_section(chapter_dir, section_slug, with_hashes=False, transform=None,
                 section_file=None, variants=None):
    # section_file overrides the default <slug>.md filename so an edition can
    # read a forked overlay (<slug>.<edition>.md) while the slug — the stable
    # cross-ref/hash identity — stays the same across editions.
    section_path = chapter_dir / (section_file or f"{section_slug}.md")
    with open(section_path, "r", encoding="utf-8") as f:
        raw = f.read()

    # Separate YAML front matter and markdown content
    if raw.startswith("---"):
        _, frontmatter, content = raw.split("---", 2)
        meta = yaml.safe_load(frontmatter.strip())
    else:
        raise ValueError(f"Missing frontmatter in {section_path}")

    if transform is not None:
        content = transform(content)

    if variants:
        from ..variants import environment_with_variant_class, variant_classes
        # The body starts after the front matter; report file-relative lines.
        offset = raw.count('\n', 0, len(raw) - len(content))
        bad = environment_with_variant_class(content, variant_classes(variants))
        if bad:
            line, message = bad[0]
            raise ValueError(f"{section_path}:{line + offset}: {message}")

    # Extract solutions before processing content
    content_without_solutions, solutions_markdown = extract_exercise_solutions(content)

    # Convert solution markdown to HTML
    solutions_html = {}
    for exercise_id, solution_data in solutions_markdown.items():
        # solution_data is now a dict with 'content' and 'title'
        # cloze_mode="full": an answer key must not blank its own answers.
        solution_content_html = convert_solution_to_html(
            solution_data['content'], chapter_dir, cloze_mode="full",
            solutions=True)
        solutions_html[exercise_id] = {
            'content': solution_content_html,
            'title': solution_data.get('title'),
            'starred': bool(solution_data.get('starred')),
        }

    # Extract problem bodies (used by the exam print view). Runs on the
    # solution-stripped content so the captured body is the problem statement only.
    problems_markdown = extract_exercise_problems(content_without_solutions)
    problems_html = {}
    for exercise_id, problem_data in problems_markdown.items():
        problem_content_html = convert_solution_to_html(problem_data['content'], chapter_dir)
        problems_html[exercise_id] = {
            'content': problem_content_html,
            'title': problem_data.get('title'),
            'starred': bool(problem_data.get('starred')),
        }

    # Extract anchor IDs from the content (now without solutions)
    anchor_ids = extract_anchor_ids(content_without_solutions,
                                    with_hashes=with_hashes, variants=variants)

    # A labelled item inside a SOLUTION is a cross-reference target too, and the
    # solution bucket is the only place it survives — the html above has the
    # solutions stripped out. With no anchor it can never resolve: 27 of System
    # Dynamics' unresolved web references pointed at one, most of them from
    # inside another solution. Each carries the exercise it belongs to, so the
    # renderer can number it on its own S-series (figure S4.1) and link to the
    # solution's own page rather than the section's.
    #
    # Headings are skipped: only things that carry a NUMBER become targets, and
    # a solution's own headings are not numbered by any consumer. Collecting
    # them would also fail the build for no reader-visible gain — migrated books
    # give two solutions in one section the same "### Matlab {h=ep}", which is
    # invisible while nothing reads those anchors and a duplicate-hash error the
    # moment something does.
    for exercise_id, solution_data in solutions_markdown.items():
        for anchor in extract_anchor_ids(solution_data['content'],
                                         with_hashes=with_hashes,
                                         variants=variants):
            if anchor.get('type') == 'heading':
                continue
            anchor['solution'] = exercise_id
            anchor_ids.append(anchor)

    # Section-level short hash (schema v2): front matter `hash:` key
    section_hash = None
    if with_hashes and meta.get('hash') is not None:
        section_hash = str(meta['hash'])

    # Add the section's frontmatter ID as a heading anchor for cross-referencing
    if 'id' in meta and meta['id']:
        section_id = str(meta['id'])  # Ensure ID is a string (YAML may parse numeric IDs as integers)
        # Only add if not already in anchors (avoid duplicates)
        if not any(a.get('id') == section_id for a in anchor_ids if isinstance(a, dict)):
            section_anchor = {
                'id': section_id,
                'type': 'heading',
                'level': 2,  # Section-level anchor (matches ## heading level)
                'title': meta.get('title', ''),
                'is_section': True  # Mark this as a section-level anchor, not an internal heading
            }
            if section_hash:
                section_anchor['hash'] = section_hash
            anchor_ids.insert(0, section_anchor)

    # Create a temporary file with the content to preserve directory context
    import tempfile
    with tempfile.NamedTemporaryFile(mode='w', suffix='.md', delete=False,
                                     dir=chapter_dir) as temp_file:
        temp_file.write(_unwrap_subequations(
            _unwrap_web_markdown_blocks(content_without_solutions.strip())))
        temp_file.flush()

        filter_path = Path(__file__).parent.parent / "filters" / "filter.lua"
        try:
            html = pypandoc.convert_file(temp_file.name, 'html+raw_tex',
                                       format='markdown-smart-markdown_in_html_blocks+raw_tex+tex_math_dollars+grid_tables',
                                       extra_args=[
                                           f"--lua-filter={filter_path}",
                                           "--wrap=none",
                                           "--mathjax",
                                       ])
        finally:
            # Clean up temporary file
            import os
            try:
                os.unlink(temp_file.name)
            except:
                pass

    # Post-process HTML to wrap equations and convert {#id} to id attributes
    html = _post_process_html_for_anchors(html)

    result = {
        "title": meta.get("title", ""),
        "slug": meta.get("slug", section_slug),
        "html": html,
        "anchors": anchor_ids
    }
    if section_hash:
        result["hash"] = section_hash

    # Dimensions this section has variant blocks for, so a reader's toggle can
    # be offered only where it does something. Absent when none.
    if variants:
        from ..variants import html_dimensions
        texts = [html]
        for bucket in (solutions_html, problems_html):
            texts.extend(v['content'] for v in bucket.values())
        dims = html_dimensions(texts, variants)
        if dims:
            result["variants"] = dims

    # The section's own `draft:`, if it declared one. Left ABSENT when it did
    # not, so build_project can tell "inherit" from "explicitly published" —
    # the difference between the two is the whole feature. The resolution
    # against the chapter happens there; load_section has no chapter in scope.
    if meta.get("draft") is not None:
        result["draft"] = bool(meta["draft"])

    # Add solutions if any were found
    if solutions_html:
        result["has_solutions"] = True
        result["solutions"] = solutions_html

    # Add problem bodies if any exercises were found (used by the exam print view).
    if problems_html:
        result["problems"] = problems_html

    # Schema v2: web-publication metadata (drives `parody preview --online-only`
    # for a partial public site, e.g. rtcbook.org). online_only marks a section
    # licensed for the public web subset; online_resources is per-section
    # web-only addenda authored in a sibling <slug>.online.md.
    if with_hashes:
        if meta.get("online_only") or _heading_is_online_only(
                content_without_solutions, section_hash):
            result["online_only"] = True
        online_resources = _load_online_resources(chapter_dir, section_slug)
        if online_resources:
            result["online_resources"] = online_resources

    return result


_ONLINE_HEADING_RE = re.compile(
    r'^#{1,6}\s+.*\{[^}]*\.online-only[^}]*\}\s*$', re.M)


def _heading_is_online_only(content, section_hash=None):
    """True if the section is marked `.online-only` (meta's marker for sections
    published to the web but not the print book). Prefers the heading carrying
    the section's own hash (robust when generated content, e.g. the parts-list
    catalog, is injected ahead of it); falls back to the leading heading."""
    if section_hash:
        for line in content.splitlines():
            s = line.strip()
            if s.startswith("#") and ".online-only" in s and (
                    f'h="{section_hash}"' in s or f'h={section_hash}' in s):
                return True
    for line in content.lstrip().splitlines():
        s = line.strip()
        if not s or s.startswith("<!--"):
            continue
        if s.startswith("#"):
            return bool(_ONLINE_HEADING_RE.match(s))
        # stop at the first non-heading content block
        return False
    return False


def _load_online_resources(chapter_dir, section_slug):
    """Render a sibling <slug>.online.md (per-section web-only addenda) to HTML.
    Returns None when absent or a placeholder ('No online resources')."""
    path = chapter_dir / f"{section_slug}.online.md"
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        try:
            _, _fm, text = text.split("---", 2)
        except ValueError:
            pass
    text = text.strip()
    if not text or text.lower().rstrip(".") == "no online resources":
        return None
    return convert_solution_to_html(text, chapter_dir)

def convert_notebook(notebook_dir, output_path, convert_jupytext=True, media_root=None):
    notebook_dir = Path(notebook_dir)
    if media_root is not None:
        # Execution-time figure moves read this env var (the figure mover sits
        # several layers below and ancestor code resolved against cwd).
        os.environ["PARODY_MEDIA_ROOT"] = str(Path(media_root).resolve())
    meta = load_yaml(notebook_dir / "__meta.yaml")
    notebook_slug = notebook_dir.name

    if convert_jupytext:
        # First, convert any jupytext files in the notebook directory
        print(f"Converting jupytext files in {notebook_dir}...")
        converted_files = convert_jupytext_files_in_directory(notebook_dir)
        if converted_files:
            print(f"✓ Converted {len(converted_files)} jupytext files")

    output = {
        "schema_version": SCHEMA_VERSION,
        "generator": f"parody {__version__}",
        "source_commit": get_source_commit(notebook_dir),
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "title": meta.get("title", ""),
        "author": meta.get("author", []),
        "description": meta.get("description", ""),
        "acronym": meta.get("acronym", ""),
        "cover_image": meta.get("cover_image", ""),
        "pdf_file": meta.get("pdf_file", ""),
        "chapters": []
    }

    requested_code_files = set()

    for chapter_slug in meta.get("chapter_slugs", []):
        chapter_yaml = load_yaml(notebook_dir / f"_chapter_{chapter_slug}.yaml")
        chapter_dir = notebook_dir / f"chapter_{chapter_slug}"

        if convert_jupytext:
            # Convert jupytext files in this chapter directory
            chapter_converted = convert_jupytext_files_in_directory(chapter_dir)
            if chapter_converted:
                print(f"✓ Converted {len(chapter_converted)} jupytext files in chapter {chapter_slug}")

        chapter_data = {
            "title": chapter_yaml.get("title", ""),
            "slug": chapter_slug,
            "sections": []
        }
        for section_slug in chapter_yaml.get("section_slugs", []):
            for path in get_section_download_paths(chapter_dir, section_slug):
                requested_code_files.add((chapter_dir.name, path))
            section_data = load_section(chapter_dir, section_slug)
            chapter_data["sections"].append(section_data)

        output["chapters"].append(chapter_data)

    # Copy only requested code files to media directory
    if requested_code_files:
        print("Copying requested code files to media...")
        files_copied = copy_selected_code_files_to_media(
            notebook_dir,
            notebook_slug,
            requested_code_files,
            media_root=media_root
        )
        if files_copied > 0:
            print(f"✓ Copied {files_copied} code files to media/notebooks/{notebook_slug}/")

    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2)

    print(f"Notebook JSON written to {output_path}")

if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("Usage: python convert_notebook_md_to_json.py <input_dir> <output_json>")
        sys.exit(1)

    input_dir = sys.argv[1]
    output_json = sys.argv[2]

    convert_notebook(input_dir, output_json)

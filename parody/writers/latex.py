"""Print-PDF writer (Phase 3).

Pipeline, ported from rtc-book's common.mk + meta-book Makefile:

    section .md --pandoc(-t latex, print.lua, pandoc-crossref, --biblatex)--> .tex
    main.tex template (\\input per section) --latexmk(lualatex, -shell-escape,
    biber)--> PDF

Targets mirror meta-book: full book, solutions manual (\\issolution),
single section. The generic profile (parody/profiles/print/) supplies the
environments; book-private classes/fonts (MIT Press) come from the content
repo via profile_dir override.
"""

import collections
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from string import Template

from ..config import load_project
from .artifact import resolve_section_draft
from .pagemap import (build_ranges, insert_section_mark, read_pagemap,
                      write_sidecar)

# tex_math_single_backslash: parse \(...\)/\[...\] as math too (some raw-HTML
# tables write math that way, e.g. \(r(t)\) in cells — without it pandoc escapes
# the backslashes to \textbackslash( and the math leaks as literal text).
PANDOC_FROM = ("markdown-markdown_in_html_blocks+raw_tex+tex_math_dollars"
               "+tex_math_single_backslash")
TEXBIN_FALLBACKS = ["/Library/TeX/texbin", "/usr/local/texlive/bin"]
# Appended to an animated figure's print caption (print.lua carries the same
# default for builds that bypass this writer).
ANIMATION_NOTE_DEFAULT = "(Animated in the online edition.)"


def _tool_env():
    env = os.environ.copy()
    # minted shells out to pygmentize; when parody runs from an unactivated
    # venv the venv bin (where pygmentize lives) isn't on PATH, so prepend it.
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    extra = [p for p in TEXBIN_FALLBACKS if Path(p).is_dir()]
    local_bin = Path.home() / ".local" / "bin"
    if local_bin.is_dir():
        extra.append(str(local_bin))
    if extra:
        env["PATH"] = env["PATH"] + os.pathsep + os.pathsep.join(extra)
    # xsim writes whole exercise/solution bodies as single .xsim lines;
    # big solutions overflow TeX's default input buffer (200k). Web2c
    # texmf.cnf values are overridable via same-name env vars.
    env.setdefault("buf_size", "2000000")
    return env


def have_tool(name):
    return shutil.which(name, path=_tool_env()["PATH"]) is not None


def section_to_latex(section_md, output_tex, resource_dir=None, crossref=True, input_root=None):
    """Convert one section .md to a .tex fragment via pandoc + print.lua.

    ``input_root``: the directory latexmk runs in, when the fragment is not at
    the book build's sections/<ch>/<sec>.tex (the twin's pages/).
    """
    import pypandoc

    filter_path = Path(__file__).parent.parent / "filters" / "print.lua"
    args = [
        f"--lua-filter={filter_path}",
        "--biblatex",
        "-M", "cref=True",
        "--wrap=none",
    ]
    if crossref and have_tool("pandoc-crossref"):
        args += ["-F", shutil.which("pandoc-crossref", path=_tool_env()["PATH"])]
    if resource_dir:
        args += [f"--resource-path={resource_dir}"]
    output_tex = Path(output_tex)
    output_tex.parent.mkdir(parents=True, exist_ok=True)
    # pypandoc needs cwd at the section dir so includes resolve relative paths;
    # it changes there before opening the file, so the file's path is absolute.
    section_md = Path(section_md).resolve()
    tex = pypandoc.convert_file(
        str(section_md), "latex", format=PANDOC_FROM, extra_args=args,
        cworkdir=str(section_md.parent),
    )
    tex = _externalize_exercise_verbatim(tex, output_tex, input_root)
    tex = _detoxify_exercise_longtables(tex)
    output_tex.write_text(tex, encoding="utf-8")
    return output_tex


_EXERCISE_ENV_RE = re.compile(
    r"\\begin\{(exercise|labexercise|solution|labsolution)\}"
    r".*?\\end\{\1\}", re.S)
_MINTED_RE = re.compile(
    r"\\begin\{(minted|listingsbox|listingsboxfloat)\}.*?\\end\{\1\}", re.S)


def _externalize_exercise_verbatim(tex, output_tex, input_root=None):
    """Move minted blocks inside xsim environments to \\input'd side files.

    xsim collects exercise/solution bodies by re-tokenizing them, which
    destroys the line structure verbatim scanning needs — minted inside an
    exercise dies with 'Paragraph ended before \\FV@BeginScanning'. The
    ancestor meta-book avoided this by \\input-ing code from side files;
    do the same mechanically. \\input paths are relative to the latexmk
    cwd (the build dir), two levels up from sections/<ch>/<sec>.tex, or
    relative to ``input_root`` when given.
    """
    output_tex = Path(output_tex)
    counter = 0

    def externalize(env_match):
        def to_input(minted_match):
            nonlocal counter
            counter += 1
            side = output_tex.with_name(f"{output_tex.stem}-verb{counter}.tex")
            side.write_text(minted_match.group(0) + "\n", encoding="utf-8")
            if input_root is not None:
                rel = side.resolve().relative_to(Path(input_root).resolve()).as_posix()
            else:
                rel = f"sections/{output_tex.parent.name}/{side.name}"
            return f"\\input{{{rel}}}"
        return _MINTED_RE.sub(to_input, env_match.group(0))

    return _EXERCISE_ENV_RE.sub(externalize, tex)


# longtable is a page-breaking float-like environment. xsim re-tokenizes an
# exercise body to collect it, and longtable's counter machinery does not
# survive that: the build dies with "No counter 'none' defined" and produces
# no PDF at all. A table inside an exercise should not be page-breaking
# anyway — it is already inside a box that cannot break sensibly.
_LONGTABLE_RE = re.compile(r"\\begin\{longtable\}(\[[^\]]*\])?", re.S)


def _detoxify_exercise_longtables(tex):
    """Turn longtables inside xsim environments into plain tabulars.

    Same failure family as the minted problem above: xsim collects an exercise
    body by re-tokenizing it, which some environments cannot survive. Here the
    build does not just lose the content — it produces no PDF.
    """
    def fix(env_match):
        body = env_match.group(0)
        if "\\begin{longtable}" not in body:
            return body
        body = _LONGTABLE_RE.sub(r"\\begin{tabular}", body)
        body = body.replace("\\end{longtable}", "\\end{tabular}")
        # longtable-only row commands mean nothing to tabular
        for macro in ("\\endfirsthead", "\\endhead", "\\endfoot",
                      "\\endlastfoot"):
            body = body.replace(macro, "")
        return body

    return _EXERCISE_ENV_RE.sub(fix, tex)


def section_frontmatter(md_path):
    """The section's YAML front matter as a dict ({} when it has none)."""
    import yaml

    raw = Path(md_path).read_text(encoding="utf-8")
    if not raw.startswith("---"):
        return {}
    parts = raw.split("---", 2)
    if len(parts) != 3:
        return {}
    try:
        return yaml.safe_load(parts[1]) or {}
    except yaml.YAMLError:
        return {}


# \section / \section* / \lab — the commands print.lua emits for a section's
# OWN heading. \subsection and below are headings WITHIN a section and must not
# be mistaken for one (a book whose sections open with ## would otherwise keep
# losing its titles) — UNLESS the subheading claims the section's own id or
# short hash, which _promote_own_heading handles.
_OWN_HEADING = re.compile(r"\\(?:section\*?|lab)\s*[\[{]")


_SUB_HEADING = re.compile(r"\\(?:sub)+section(\*?)\s*\{")


def _promote_own_heading(tex, labels):
    r"""Raise a deeper heading that claims one of ``labels`` to ``\section``.

    RTC writes one of its sections as ``## Title {#workspace h="xa"}``, which
    pandoc renders as ``\subsection`` — so _OWN_HEADING misses it and a second,
    synthesized heading used to go above it. That printed the title twice (the
    synthesized copy carrying its markdown backticks, since it inserts the
    front-matter string rather than the converted one) and claimed the section's
    id and hash a SECOND time, so drop_duplicate_labels saw an ambiguous name
    and dropped both — after which every ``[xa]{.hashref}`` printed as ``??``.

    Merely leaving the subheading alone is not the fix either: the section then
    nests under its predecessor, losing its TOC entry and its own number — which
    is what print did before headings were synthesized at all. Promoting keeps
    one title, at section level, with one set of labels.

    Returns the rewritten tex, or None when no such heading is there (a ``##``
    subheading claiming none of the section's names is a real subheading, and
    the caller still synthesizes a title above it).
    """
    for value in labels:
        m = re.search(r"\\label\{%s\}" % re.escape(value), tex)
        if not m:
            continue
        # the nearest sectioning command BEFORE the label is the one carrying it
        owner = None
        for cand in _SUB_HEADING.finditer(tex, 0, m.start()):
            owner = cand
        if owner is None:
            continue
        # ...and a section's OWN heading opens it. A subheading further down
        # that happens to claim one of the section's names is a subheading:
        # promoting it would retitle the section after it and drop the real
        # title entirely. Both of math's `problems` sections carry a front
        # matter id naming a heading in their body, and they must keep saying
        # "Problems".
        if tex[:owner.start()].strip():
            continue
        return (tex[:owner.start()] + "\\section%s{" % owner.group(1)
                + tex[owner.end():])
    return None


def synthesize_section_heading(tex, meta, slug):
    """Prepend ``\\section{title}`` when the section carries no heading itself.

    Across parody books a section's title lives in front matter and the
    CONSUMER renders it — parody-web's template does (``title_in_html``). Print
    had no such step, so a book following the convention lost every section
    heading: no title, no TOC entry, subsections dropping to 1.0.x, and no
    \\label, so cross-references to the section dangled.

    Returns ``tex`` unchanged when the section already owns a heading, or when
    it is a chapter lead-in (whose heading is the ``\\chapter`` itself, exactly
    as parody-web renders it). A deeper heading that claims the section's own id
    or short hash is promoted rather than duplicated — see _promote_own_heading.
    """
    if slug == "lead-in" or _OWN_HEADING.search(tex):
        return tex
    title = str(meta.get("title") or "").strip()
    if not title:
        return tex
    labels = [v for v in (str(meta.get(k) or "").strip() for k in ("id", "hash"))
              if v and v != slug]
    # A heading at ANY level that already CLAIMS this section's id or short hash
    # is the section's own heading, whatever depth it renders at — so promote it
    # instead of writing a second one above it. See _promote_own_heading.
    promoted = _promote_own_heading(tex, labels)
    if promoted is not None:
        return promoted
    heading = "\\section{%s}" % title
    # The same labels headerer_latex hangs off a real heading, so \cref to the
    # section's id or short hash resolves.
    for value in labels:
        heading += "\n\\label{%s}" % value
    return heading + "\n\n" + tex


# An ATX heading of level 1 or 2 at the start of a line: the section's own
# heading, which pandoc renders as \section (or as \subsection, which
# _promote_own_heading raises when it claims the section's own id).
_ATX_OWN_HEADING = re.compile(r"(?m)^#{1,2} \S")


def section_prints_a_heading(slug, meta, body):
    r"""Whether this section emits a ``\section`` — mirroring the branches of
    synthesize_section_heading, read off the SOURCE markdown.

    A draft section is skipped but must still consume its number, and the step
    is only right for a section that had one: a chapter lead-in emits no
    heading (the ``\chapter`` is its heading), and neither does a section
    carrying no front-matter title and no heading of its own. Stepping for one
    of those would hand the skipped section a number it never had, moving every
    section after it — the exact disagreement between print and web that this
    feature must not introduce.
    """
    if slug == "lead-in":
        return False
    if _ATX_OWN_HEADING.search(body or ""):
        return True
    return bool(str((meta or {}).get("title") or "").strip())


def strip_frontmatter(md_path, dest_path, transform=None, hook=None):
    """Write a copy of the section with YAML frontmatter removed (pandoc
    would otherwise interpret stray frontmatter keys), applying any
    plugin content transforms.

    ``hook(md_path, body)`` runs on the body BEFORE the transforms. The twin
    build's sentence marks use it, so they land on the same text the
    translate step cut into chunks."""
    raw = Path(md_path).read_text(encoding="utf-8")
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            raw = parts[2]
    if hook is not None:
        raw = hook(Path(md_path), raw)
    if transform is not None:
        raw = transform(raw)
    Path(dest_path).write_text(raw.strip() + "\n", encoding="utf-8")
    return dest_path


_PRINT_ENV_KEYS = ("PARODY_PROJECT_DIR", "PARODY_NOTEBOOK_SLUG",
                   "PARODY_SVG_CACHE", "PARODY_CHAPTER_DIR",
                   "PARODY_CLOZE_MODE", "PARODY_FIGURES_BUILD",
                   "PARODY_PYTHON", "PARODY_ANIMATION_NOTE",
                   "PARODY_SECTION_URL", "PARODY_LABELS",
                   "PARODY_VARIANT_KEEP", "PARODY_VARIANT_DROP")

# A bib entry's key: `@book{Rowell1997,` (or `@book(Rowell1997,`).
_BIB_KEY_RE = re.compile(r"^\s*@(\w+)\s*[{(]\s*([^,\s]+)\s*,", re.M)


def bibliography_keys(bib_path):
    """The entry keys of a .bib file (@string/@preamble/@comment are not entries)."""
    try:
        text = Path(bib_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [key for kind, key in _BIB_KEY_RE.findall(text)
            if kind.lower() not in ("string", "preamble", "comment")]


def label_census(project):
    """Every label the book's print defines, as print.lua reads them off each
    section (its census mode), plus the chapter labels main.tex emits.

    print.lua converts one section at a time, so on its own it cannot tell that
    `[@go]` names a chapter or `[@b4]` a section three chapters on; without
    this they printed as citations, "[go]". Every source a chapter has is read,
    drafts and edition overlays included: a name only matters when a citation
    uses it, and one that names nothing printed is unresolved either way.
    """
    import pypandoc
    from concurrent.futures import ThreadPoolExecutor

    labels = set()
    sources = []
    for chapter in project.chapters:
        labels.update(v for v in (chapter.slug, chapter.hash) if v)
        for slug in chapter.section_slugs:
            sources += [p for p in [chapter.directory / f"{slug}.md",
                                    *sorted(chapter.directory.glob(f"{slug}.*.md"))]
                        if p.is_file()]
    pandoc = pypandoc.get_pandoc_path()
    filter_path = Path(__file__).parent.parent / "filters" / "print.lua"
    env = {**os.environ, "PARODY_LABEL_CENSUS": "1"}

    def census(path):
        proc = subprocess.run(
            [pandoc, "-f", PANDOC_FROM, "-t", "plain", "--wrap=none",
             f"--lua-filter={filter_path}", str(path)],
            capture_output=True, text=True, env=env)
        if proc.returncode != 0:
            print(f"⚠️  label census failed for {path}: {proc.stderr.strip()}")
            return []
        return proc.stdout.split()

    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 1)) as pool:
        for names in pool.map(census, sources):
            labels.update(names)
    return labels


def write_label_census(project, into):
    """Write the census print.lua reads from PARODY_LABELS; returns its path."""
    import json

    path = Path(into) / "labels.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    bibkeys = bibliography_keys(project.bibliography) if project.bibliography else []
    path.write_text(json.dumps({"labels": sorted(label_census(project)),
                                "bibkeys": sorted(bibkeys)}, indent=0),
                    encoding="utf-8")
    return path


def variant_env(project, variants=None):
    """(keep, drop): space-separated option classes for print.lua."""
    from ..variants import select_variants

    dims = project.variants
    chosen = select_variants(dims, [f"{n}={o}" for n, o in (variants or {}).items()])
    keep = [d.option_class(chosen[n]) for n, d in dims.items()]
    drop = [d.option_class(o) for n, d in dims.items()
            for o in d.options if o != chosen[n]]
    return " ".join(keep), " ".join(drop)


@contextmanager
def print_env(project, project_dir, build_dir, cloze_mode, active_meta,
              variants=None):
    """The environment print.lua reads while sections convert; restored after.

    Yields the book's online base URL ("" when none), for PARODY_SECTION_URL.
    Shared by build_pdf and the twin build, so a translated page converts
    exactly as its English page did.

    ``variants`` ({dimension: option}; None = every default) picks the one
    option of each reader-selectable dimension the print keeps.
    """
    saved = {k: os.environ.get(k) for k in _PRINT_ENV_KEYS}
    try:
        os.environ["PARODY_PROJECT_DIR"] = str(project_dir)
        os.environ["PARODY_NOTEBOOK_SLUG"] = project.slug
        os.environ["PARODY_SVG_CACHE"] = str(Path(build_dir) / "svg-cache")
        # print.lua needs the mode only for figure variants; TeX branches on
        # \clozemode for everything else.
        os.environ["PARODY_CLOZE_MODE"] = cloze_mode
        # Where `parody figures` puts what it built. Figures live there for books
        # using the figures/ layout; books whose art still sits beside its section
        # resolve from the chapter dir as before.
        from .figures import figures_build_dir
        fig_build = figures_build_dir(project)
        os.environ["PARODY_FIGURES_BUILD"] = str(fig_build) if fig_build.is_dir() else ""
        # An animated figure (.gif, …) prints as a still that print.lua extracts by
        # running `python -m parody.stills`. THIS interpreter is the one with parody
        # and Pillow on its path, whatever `python3` on PATH happens to be.
        os.environ["PARODY_PYTHON"] = sys.executable
        # ...and its caption says so. print.animation_note: false (or "") drops it.
        note = (active_meta.get("print") or {}).get("animation_note",
                                                    ANIMATION_NOTE_DEFAULT)
        os.environ["PARODY_ANIMATION_NOTE"] = "" if note in (None, False) else str(note)
        # The note links to the figure on the web, where it plays. The site is
        # print.online_url, else book.companion_url; with neither the note is
        # plain text. parody-web serves a section at <site>/<chapter>/<section>/.
        online = ((active_meta.get("print") or {}).get("online_url")
                  or (active_meta.get("book") or {}).get("companion_url") or "")
        os.environ["PARODY_SECTION_URL"] = ""
        # Which bare keys ([@go]) are labels and which are citations: the
        # whole book's labels and the bibliography's keys (see label_census).
        os.environ["PARODY_LABELS"] = str(write_label_census(project, build_dir))
        # Which variant classes print.lua keeps and which it drops ("" = none).
        keep, drop = variant_env(project, variants)
        os.environ["PARODY_VARIANT_KEEP"] = keep
        os.environ["PARODY_VARIANT_DROP"] = drop
        yield str(online).rstrip("/")
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def run_latexmk(project, project_dir, build_dir):
    """Run the profile's latexmk on build_dir/main.tex; the PDF, or None without TeX."""
    project_dir, build_dir = Path(project_dir), Path(build_dir)
    from .figures import figures_build_dir
    fig_build = figures_build_dir(project)
    env = _tool_env()
    # Section figures (\includegraphics, \inputpgf) stay in the content
    # repo's chapter/assets dirs; let kpathsea find them from the build dir.
    resource_dirs = [str(ch.directory) for ch in project.chapters]
    if fig_build.is_dir():
        resource_dirs.insert(0, str(fig_build))
    assets = project_dir / "assets"
    if assets.is_dir():
        resource_dirs.append(str(assets))
    env["TEXINPUTS"] = "." + os.pathsep + os.pathsep.join(resource_dirs) \
        + os.pathsep + env.get("TEXINPUTS", "")
    # luaotfload resolves \setmainfont{Family} against OSFONTDIR (plus the OS
    # font dirs). Point it at the build dir so fonts a profile bundles there
    # (e.g. a licensed Palatino.ttc copied in with the profile) resolve by
    # family name in ANY environment — notably the Linux print container, where
    # the font is not installed system-wide. Prepend so the bundled font is
    # authoritative, giving identical host/container output.
    env["OSFONTDIR"] = str(build_dir) + os.pathsep + env.get("OSFONTDIR", "")
    if not shutil.which("latexmk", path=env["PATH"]):
        print("⚠️  latexmk not found — wrote LaTeX sources to "
              f"{build_dir}, skipping PDF compilation")
        return None
    result = subprocess.run(
        ["latexmk", "-r", "latexmkrc", "main.tex"],
        cwd=build_dir, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    produced = build_dir / "main.pdf"
    if result.returncode != 0:
        tail = "\n".join(result.stdout.splitlines()[-30:])
        # A profile may run latexmk in force_mode to push past benign non-fatal
        # errors a custom class emits (e.g. MIT Press's NewMath_MIT), so latexmk
        # can exit nonzero yet still produce a complete PDF. Treat that as a
        # warning; only a missing PDF is fatal.
        if not produced.exists():
            raise RuntimeError(
                f"latexmk failed (exit {result.returncode}):\n{tail}")
        print(f"⚠️  latexmk exited {result.returncode} but produced a PDF; "
              f"continuing. Last output:\n{tail}")
    return produced


BUNDLED_PROFILES = Path(__file__).parent.parent / "profiles"
# memoir is the foundational house style; `print` remains as the portable
# stock-book fallback, selectable via --profile print.
DEFAULT_PROFILE = "memoir"
# Support files copied into every build dir regardless of profile (the page-map
# package). Leading underscore: not a selectable profile.
SHARED_PROFILE_DIR = BUNDLED_PROFILES / "_shared"


# QR hash sources: external-URL \myurl/\myurlbottom, and \parodyqr{hash} that
# print.lua/build_pdf drop at each chapter/section heading (companion QR).
_QR_HASH = re.compile(
    r"\\myurl(?:bottom)?\*?(?:\[[^\]]*\])*\{[^}]*\}\{([A-Za-z0-9]+)\}"
    r"|\\parodyqr(?:ch|url)?\{([A-Za-z0-9]+)\}")


def _render_qr_codes(build_dir, companion_url):
    """Pre-render a QR image per companion hash used in the build.

    Covers external-URL \\myurl/\\myurlbottom and the per-chapter/section
    \\parodyqr{hash} headings. The qrcode LaTeX package conflicts with hyperref,
    so instead of drawing the QR in TeX we generate a PNG per hash (encoding the
    companion short link ``companion_url/<hash>``) into the build dir; a profile
    places them with ``\\includegraphics{qr-<hash>}``. No-op (with a warning) if
    segno is absent, so print builds never hard-fail on a missing optional dep.
    """
    hashes = set()
    for tex in build_dir.rglob("*.tex"):
        for m in _QR_HASH.finditer(
                tex.read_text(encoding="utf-8", errors="replace")):
            hashes.add(m.group(1) or m.group(2))
    if not hashes:
        return
    try:
        import segno
    except ImportError:
        print("⚠️  segno not installed — printed QR codes omitted "
              "(pip install segno)")
        return
    base = companion_url.rstrip("/")
    for h in sorted(hashes):
        segno.make(f"{base}/{h}", error="m").save(
            str(build_dir / f"qr-{h}.png"), scale=8, border=2)
    print(f"  qr: rendered {len(hashes)} QR code(s)")


def resolve_profile(profile):
    """Resolve a profile selector to a directory.

    None -> the bundled default profile. A bare name (e.g. "memoir") that
    matches a bundled profile dir under parody/profiles/ resolves to it; any
    value containing a path separator (or not matching a bundled name) is
    treated as a filesystem path so book-private profiles still work.
    """
    if profile is None:
        return BUNDLED_PROFILES / DEFAULT_PROFILE
    name = str(profile)
    if os.sep not in name and (os.altsep or os.sep) not in name:
        candidate = BUNDLED_PROFILES / name
        # names starting with "_" are support dirs (e.g. _shared), not profiles
        if candidate.is_dir() and not name.startswith("_"):
            return candidate
    return Path(profile)


_UNDEFINED_REF = re.compile(r"Reference `([^']*)' on page")
_MISSING_CITE = re.compile(r"Citation `([^']*)' on page")


def _report_log_problems(log_path):
    """Say what the finished build still gets wrong.

    latexmk runs in force_mode so the pass sequence completes even when the
    document has non-fatal problems (see the profiles' latexmkrc) — which means
    nothing else would ever mention them. An undefined cross-reference prints
    as ?? in the PDF and is invisible unless someone reads that page.
    """
    log_path = Path(log_path)
    if not log_path.is_file():
        return
    text = log_path.read_text(encoding="utf-8", errors="replace")
    for label, pattern in (("undefined cross-reference", _UNDEFINED_REF),
                           ("missing citation", _MISSING_CITE)):
        names = sorted(set(pattern.findall(text)))
        if names:
            shown = ", ".join(names[:5])
            more = f" …and {len(names) - 5} more" if len(names) > 5 else ""
            print(f"⚠️  {len(names)} {label}(s): {shown}{more}")


# A heading's id only has to be unique inside its own file; print.lua labels
# every heading with that id, and the whole book shares one flat LaTeX label
# namespace. Three sections that each open "## Stability" all emit
# \label{stability} — and so do headings with no id at all, because pandoc
# generates one from the title ("### Lumping {-}" -> lumping). LaTeX calls that
# "multiply defined" and carries on, so it ships, and a \ref resolves to
# whichever came last.
#
# Counted on the EMITTED .tex rather than the markdown: that is the only place
# both kinds are visible, and it needs no second implementation of pandoc's
# id-generation rules to drift out of step with pandoc's.
_LABEL_RE = re.compile(r"\\label\{([^}]*)\}")


def drop_duplicate_labels(tex_paths, reserved=()):
    r"""Delete every \label whose name more than one place claims.

    Returns the set of names dropped. Deleting ALL of them, rather than keeping
    one, is the point: a reference to an ambiguous name becomes a loud undefined
    reference instead of silently pointing at whichever heading came last. Each
    heading also carries its short hash, which IS unique per book, so the
    cross-references books actually write still resolve.
    """
    # `reserved` names are claimed elsewhere in the document (the chapter
    # labels main.tex emits). They are counted but never rewritten, so a section
    # heading that collides with a chapter slug loses ITS label and the
    # chapter — the target a reader means by that name — keeps one.
    census = collections.Counter(reserved)
    texts = {}
    for path in tex_paths:
        try:
            texts[path] = Path(path).read_text(encoding="utf-8")
        except OSError:
            continue
        census.update(_LABEL_RE.findall(texts[path]))
    dupes = {name for name, n in census.items() if n > 1}
    if not dupes:
        return dupes
    for path, text in texts.items():
        new = _LABEL_RE.sub(
            lambda m: "" if m.group(1) in dupes else m.group(0), text)
        if new != text:
            Path(path).write_text(new, encoding="utf-8")
    return dupes


def _chosen_variants(project, variants):
    """The option chosen per dimension, or None for a book without variants."""
    if not project.variants:
        return None
    from ..variants import select_variants
    return select_variants(project.variants,
                           [f"{n}={o}" for n, o in (variants or {}).items()])


def variant_suffix(project, variants=None):
    """".<dim>-<option>" for each non-default choice ("" for the defaults)."""
    from ..variants import select_variants
    chosen = select_variants(project.variants,
                             [f"{n}={o}" for n, o in (variants or {}).items()])
    return "".join(f".{n}-{o}" for n, o in chosen.items()
                   if o != project.variants[n].default)


def build_pdf(project_dir, output_pdf=None, solutions=False, section=None,
              profile_dir=None, keep_build=False, build_dir=None,
              cloze_mode=None, pagemap=True, edition=None,
              section_hook=None, extra_support=(), extra_flags=(), section_prefix=None,
              variants=None):
    """Build the print PDF. Returns the path to the produced PDF.

    ``section_hook``, ``extra_support`` (files copied into the build dir),
    ``extra_flags`` (preamble lines) and ``section_prefix`` (``f(md_path)`` ->
    TeX set just before the section's ``\\input``) exist for the twin build's
    marked English pass; with none of them the build is exactly the ordinary one.

    section: "chapter-slug/section-slug" builds just that section
    (meta-book's `make section h=...` equivalent).

    variants: {dimension: option} the print keeps; None means each default.
    """
    # Resolve before anything derives paths: section_to_latex runs pandoc
    # with cwd at the section dir, where relative paths no longer resolve.
    project_dir = Path(project_dir).resolve()
    project = load_project(project_dir)

    # Editions: reuse build_project's overlay helpers rather than restating the
    # rules, so print and web can never disagree about what an edition contains.
    from ..build import _meta_for_edition, _resolve_section_file
    active_meta = _meta_for_edition(project.meta, edition) if edition \
        else project.meta

    def _section_src_name(chapter, slug, edition):
        """The section's source filename: an edition's overlay when it has forked
        one (<slug>.<edition>.md), else the shared <slug>.md."""
        if edition:
            return _resolve_section_file(chapter.directory, slug, edition["id"])
        return f"{slug}.md"

    from ..config import resolve_cloze_mode
    cloze_mode = resolve_cloze_mode(active_meta, cloze_mode)

    from ..plugins import apply_transforms, content_transforms
    transforms = content_transforms(active_meta, project.directory, target="print")
    transform = (lambda text: apply_transforms(text, transforms)) \
        if transforms else None

    profile_dir = resolve_profile(profile_dir)

    if build_dir is None:
        build_dir = project_dir / "build" / ("solutions" if solutions else "print")
    build_dir = Path(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)

    # Profile files into the build dir
    for f in profile_dir.iterdir():
        if f.name != "main.tex.template":
            shutil.copy2(f, build_dir / f.name)

    # Page-map support package, copied in beside the profile's own files. A
    # single-section build has no book to index into, so it never gets one.
    template_text = (profile_dir / "main.tex.template").read_text(encoding="utf-8")
    if pagemap and section:
        pagemap = False
    if pagemap and "$flags" not in template_text:
        print(f"⚠️  profile {profile_dir.name} has no $flags slot — "
              "per-section page map disabled for this build")
        pagemap = False
    if pagemap:
        shutil.copy2(SHARED_PROFILE_DIR / "parody-pagemap.sty",
                     build_dir / "parody-pagemap.sty")
    for support in extra_support:
        shutil.copy2(support, build_dir / Path(support).name)

    # Convert sections. The filter resolves notebook includes and figure
    # paths against the SOURCE tree (pandoc itself runs in the build dir),
    # so hand it the project/chapter context (print_env, restored after).
    # Entered by hand and left in the finally below, to keep the long loop
    # at its indentation.
    _env = print_env(project, project_dir, build_dir, cloze_mode, active_meta,
                     variants=variants)
    _online = _env.__enter__()
    chapters_tex = []
    pagemap_order = []  # section keys in book order, for build_ranges
    # chapter_start: the number of the first (non-appendix) chapter (default 1).
    # \chapter increments the counter before printing, so seed it one below the
    # wanted start. \appendix later resets to letter numbering, so this only
    # shifts the main-matter arabic chapters. Skipped for single-section builds
    # (section=...), which emit no \chapter at all.
    chapter_start = int(active_meta.get("chapter_start", 1))
    if chapter_start != 1 and not section:
        chapters_tex.append(f"\\setcounter{{chapter}}{{{chapter_start - 1}}}")
    appendix_started = False
    try:
        emitted_tex, chapter_labels = [], []
        for chapter in project.chapters:
            sections = chapter.section_slugs
            if section:
                want_ch, _, want_sec = section.partition("/")
                if chapter.slug != want_ch:
                    continue
                sections = [s for s in sections if s == want_sec]
            if edition:
                # Drop sections this edition does not carry, BEFORE the chapter
                # heading is emitted — a chapter left empty must emit no
                # \chapter at all (build_project drops it the same way).
                sections = [
                    s for s in sections
                    if _resolve_section_file(chapter.directory, s,
                                             edition["id"]) is not None]
            # Resolve each section's draft status against its chapter's. A draft
            # section does not print — and a chapter whose sections are ALL
            # drafts (which is every section of a draft chapter that says
            # nothing) prints nothing at all, which is the whole-chapter skip
            # this used to spell out against chapter.draft.
            #
            # An explicit `--section ch/sec` overrides: an author asking for one
            # section by name gets it, draft or not.
            drafts = {}
            if not section:
                for s in sections:
                    drafts[s] = resolve_section_draft(
                        section_frontmatter(
                            chapter.directory / _section_src_name(
                                chapter, s, edition)).get("draft"),
                        chapter.draft)
            live = [s for s in sections if not drafts.get(s)]
            if not live and not section:
                # Nothing to print. Consume the chapter number, so a chapter
                # released later keeps the number the web already shows it
                # under. The \appendix switch still has to happen first: it
                # resets the counter to letter numbering, so stepping before it
                # would advance the arabic counter instead.
                #
                # `chapter.draft or sections`: a chapter left empty by an
                # EDITION is absent from that edition entirely and consumes no
                # number, which is the behaviour of the branch just above.
                if chapter.draft or sections:
                    if chapter.appendix and not appendix_started:
                        chapters_tex.append("\\appendix")
                        appendix_started = True
                    # \stepcounter, not \refstepcounter: nothing labels a draft
                    # chapter, and refstep would leave \ref pointing at it.
                    chapters_tex.append("\\stepcounter{chapter}")
                continue
            if live and not section:
                if chapter.appendix and not appendix_started:
                    # switch to A.1/B.1 numbering for the appendix chapters
                    chapters_tex.append("\\appendix")
                    appendix_started = True
                chapter_tex = f"\\chapter{{{chapter.title or chapter.slug}}}"
                chapter_tex += f"\\label{{{chapter.slug}}}"
                chapter_labels.append(chapter.slug)
                if chapter.hash and chapter.hash != chapter.slug:
                    # chapter-level hashref target
                    chapter_tex += f"\\label{{{chapter.hash}}}"
                    chapter_labels.append(chapter.hash)
                if chapter.hash:
                    # companion QR at the chapter opening (profile renders it;
                    # \parodyqrch aligns to the tall chapter title, vs sections)
                    chapter_tex += ("\\ifcsname parodyqrch\\endcsname"
                                    f"\\parodyqrch{{{chapter.hash}}}\\fi")
                chapters_tex.append(chapter_tex)
            os.environ["PARODY_CHAPTER_DIR"] = str(Path(chapter.directory).resolve())
            first_in_chapter = bool(live) and not section
            for sec_slug in sections:
                if drafts.get(sec_slug):
                    # Skipped, but it keeps its number — only if it would have
                    # had one. Emitted in position, so every section after it
                    # numbers exactly as it does on the web.
                    draft_src = chapter.directory / _section_src_name(
                        chapter, sec_slug, edition)
                    if section_prints_a_heading(
                            sec_slug, section_frontmatter(draft_src),
                            draft_src.read_text(encoding="utf-8")):
                        chapters_tex.append("\\stepcounter{section}")
                    continue
                key = f"{chapter.slug}/{sec_slug}"
                pagemap_order.append(key)
                if edition:
                    # The single-source-until-fork overlay: a per-edition
                    # <slug>.<edition>.md shadows the shared <slug>.md.
                    src = chapter.directory / _resolve_section_file(
                        chapter.directory, sec_slug, edition["id"])
                else:
                    src = chapter.directory / f"{sec_slug}.md"
                stripped = build_dir / "sections" / chapter.slug / f"{sec_slug}.md"
                stripped.parent.mkdir(parents=True, exist_ok=True)
                strip_frontmatter(src, stripped, transform=transform, hook=section_hook)
                tex_path = build_dir / "sections" / chapter.slug / f"{sec_slug}.tex"
                print(f"  pandoc: {chapter.slug}/{sec_slug}.md → .tex")
                if _online:
                    os.environ["PARODY_SECTION_URL"] = (
                        f"{_online}/{chapter.slug}/{sec_slug}/"
                        + (f"?ed={edition['id']}" if edition else ""))
                section_to_latex(stripped, tex_path, resource_dir=chapter.directory)
                # The title lives in front matter for books that keep their
                # sections heading-free; print has to render it, or the section
                # arrives with no title, no TOC entry and no cross-ref target.
                tex_path.write_text(
                    synthesize_section_heading(
                        tex_path.read_text(encoding="utf-8"),
                        section_frontmatter(src), sec_slug),
                    encoding="utf-8")
                if pagemap:
                    if first_in_chapter:
                        # Marked at the chapter opening instead, so the range
                        # covers the chapter title page + lead-in prose.
                        chapters_tex.append(f"\\parodypagemark{{{key}}}")
                    else:
                        tex_path.write_text(
                            insert_section_mark(
                                tex_path.read_text(encoding="utf-8"), key),
                            encoding="utf-8")
                first_in_chapter = False
                emitted_tex.append(tex_path)
                if section_prefix is not None:
                    chapters_tex.append(section_prefix(src))
                chapters_tex.append(f"\\input{{sections/{chapter.slug}/{sec_slug}.tex}}")
                if pagemap:
                    # End mark, so a section that does NOT share its last sheet
                    # with the next one (a chapter break forces a new page)
                    # does not swallow the next chapter's opening page.
                    chapters_tex.append(f"\\parodypagemark{{{key}@end}}")

        # One flat LaTeX label namespace for the whole book: drop the names more
        # than one heading claims (see drop_duplicate_labels).
        dropped = drop_duplicate_labels(emitted_tex, reserved=chapter_labels)
        if dropped:
            print(f"⚠️  {len(dropped)} label(s) are claimed by more than one "
                  "heading and are left unlabelled (each heading's short hash "
                  "still is): " + ", ".join(sorted(dropped)))
    finally:
        _env.__exit__(None, None, None)

    if pagemap and chapters_tex:
        # Closes the last section's range at the end of the body, so it stops
        # at the bibliography rather than running through the back matter.
        chapters_tex.append("\\parodypagemark{@end}")

    if not chapters_tex:
        raise SystemExit(f"no sections matched (section={section!r})")

    # Bibliography
    bibresource = ""
    bibliography = ""
    if project.bibliography:
        shutil.copy2(project.bibliography, build_dir / project.bibliography.name)
        bibresource = f"\\addbibresource{{{project.bibliography.name}}}"
        bibliography = "\\printbibliography"

    flags = []
    if pagemap:
        flags.append("\\usepackage{parody-pagemap}")
    if solutions:
        flags.append("\\def\\issolution{1}")
    # Cloze mode is a separate axis from --solutions: a published student book
    # wants clozes filled and exercise solutions hidden.
    flags.append("\\def\\clozemode{%s}" % cloze_mode)
    flags.extend(extra_flags)

    # The book's own preamble — its MATH vocabulary, in practice. parody owns
    # the house style, but \diff, \abs and \Transpose belong to the book, and
    # until this seam existed print had nowhere to put them: every one reached
    # lualatex undefined, printing its argument with the operator dropped,
    # while latexmk's nonstopmode carried on and logged nothing a build gate
    # matching "LaTeX Error" would catch. The web half of the same vocabulary
    # has always been there (parody-web's MathJax macros).
    #
    # A .sty is a package (\makeatletter is implicit inside one, which these
    # macro files rely on); anything else is \input verbatim.
    rel = ((active_meta.get("print") or {}).get("preamble") or "").strip()
    if rel:
        src = project_dir / rel
        if src.is_file():
            shutil.copy2(src, build_dir / src.name)
            flags.append("\\usepackage{%s}" % src.stem if src.suffix == ".sty"
                         else "\\input{%s}" % src.name)
        else:
            print(f"⚠️  print.preamble not found: {rel}")

    # Companion-site base URL (book.companion_url in parody.yaml). A profile
    # can use it to build printed QR codes / short links (\companionurl/<hash>).
    book = active_meta.get("book") or {}
    companion_url = book.get("companion_url")
    if companion_url:
        flags.append("\\def\\companionurl{%s}" % companion_url)

    # Front matter (title/copyright/dedication pages): on by default when the
    # profile ships a front-matter.tex; opt out with `front_matter: false` in
    # parody.yaml. It ends with \tableofcontents; without it we still emit the
    # TOC so the document is never left without one.
    frontmatter = "\\tableofcontents"
    if active_meta.get("front_matter") is not False:
        fm_src = profile_dir / "front-matter.tex"
        if fm_src.exists():
            shutil.copy2(fm_src, build_dir / fm_src.name)
            frontmatter = "\\input{front-matter}"

    template = Template((profile_dir / "main.tex.template").read_text(encoding="utf-8"))
    main_tex = template.safe_substitute(
        flags="\n".join(flags),
        title=active_meta.get("title", project.slug),
        author=" \\and ".join(active_meta.get("author", [])),
        frontmatter=frontmatter,
        chapters="\n".join(chapters_tex),
        bibresource=bibresource,
        bibliography=bibliography,
    )
    (build_dir / "main.tex").write_text(main_tex, encoding="utf-8")

    # Pre-render companion QR images now that every .tex (sections + main.tex
    # chapter openings) exists to scan for \myurl / \parodyqr hashes.
    if companion_url:
        _render_qr_codes(build_dir, companion_url)

    produced = run_latexmk(project, project_dir, build_dir)
    if produced is None:
        return None
    if output_pdf is None:
        suffix = "-solutions" if solutions else ""
        suffix += variant_suffix(project, variants)
        output_pdf = project_dir / f"{project.slug}{suffix}.pdf"
    output_pdf = Path(output_pdf)
    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(produced, output_pdf)
    _report_log_problems(build_dir / "main.log")

    if pagemap:
        starts = read_pagemap(build_dir / "main.aux")
        end_page = starts.get("@end")
        if end_page is None:
            print("⚠️  no page marks in main.aux — per-section page map "
                  "omitted (rerun the build if this persists)")
        else:
            ranges = build_ranges(pagemap_order, starts, end_page)
            missing = [k for k in pagemap_order if k not in ranges]
            if missing:
                print(f"⚠️  page map: no mark for {len(missing)} section(s): "
                      f"{', '.join(missing[:5])}"
                      f"{'…' if len(missing) > 5 else ''}")
            side = write_sidecar(output_pdf, ranges, cloze_mode=cloze_mode,
                                 solutions=solutions,
                                 variants=_chosen_variants(project, variants))
            print(f"  pagemap: {len(ranges)} section ranges → {side.name}")
    if not keep_build:
        pass  # build dir kept for incremental latexmk runs; it is gitignored
    print(f"PDF written to {output_pdf}")
    return output_pdf

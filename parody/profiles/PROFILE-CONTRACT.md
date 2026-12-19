# Parody print profile contract

`parody/filters/print.lua` converts each section's Markdown to LaTeX that calls a
fixed set of environments and commands. A **print profile** is a directory of
LaTeX support files (class, style, fonts, `latexmkrc`, `main.tex.template`) that
defines those names. As long as a profile implements this contract, the same
filter output compiles against it — that is what lets one book use the bundled
`memoir` profile and another use a book-private `mitpress` profile.

The build writer (`parody/writers/latex.py`) copies every file in the profile
directory (except `main.tex.template`) flat into the build dir, then fills the
template. Profiles are selected with `parody pdf --profile <name-or-dir>`; a bare
name resolves to a bundled profile under `parody/profiles/<name>/`.

## Required `main.tex.template` substitutions

`$flags $title $author $chapters $bibresource $bibliography` — see
`latex.py:build_pdf`. The writer emits standard `\chapter{Title}\label{...}`,
`\appendix`, and `\setcounter{chapter}{n}`, so the class must use a stock
`\chapter` (single title argument), `\frontmatter`/`\mainmatter`/`\backmatter`,
and `\printindex`.

## Environments (with argument signatures)

- `definition{title}{label}`, `theorem`, `lemma`, `corollary`, `proposition`
  — `{title}{label}`; counter `thmctr`, parenthesized-free `\crefname`.
- `infobox[opts]{title}` — counter `infoboxctr`, `\crefname` "box/boxes".
- `myexample[version]{id}{hash}` — counter `examplectr`, `\crefname`
  "example/examples".
- `listingsbox{style}{caption}{id}` and
  `listingsboxfloat{style}{caption}{id}{pos}` — minted-backed; `style` encodes
  the language (`clisting*`, `pythonlisting`, `armlisting`, `textlisting`);
  counter `listingctr`.
- `mintedwrapper`, `algorithmcenter`, `algorithm[H]`, `formattedoutput`.
- xsim: `exercise`/`solution` and `labexercise`/`labsolution`, with
  `\DeclareExerciseProperty{hash}` and `solution/print` gated on `\issolution`.
- `clozeblock` — fill-in-the-blank passage; in `blank` mode ONE framed box the height of what it hides (not ruled lines), with a floor so there is always room to write
  in `blank` mode, prints its content in `full`.

## Packages the filter's output needs

`booktabs` (`\toprule`/`\midrule`/`\bottomrule`) and `array` — a table wide
enough for pandoc to measure is emitted with
`>{\raggedright\arraybackslash}p{…}` columns so it wraps instead of running
off the page.

## Commands

- `\figcaption[short][float|nofloat]{id}{caption}`,
  `\tabcaption[short][float|nofloat]{id}{caption}`, `\algcaption{label}{caption}`.
- `\inputpgf{path}`, `\includestandalone`, `\maxwidth`, `\pandocbounded`,
  `\mathdefault`, `\tightlist`, `\ul`.
- `\keyword`, `\mykeys`, `\unicoder`, `\lref`, `\myindex`, `\indexc`,
  `\myurl`/`\myurlbottom`/`\myurlinline`, `\numberthis`.
- `\cloze{content}` (text- and math-mode), `\clozeblank{length}`,
  `\clozelines{n}` — fill-in-the-blank rendering; all three branch on
  `\clozemode`. Not `\blank`: memoir already defines it, and `\newcommand`
  over an existing macro errors and leaves the other definition in force.
- `\parodystarmark` — the mark on a starred problem
  (`::: {.exercise .starred}`). print.lua emits it as the first token of the
  exercise BODY, not through an xsim property, because the profiles disagree
  about who owns the exercise heading: memoir defines its own run-in template
  and the MIT print class supplies one. A body token is correct under either.
  Starring changes the mark and nothing else — same environment, same counter,
  same number as an unstarred neighbour.
- `\parodybadge{text}` — the label of a problem with a `badge="…"` attribute
  (`::: {.exercise badge="Hardware required"}`), also the first thing in the
  body. Optional: print.lua emits a `\providecommand` for it before the
  problem, so a profile defines it only to change how it looks.

## Build flags (set via `\def` before the class options take effect)

`\issolution` (solutions manual), `\ispartial` (sample build), `\nocropmarks`,
`\clozemode` (`blank` | `key` | `full`, default `blank`) — orthogonal to
`\issolution`: a published student book wants clozes filled and exercise
solutions hidden. `key` must take exactly the room `blank` does — the answer
on the blank's rule, a passage inside the blank's frame — so a key page breaks
every line and page where the student's does (tests/test_cloze.py checks it).

## Theme layer (recommended, not required by the filter)

Profiles that want swappable colors/fonts should put a named palette and the
font setup in a separate `parody-theme-*.sty` and reference only the named
colors from the environments. The bundled `memoir` profile defines:
`parodyaccent`, `parodyaccent2`, and `parody{thm,info,ex,out}{back,frame}`.

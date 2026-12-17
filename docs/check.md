# The check against the PDF, and how its thresholds were chosen

An import checks the title and the authors' surnames it was given, or that
CrossRef gave for a DOI, against the PDF's first pages with text.  This
stops a PDF being filed under a DOI it only cites.  Each is scored from 0
to 1; the check passes when the scores reach the thresholds.  The code is
`src/xlibris/check.py`.

## The pages read

The title is looked for on the first two pages with text and the authors
on the first three, past blank pages and notices such as a microfilm
publisher's.  `--check-pages N` reads N pages for both.

## Titles

Before scoring, case, spacing, punctuation, hyphens, line breaks,
ligatures, accents and CrossRef's markup are left out.  An `=` between
letters, with two or more before it, is read as `ti`: PowerPoint's and
Keynote's PDFs lose the `ti` ligature of fonts such as Calibri, and
pdftotext gives "Convec=on".  An equation's `a=b` is left alone.  A title scores 1
when its letters are printed in order.  Otherwise it takes the best of:

- **Ordered:** difflib's ratio between the title's letters and the letters
  of a stretch of the page a few words shorter or longer than the title.
  This absorbs OCR errors ("Judgrnent", "lntrusion"), lost hyphens
  ("YinYang") and spacing ("convection : influence").
- **Scattered:** 1 when every word of a title of 10 words or more is found
  within a stretch 1.5 times as long, in any order, each word alike at
  0.8 or better.  Old two-column title blocks come out of pdftotext with
  their lines shuffled (Tackley 1993, Tao & O'Connell 1992).  Most of the
  words isn't enough: an abstract on the same subject has most of them.
- **Parts:** a title of parts joined by ": " or " - " may score by a part
  of 10 words or more, as some records add a running head ("…: CURVATURE
  OF SUBDUCTED LITHOSPHERE") or a series name ("A Discussion on …").  A
  part of 9 words, "On the likelihood of plate tectonics on super-Earths",
  was found in the prose of another paper, hence 10.

A title passes at 0.85 (`--title-match`).  A title of 6 words or fewer
must score 1, and the threshold eases to 0.85 at 10 words.  Short titles
need this because their words turn up by chance: "Mantle convection: A
review" scores 0.90 on pages that only discuss mantle convection.

## Surnames

A surname is compared with whole words of the pages: runs of letters, so
digits and marks printed against a name split off (`Furuichi1*` is
`furuichi`), and a name is never found inside a longer word (`Lu` in
`Lubrication`).  The score is 1 less the edit distance over the longer
length.  A surname of several words (`Rees Jones`, `van Heck`,
`Regenauer-Lieb`) is compared with as many consecutive words or fewer,
joined, so that a lost space or hyphen doesn't matter.  Its words found
apart from one another ("D. Jones and P. Rees") don't count.  A German
umlaut also matches the letters spelt out (`Gassmöller`, `Gassmoeller`).

A surname passes at 0.85 (`--author-match`).  The measure itself makes
short names stricter, so there is no separate rule for them.  At 0.85,
one wrong letter costs a name of 6 letters 0.17, so a name of 6 letters or
fewer must be exact.  One wrong letter is allowed in a name of 7 letters
or more: `Guzowsti` for Guzowski scores 0.88.

A letter printed as an affiliation mark (`Kayb`) isn't stripped.
Stripping it would let `Li` match `lid`.  A long name absorbs the letter
as one wrong letter (`Furuichia` scores 0.89), but a short one doesn't:
in the library, Kay, Elman and Meyer are missed in three papers this way.
The other authors of those papers are found.

## How the defaults were chosen

Two sets were scored:

- **Test set:** the 19 test PDFs against the 24 captured CrossRef records.
  Every PDF passes for its own record.  The highest score of another
  record's title is 0.75, against the 0.93 it would need: a margin of
  0.18.
- **Library:** 325 entries of a real library, each scored against its own
  title and its own authors, and against the 5 titles of other entries
  that share most words with its first pages and 15 surnames of other
  entries chosen at random.

### Titles in the library

At the defaults, 7 of 325 PDFs fail their own title:

| Entry | Score | Needs | Why |
|---|---|---|---|
| Cloetingh 1982 | 0.17 | 0.85 | a scan with almost no text |
| Wesseling 2009 | 0.48 | 1.00 | a scan with little text |
| Becker 2001 | 0.60 | 0.96 | the same file is stored as the Tackley 2000 manuscript: one of the two is misfiled |
| van Heck 2008 | 0.56 | 0.85 | a two-column layout |
| Cerpa 2022 | 0.56 | 0.85 | a retitled preprint: `--pdf-title` is for this |
| Schellart 2004 | 0.58 | 0.85 | the file is another paper's |
| Tao & O'Connell 1992 | 0.68 | 0.89 | a scrambled title block with an OCR error in it |

Two of these are files that belong to another entry, which the check
rightly refuses.

Of 1,625 pairs of a PDF and another entry's title, 12 pass.  Nine score
1, because the other title is really printed on the first pages.  A short
title is cited, such as "Thermal diffusivity of olivine" or "GEOLOGY: Is",
or the file holds both papers.  No measure can refuse these; the old exact
check accepted them too.  The other three pass by small margins: two are
Schellart 2004 against Schellart 2011 (0.854 against 0.85), and the file
is in fact the 2011 manuscript.

So in the library the two groups don't separate cleanly.  Among titles
that aren't printed on the pages, the closest wrong score that is refused
is 0.906 against a needed 0.925 ("The role of water in Earth's mantle", a
short title).  The lowest score of a correct PDF with ordinary text is
0.68.

### Surnames in the library

Of 1,035 surnames on their own papers, 941 pass.  Most of the rest are
not printed on the first three pages (scans, or long author lists that
continue later).  Of 4,875 surnames of other entries, 91 pass.  84 of them
are printed exactly, because the paper cites them.  7 pass as near-misses,
such as Johnsen for Johnson and Faccenda in a paper that cites Faccenda.

A citation passes any surname check, so a surname is weak evidence that
a PDF is the paper.  A DOI import relies on the title.  An import without
a DOI needs the title and one author.

At a surname threshold of 0.80, 57 unrelated surnames pass as
near-misses, against 7 at 0.85, and only 5 more of the papers' own are
found.  Every 5-letter name one letter off scores exactly 0.80 (Zhang and
Zhong, White and Wilde).  That is why the default is
0.85, not 0.8.

## Lowering a threshold

`--title-match`, `--author-match` and `--check-pages` apply to one import.
A title threshold given holds for a title of any length: the exact match
for short titles is the default's, and the operator who has looked at the
file decides.  A threshold of 0 accepts anything, so these are the
operator's override for a file they have looked at.  An entry imported
with a threshold looser than the default for its title (any title
threshold below 1), or with `--check-pages`, records the scores and the
settings used, and `xlibris overrides` lists them.

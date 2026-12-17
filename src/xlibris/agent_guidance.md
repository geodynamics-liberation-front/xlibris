# Using xlibris as an agent

xlibris is the operator's library of papers: each PDF is filed under its
DOI with details from CrossRef, DataCite or doi.org, and papers are
grouped by tags.  Follow these instructions when adding papers to it or
finding papers in it.

## Rules

- Use only the `xlibris` command.  Never read or change its database, and
  never add, rename or delete files in its library folder.
- Never guess a DOI.  A paper you cannot identify with confidence is
  reported to the operator, not imported.
- Run one `xlibris import` at a time, never several in parallel.  Each
  import asks a few services for records, and xlibris spaces its requests.
- Leave the original PDFs where they are: xlibris copies them.

## 1. Propose the tags and wait for approval

Before importing anything, tell the operator which tags you intend to use
and wait for their approval:

- **A project tag**, named after the project you are working in or its
  folder, such as `imp`.
- **Subject tags**, one or more for each paper, such as `cold-nose` or
  `damage`.  Folders the papers are already sorted into are a good guide.
- Reuse the existing tags listed at the end of this guidance wherever
  they fit, and say which of your tags already exist and which are new.
- Write new tags in lowercase, with hyphens between words.
- Say which files or folders get which tags.

Import nothing until the operator approves.  Follow any changes they make
to the tags.  Propose new tags the same way whenever later papers need
them.

## 2. Identify each paper

For each PDF, read its first page, for example with

    pdftotext -l 1 FILE -

and find the paper's own DOI: the one printed with its title, in its
header or footer, or on a publisher's cover page.  A PDF's text also holds
the DOIs of papers it cites, usually in its reference list; never use
those.  If the first page shows no DOI, you may find it from the title and
authors, but only when you are sure it is the same paper.

Then decide which version of the paper the PDF is:

- **The published paper**, with the journal's layout: use its DOI.
- **A preprint** on a server such as arXiv, EGUsphere or ESS Open
  Archive: use the preprint's own DOI, not the journal's, even when the
  PDF also prints the journal's.  An arXiv preprint shows an identifier
  such as `arXiv:2001.03852v2` in its margin; its DOI is
  `10.48550/arXiv.2001.03852`, without the `v2`.
- **An author's manuscript**: the accepted or submitted text without the
  journal's layout, often marked "accepted manuscript", "author
  manuscript" or "postprint", with no DOI of its own.  Use the DOI of the
  published paper it became, with `--manuscript-of` below.

## 3. Import it

    xlibris import --doi DOI --tag PROJECT --tag SUBJECT FILE

Give `--tag` once for each tag.  xlibris looks the DOI up and checks that
its title appears on the PDF's first pages.  A preprint is imported the
same way, with its own DOI.  An author's manuscript is imported with the
published paper's DOI:

    xlibris import --manuscript-of DOI --tag PROJECT --tag SUBJECT FILE

A preprint or manuscript is kept as its own entry, linked to the published
paper.  xlibris also imports the published paper, with the same tags, or
says that it couldn't find it; when no PDF of the paper can be
downloaded, a placeholder stands in.  Never import the published paper's
DOI with a preprint's or manuscript's PDF.

- Exit status 0: the paper is in the library.  Its stored name is printed
  after "Stored as".
- Exit status 1: it was not imported, and the message says why.  If the
  title did not match, check the DOI again; never work around the check.
  If it still does not match, report the file to the operator.  There are
  two exceptions, below, each only when xlibris's message suggests it: a
  retitled preprint, and a PDF that prints its own DOI.
- Importing a paper that is already in the library only adds the tags, so
  it is safe to run again.

### A retitled preprint

A preprint server keeps one DOI for every version of a preprint, and when
the authors retitle it the DOI's record takes the new title, while the PDF
you have still prints the old one.  xlibris then refuses the import, and
when the DOI is a preprint's and all its authors are on the PDF's first
pages, its message ends by saying the preprint may have been retitled and
to give the title with `--pdf-title`.  Only then, and only if the PDF is
that same preprint (the same authors, on the same server, about the same
work), import it again with the title exactly as the PDF prints it:

    xlibris import --doi DOI --pdf-title "TITLE AS PRINTED" --tag PROJECT --tag SUBJECT FILE

Copy the title from the PDF's text; never take it from the record or
shorten it.  xlibris checks that it is on the PDF's first pages and keeps
it with the entry, and prints both titles.  Never use `--pdf-title` for
any other refusal: for a published paper, or a PDF whose authors differ,
report the file to the operator.  Name every file you imported this way
in your final report, with both titles.

### A PDF that prints its own DOI

Some PDFs have no title in their text: a scan, or a chapter whose title is
an image.  When such a PDF's first page prints the DOI you gave, xlibris's
refusal says so and to import it again with --doi-printed.  Look at where
the DOI is printed.  Only if it is the PDF's own, printed with the journal
or book in a header, a footer or on a cover page, import it again:

    xlibris import --doi DOI --doi-printed --tag PROJECT --tag SUBJECT FILE

Never use it for a DOI in the text or in a list of references, which
belongs to a work the PDF cites.  If you are unsure, report the file to
the operator.  Name every file you imported this way in your final report.

When you have finished, tell the operator how many papers you imported
with each tag, which were preprints or manuscripts, and list every file
you did not import with the reason.

## Searching the papers' text

    xlibris search --json --tag PROJECT 'WORDS "A PHRASE"'

finds passages in the library's papers.  Every word must be in a passage,
and words in double quotes match as a phrase; case, word endings, ligatures
and words hyphenated across lines do not matter.  `--tag` (more than once
for papers with all the tags), `--author SURNAME`, `--journal NAME` and
`--year 2005-2011` narrow the search; `-n` and `--per-paper` limit the
results.  Exit status 1 means nothing was found.  Each JSON result gives
the paper's `filename`, `doi`, `title`, `authors`, `year` and `type`
(a preprint or manuscript is its own entry), the `page`, the passage's
`text`, and `marks`, the [start, end) of each matched stretch in it.
`unsearched_papers` counts papers in the search with no stored text,
such as scans; `xlibris scans` lists them.

`xlibris page FILE PAGE` prints the stored text of a page, to read a
passage in its place.

- Cite every passage you use by its DOI and page number, such as
  doi:10.1038/nature09828, p. 2.  For a manuscript, which has no DOI,
  give its stored name.
- The text is extracted from the PDFs, and extraction garbles equations,
  tables and two-column layouts; a scan's text, if it has any, has OCR
  errors.  A passage is a pointer to a page, not a substitute for reading
  it: quote it as found, and never claim to have read a paper, or to know
  what it concludes, on the strength of search results.  Say when what
  you report comes only from search results.
- Search finds words, not ideas: a paper may discuss the subject in other
  words.  When it matters that nothing was found, try other words before
  saying so, and say what you searched for.

## Finding papers in the library

- `xlibris bibtex FILE` prints a BibTeX entry for a stored paper; FILE is
  its stored name.
- When the library is mounted, its folder has `tag/TAG/`, `author/`,
  `journal/` and `publication_year/` views of the papers, read only.
  Importing doesn't need the mount; only finding papers this way does.
  The end of this guidance says whether it is mounted.

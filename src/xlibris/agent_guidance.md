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
downloaded, or the one found is the preprint or manuscript again, a
placeholder stands in.  Never import the published paper's DOI with a
preprint's or manuscript's PDF.

- Exit status 0: the paper is in the library.  Its stored name is printed
  after "Stored as".
- Exit status 1: it was not imported, and the message says why.  If the
  title did not match, check the DOI again; never work around the check.
  If it still does not match, report the file to the operator.  There are
  two exceptions, below, each only when xlibris's message suggests it: a
  retitled preprint, and a PDF that prints its own DOI.
- Every import prints the scores, from 0 to 1, of the title and of each
  author's surname against the PDF, and the page each was found on.  On a
  refusal, report the scores and the thresholds they missed to the
  operator.
- Use the default thresholds.  `--title-match`, `--author-match` and
  `--check-pages` change them for one file, and are the operator's: give
  them only for a file the operator has named, with the values the
  operator gave.  A threshold of 0 accepts anything.  Never lower one to
  get past a refusal on your own.  An entry imported with other settings
  records them, and `xlibris overrides` lists them.
- Importing a paper that is already in the library only adds the tags, so
  it is safe to run again.
- A file whose bytes are already in the library under another entry is
  not imported, and nothing is tagged: the message names that entry
  (exit status 1).  Report both to the operator; don't try another DOI to
  get it in.  `xlibris duplicates` lists what the library holds twice;
  repairing it is the operator's decision.
- `xlibris lint` lists extra copies of files the library holds, other
  versions of an entry's PDF, PDFs in the library's folder that aren't
  imported, and entries whose file is missing.  Report what it finds;
  `xlibris lint --fix` deletes the copies, so it is the operator's.
  It also lists people who may be one person, and papers placed with one
  of several people of a name by a guess: report those too.  Never run
  `xlibris alias`, `different` or `assign`: who is who is the operator's
  decision; so is `xlibris rename`.  `xlibris authors NAME` shows what the library knows of a
  person, and `xlibris orcid --backfill` and `xlibris orcid --check` make
  hundreds of requests, so run them only when the operator asks.
- A placeholder stands in for a paper whose PDF the library doesn't
  have.  When the library holds its preprint or manuscript, the
  placeholder's later pages are that version, not the published paper:
  say so when you quote from one.  `xlibris wanted` lists the papers held
  only as a placeholder; `--open-access` makes a request a paper, so run
  it only when the operator asks.
- A paper you need but cannot download, because it is paywalled or the
  site refuses you, goes on the operator's list of papers to download,
  not in a file of your own:

      xlibris want DOI --url FREE_COPY_URL --note "WHY IT IS WANTED" --tag PROJECT --tag SUBJECT

  Give each link you found to a copy, such as a repository's or an
  author's, with `--url`, best first; its doi.org link is added last.
  Check the DOI's title first, as for an import, and use approved tags.
  The operator downloads them with `xlibris fetch`; never run `fetch`,
  `watch`, `unwant`, or `import --move`.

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

### A document without a DOI

Theses, meeting abstracts and posters, slides, reports, lecture notes,
manuals, some chapters and articles, unpublished manuscripts and
supplements may have no DOI.  This
route is a last resort.  First look for a DOI; you have looked when you
have done all of these:

1. Read the first pages and any cover page for a DOI, and note any other
   identifier: a handle (`hdl:`), a URN (`urn:nbn:...`), an ISBN, a
   report number, or a meeting's abstract number.
2. Run `xlibris find-doi "TITLE AS PRINTED"`, which asks CrossRef,
   OpenAlex and DataCite; many theses and reports have a DataCite DOI.
   Compare each work it lists, its authors, year and kind, with the PDF.
   A work that matches is imported with its DOI as above, not this way.
3. If the PDF names a repository, such as a university library, OSTI or
   an institutional archive, and you can reach it, look there for its DOI
   or handle.

When none of these finds a DOI, propose the entry to the operator and
wait for their approval, as for tags: the file, its kind, title, authors,
year, where it was published or held, and any identifiers.  These details
are typed, not fetched, so check each against the PDF, and leave out
what the PDF does not say rather than guess it.  Then:

    xlibris import --no-doi KIND --title "TITLE AS PRINTED" --author "SURNAME, GIVEN" --year YEAR --in "WHERE" --tag PROJECT --tag SUBJECT FILE

- KIND is `thesis` (with `--degree masters` for a master's), `abstract`,
  `poster`, `slides` (of a talk or a lecture), `report`, `chapter`,
  `lecture-notes`, `manual` (of software or an instrument), `article`,
  `manuscript` or `supplement`.  `other` is for what fits none of these;
  say why when you propose it.
- Give `--author` once for each author, in order.  Before proposing the
  entry, run `xlibris authors SURNAME` for each author and type the name
  as the library already has it, if the PDF agrees.  A name that may be
  only one person in the library is joined to them, and the import says
  so: report that line to the operator.
- `--in` is the university for a thesis, the meeting for an abstract or
  poster, the meeting or course for slides, the institution or report
  series for a report, the book for a chapter, the journal for an
  article; for lecture notes the course or collection, for a manual the
  organization or project that publishes it, for a manuscript where it
  was submitted, and for other where it was found, all optional.  `--place`,
  `--date`, `--publisher`, `--volume`, `--issue`, `--pages` and `--url`
  are optional.
- `--id SCHEME:VALUE` keeps an identifier: `handle:`, `urn:`, `isbn:`
  (for a whole book or thesis, not a chapter), `report:` or `abstract:`,
  such as `--id report:SAND92-1382` or
  `--id "abstract:JpGU 2007 I128-P026"`, the meeting and year with the
  number.  No two entries can share one.
- Each abstract of a meeting is its own entry, all with the same `--in`.
  Lecture notes in several files are an entry for each file, with the
  notes' overall title as `--in`.
- A supplement takes its paper's DOI with `--supplement-of DOI`, whether
  or not the paper is in the library; the paper is not imported.

xlibris checks that the title and at least one author's surname are on
the PDF's first pages.  Exit status 1 means it was refused: check the
title as printed and the surnames, and if it is still refused, report the
file to the operator.  Exit status 2 means a detail can't be used; the
message says which.  A file that is already in the library, with a DOI or
without, is never stored twice: it is only tagged, and xlibris names the
entry it matched.

`xlibris nodoi` lists every entry without a DOI.  If a DOI turns up later,
`xlibris set-doi FILE DOI` turns the entry into an ordinary one, keeping
its tags, and is refused if the DOI's record does not match the PDF.

If a document will never have a DOI, such as lecture notes, slides, or
an abstract from a meeting that registers none, say so among the details
you propose; with the operator's approval, `--no-doi-expected` marks it,
and `xlibris nodoi --search` then leaves it out.  Run `xlibris nodoi
--search` only when the operator asks: it sends several requests for
each entry.

Never import the operator's own working files this way: drafts, page
proofs, cover letters, reviews and correspondence about their papers.
List them in your report instead.

When you have finished, tell the operator how many papers you imported
with each tag, which were preprints or manuscripts, which were imported
without a DOI, and list every file you did not import with the reason.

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
such as scans; `xlibris scans` lists them.  `xlibris ocr` gives one a text
layer by replacing its stored PDF, so run it only when the operator asks.

An import refused because the PDF is a scan says so, with the `ocrmypdf`
command that gives it a text layer.  Write its output to a temporary
folder, never beside the original, and import that file.

`xlibris page ID PAGE` prints the stored text of a page, to read a
passage in its place; ID is the paper's DOI, as search gives it, or its
stored name.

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

- `xlibris search` finds papers by what they say: see "Searching the
  papers' text" above.  Cite what you use by DOI and page, and read the
  page before relying on a passage.
- Every command that takes a paper (`show`, `bibtex`, `tag`, `untag`,
  `edit`, `page` and the rest) accepts its DOI (`10.1038/nature09828`,
  `doi:...` or a `https://doi.org/...` link), an arXiv identifier
  (`2001.03852` or `arXiv:2001.03852`), its stored name (with or without
  `.pdf`), or a path to its file in the library's folder or its mount.
  Use the DOI when you have it.  A DOI names the entry whose own DOI it
  is; a preprint, manuscript or supplement filed under it is reached by
  its own DOI or stored name.
- `xlibris show ID...` prints each paper's record: title, authors, year,
  DOI, tags, stored name, the versions filed under it, and whether the
  library holds its PDF or only a placeholder.  Use it to check whether a
  paper is held before importing it, and to find its tags.  Exit status:
  0, every paper is in the library; 1, one is not; 3, an identifier finds
  several entries and none of them owns it (their stored names are listed:
  use the stored name of the one you mean); 4, a DOI's paper is not held,
  but a preprint, manuscript or supplement filed under it is, and its
  record is printed.  Treat 4 as "not held" before importing the paper.
- `xlibris show --json ID...` gives one element for each identifier, in
  the order given, each with `query`, the identifier as given.  A paper
  in the library has its record, with `match`: `own` (the DOI is its
  own), `version` (the DOI's paper is not held; this is a version filed
  under it), `name` or `identifier`; otherwise `error` is `not_found`, or
  `ambiguous` with `candidates` (each with `filename`, `type`, `doi` and
  `held`).
- A command that changes a paper named by its DOI (`tag`, `untag`,
  `edit`, `remove`) changes only the entry that owns the DOI, and names
  the versions filed under it that it left alone.
- `xlibris bibtex ID...` prints BibTeX entries for stored papers.
- When the library is mounted, its folder has `tag/TAG/`, `author/`,
  `journal/` and `publication_year/` views of the papers, read only.
  Importing doesn't need the mount; only finding papers this way does.
  The end of this guidance says whether it is mounted.

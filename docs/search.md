# Full-text search: design notes

`xlibris search` finds passages in the library's papers and says where
they are: paper, DOI and page. It retrieves; it never writes answers from
what it finds. This note describes how the text is kept, how search is
built so that other ranking methods can be added, the JSON format, and the
questions to settle before embedding search is built.

## The text

`pdftotext` (poppler-utils, which xlibris already needs) extracts each
PDF's text once, page by page, when the PDF is imported. `xlibris extract`
does the same for papers imported before, and for any whose PDF has
changed since (each PDF's SHA-256 is kept with its text). It saves each
paper as it is done, so it can be stopped and run again.

The text is kept in its own SQLite file, `text.sql3`, beside the library's
database, not in it:

- `document`: one row per paper: its article id, the PDF's SHA-256, a
  status and its number of pages. The status is `text`, `no-text` (fewer
  than 200 letters in all: a scan without OCR), `placeholder` (xlibris's
  stand-in for a PDF it couldn't get), `failed` (pdftotext could not read
  it) or `missing` (no PDF where the library says).
- `passage`: the text, as passages of about a paragraph (80 to 220 words),
  each with its paper, page and position on the page. A passage's
  identity is (article id, page, position): extracting the same PDF again
  gives the same passages with the same identities.

Before it is kept, text is normalized: ligatures and other compatibility
characters are folded (NFKC), so "ﬂuid" is kept as "fluid", and the "ti"
ligature that PowerPoint's PDFs lose to `=` is put back, so "Convec=on" is
kept as "Convection" (an `=` after two lower-case letters and before
another; `a=b` is left alone). Text kept before this was done is mended
by `xlibris extract --force`. A word broken
by a hyphen at a line end is kept both ways, whole with its hyphen in
`passage.text` ("temperature-dependent", "wag-ging") and without it in
`passage.joined` ("temperaturedependent", "wagging"). pdftotext itself
usually joins such words, so a query word with a hyphen also matches its
parts written as one word.

Keeping text apart from the library's database means that the database
stays small, that a damaged or outdated text file can be deleted and
rebuilt with `xlibris extract` without touching any paper's record, and
that its schema can change on its own. Its own `PRAGMA user_version` says
which schema it is.

The text is kept in step with the library:

- An import extracts and keeps the text of the PDF it stores, replacing
  any kept for the same entry. A failure to extract never fails the
  import; `xlibris extract` tries again.
- `xlibris remove` removes the paper's text.
- `xlibris extract` forgets the text of entries no longer in the library,
  and extracts again any PDF whose SHA-256 has changed.
- Search only returns passages of entries in the library's database, so
  text left behind, by a crash between the two databases' writes, is
  never returned.

## Indexes

An index is built on the passages, and is never where they are kept:

- The keyword index is an FTS5 table, `passage_fts`, with external content
  (`content='passage'`): it holds only the index, not a copy of the text.
  Triggers keep it in step as passages are added and removed. Its
  tokenizer is `porter unicode61 remove_diacritics 2`: case and accents
  don't matter, and words are stemmed (weaken, weakening, weakens).
- `xlibris extract --rebuild-index` drops it and builds it again from the
  passages; opening the text file builds it if it is missing. Neither
  touches the passages.

An embedding index would be another table, or another file, keyed by
passage identity, built from the same passages, with its own way of being
kept in step (see the questions below).

## Ranking methods and combining them

In `search.py`, `METHODS` maps a method's name to a function that takes
the text store, the query and the papers to search, and yields
`fulltext.Result`s, best first. `keyword` is the only one. `--method`
chooses methods; given more than one, their lists are combined by
reciprocal rank fusion (`search.fuse`): a passage's score is the sum over
the methods of 1/(60 + its rank), and a passage found by several methods
appears once, with the marks of all. Filtering by tag, author, journal and
year, the per-paper limit and the overall limit are applied after ranking
or fusion, the same for every method, and the result format does not
change: `method` says which methods found the passage (`keyword`, or
`keyword+embedding`), and `score` is comparable only within one search.

## The JSON format, version 1

`xlibris search --json` prints one object:

```json
{
 "version": 1,
 "query": "\"compaction pressure\"",
 "methods": ["keyword"],
 "unsearched_papers": 2,
 "results": [
  {
   "rank": 1,
   "filename": "Jellinek,Bercovici-Nat-2011-10.1038\\nature09828.pdf",
   "doi": "10.1038/nature09828",
   "type": "journal-article",
   "version_of": null,
   "title": "Seismic tremors and magma wagging during explosive volcanism",
   "authors": ["A. Mark Jellinek", "David Bercovici"],
   "year": 2011,
   "page": 2,
   "passage": {"page": 2, "position": 0},
   "text": "… the compaction pressure of the matrix falls …",
   "marks": [[109, 128]],
   "score": 1.2e-06,
   "method": "keyword"
  }
 ]
}
```

- `version` changes when a field is removed or changes meaning; fields
  may be added without changing it.
- `unsearched_papers`: papers within the search's tag, author, journal
  and year limits that have no kept text: scans, failures, and papers not
  extracted yet. Placeholders are not counted.
- `filename` is the stored name, as other xlibris commands take it.
- `doi` is null for an author's manuscript, which has none; `version_of`
  is then the published paper's DOI. A preprint has its own DOI, and
  `version_of` gives the published paper's.
- `year` may be null; `authors` may be empty.
- `page` counts the PDF's pages from 1, which is not always the number
  printed on the page.
- `passage` is the passage's place, for referring to it again.
- `text` is the whole passage; `marks` are [start, end) character offsets
  in it of each matched stretch (a phrase is one stretch).
- `score` orders results within one search; its scale depends on the
  method.

The exit status is 0 when something was found, 1 when nothing was, and 2
for a query or option that can't be used.

## Measured

On the operator's workstation, with a copy of the real library (307
papers: 299 with text, 2 scans, 6 placeholders), in December 2026:

- Extracting all of them took 31 s, about 0.1 s a paper, giving 24,904
  passages and a 34 MB `text.sql3`.
- Searches took 4 to 90 ms.
- With the passages copied ten times over, about 3,000 papers' worth
  (249,040 passages, 327 MB), a phrase or rare words took 10 to 60 ms, a
  word in most papers ("mantle") 0.6 s, and "the" 1.7 s.

## Embedding search: questions for the operator first

Keyword search misses passages that say the same thing in other words.
Embedding search would find those. Before any of it is built, these go to
the operator:

- **Where the model runs.** On the operator's machine, or is text sent to
  a service? The default expectation is local. Sending library text off
  the machine needs the operator's explicit agreement.
- **Which model, and its cost.** Which model, how large the index is, and
  how long building it takes for the whole library, on this machine.
- **Keeping it in step.** How the index follows imports, replaced PDFs and
  removals (by passage identity, as the keyword index does through its
  triggers), and what happens to it when the model changes: it must be
  rebuilt, and must say which model built it.
- **Showing it is better.** A small set of real queries with known
  answers, tried with keyword search, embedding search and both fused,
  before it is offered as a method.

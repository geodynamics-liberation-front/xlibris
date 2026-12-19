xlibris
=====

A DOI based PDF management system.

Requirements
------------

- Python 3.12 or later (developed against Python 3.15)
- `pdftotext` from poppler-utils
- FUSE 3 (the `fuse3` package on Debian/Ubuntu) or FUSE 2, to mount the
  library. Nothing is compiled: `mfusepy` loads libfuse directly.
- Optionally, OCRmyPDF (`apt install ocrmypdf`, `brew install ocrmypdf`),
  to give scans a text layer with `xlibris ocr`.

Install
-------

    pip install .
    xlibris setup

### Completion in bash and zsh

Tab completes xlibris's commands and options, the choices of options that
have them, and from the library: tags, entries' stored names, people,
venues, and `edit`'s fields and types. Where a PDF, file or folder is
wanted it completes those. The candidates come from the xlibris
installed, so the scripts need no update when xlibris changes; a Tab runs
xlibris once, in about a tenth of a second, and reads the database without
changing it.

For zsh, add this to `~/.zshrc` after `compinit` (with oh-my-zsh, after
the line that sources `oh-my-zsh.sh`):

    source <(xlibris completion zsh)

For bash, add this to `~/.bashrc`:

    source <(xlibris completion bash)

The same scripts are in `shell/zsh/_xlibris` (put it in a folder on
`$fpath` instead, if you like) and `shell/bash/xlibris_completion`.

Settings
--------

`xlibris setup` writes `~/.xlibrisrc.py`, a Python file of settings (`--rc
FILE` uses another). Add your email to it:

    user_email = 'you@example.org'

It is sent with each request to the services articles' details come from
(CrossRef, DataCite, doi.org, OpenAlex), and to Unpaywall, which finds
legal open-access PDFs and requires an email. Without it, nothing is sent
and Unpaywall isn't used.

xlibris keeps the PDFs it downloads itself, from Unpaywall or a link given
to `import`, in a private folder in the system's temporary folder, and
removes it when it exits; they never appear in your downloads, where
`watch` and `fetch` would see them. The `download_dir` setting of older
settings files is no longer used: its folder (`~/Documents/xlibris/downloads`
by default) can be deleted once anything in it worth keeping is imported.

Each request names xlibris, its version and this project's page, plus that
email if it is set, as CrossRef's API etiquette asks:
`xlibris/0.1.0 (https://github.com/geodynamics-liberation-front/xlibris;
mailto:you@example.org)`. With an email, CrossRef can contact you rather
than block xlibris, and serves it from their more reliable pool. Requests
go one at a time, a quarter of a second apart for each service (three
seconds for arXiv, as it asks), and when a service is busy xlibris waits
as long as it is asked to before trying again. Only if a service refuses
xlibris's own header is it asked once more as a browser, as publishers
are (see below).

`xlibris --version` gives the version, which follows semantic versioning
(https://semver.org/).

Naming a paper
--------------

Every command that takes a paper (`show`, `bibtex`, `tag`, `untag`,
`edit`, `remove`, `page`, `ocr`, `merge`, `placeholder`, `unwant`,
`fetch`, `assign`) accepts any of:

    Abers,etal-NatGeo-2017-10.1038\ngeo2922.pdf     # its stored name
    ~/Documents/xlibris/docs/tag/imp/Abers,...pdf    # a path to its file, in any view
    10.1038/ngeo2922                                # a DOI, or doi:10.1038/ngeo2922,
    https://doi.org/10.1038/ngeo2922                #   or a doi.org link, in any case
    2001.03852                                      # an arXiv identifier, or arXiv:2001.03852v2
    SAND92-1382                                     # an identifier given to import --id

A stored name may be given without `.pdf`. A path is taken for a library
paper only inside the library's folder or its mount: a copy elsewhere
that shares a stored name may be another paper.

A DOI names the entry whose own DOI it is; the versions filed under it (a
preprint, an author's manuscript, a supplement) are shown by `show` and
reached by their own DOI or stored name. A command that changes a paper
named by DOI names the versions it left alone. When no entry owns a DOI
and several are filed under it, or more than one owns it, xlibris lists
them and asks which; when it can't ask (not at a terminal), it lists
their stored names and exits with status 3. When nothing matches, it
says so and exits with status 1, and for a DOI says that `xlibris want
DOI` would put the paper on the list of papers to download.

    xlibris show 10.1038/ngeo2922            # its record: title, authors, year, DOI,
                                             #   tags, stored name, PDF or placeholder
    xlibris show --json 10.1038/ngeo2922     # the same as JSON
    xlibris bibtex $(cat dois.txt) > refs.bib

`show` exits with status 1 if a paper isn't in the library, so it also
answers whether a paper is held, and with 4 when a DOI's paper isn't held
but a version filed under it is (a supplement, say: its record is printed,
with a line saying so). With `--json` it gives one element for each
identifier, in order, each with its `query`: the record and its `match`
(`own`, `version`, `name` or `identifier`), or `error`, `not_found` or
`ambiguous` (with its `candidates`).

Importing
---------

    xlibris import paper.pdf                       # a PDF that prints its DOI
    xlibris import 10.1038/nature09828             # a DOI
    xlibris import https://doi.org/10.1038/nature09828
    xlibris import https://example.org/paper.pdf   # a link to a PDF
    xlibris import S0031920101002187               # an Elsevier PII
    xlibris import "Mantle convection with a brittle lithosphere"   # a title

For a PDF, a DOI or PII in its metadata (title, keywords, subject and
XMP) is used first, then an arXiv identifier printed on its first pages
(`arXiv:2001.03852v2`), then a DOI or PII printed there. If there is none,
the title in its metadata is searched for, and only works with a closely
matching title are offered. `pdfinfo`, from poppler-utils like
`pdftotext`, reads the metadata.

A title, of at least three words, is searched for in CrossRef and the best
matches are offered to choose from; `-t` searches for a shorter one. If
CrossRef finds no close title, OpenAlex is asked, then DataCite. When a
PDF names no DOI, xlibris asks for one, and a PII or title can be typed
there instead.

DOIs can be of journal articles, book chapters, whole books, conference
papers, whole proceedings volumes or preprints. Metadata comes from
CrossRef; a DOI it doesn't know is looked up through doi.org, which says
which agency registered it: DataCite's, such as arXiv's and Zenodo's, are
read from DataCite, and others' through doi.org itself. For
conference papers and volumes the conference's name, place and dates are
kept too, and exported to BibTeX as `address`, with biblatex's
`eventtitle` and `eventdate`.

A journal's abbreviation, which goes in filenames, is made from its title
the first time one of its articles is imported: PEPI for Physics of the
Earth and Planetary Interiors, Sci for Science, NatGeo for Nature
Geoscience, JoG for Journal of Glaciology. If another journal already
has that abbreviation, a longer one is used: Geology is Geo, and Geoderma
imported later is Geod. `xlibris edit FILE
abbreviation=G3` changes it for the whole journal, and a settings file can
define `abbreviate_journal(title)` to use its own rule.

### Watching a folder

    cd ~/Downloads
    xlibris watch --tag research                   # or xlibris watch ~/Downloads

`xlibris import --move` deletes each PDF given once the library holds it,
whether imported now or already there; a PDF that is not imported is
kept.

`xlibris watch` imports each PDF that arrives in a folder (the current
one if none is given) while it runs in a terminal, asking what `xlibris
import paper.pdf` asks. A PDF is taken once it has stopped growing, so a
browser's unfinished download (`.crdownload`, `.part`) never is, and PDFs
that arrive during an import wait their turn, in order. Files already in
the folder when it starts are left alone, and the PDFs imported stay
there, as with `import`. `--tag` tags each paper imported, and `--move` deletes each PDF once the
library holds it (as `import --move` does). Ctrl-C stops
it and lists the PDFs that were not imported, and any still waiting. It
looks at the folder every second, which works the same on Linux and
macOS.

### Documents without a DOI

Theses, meeting abstracts and posters, slides, reports, lecture notes,
manuals and the like often have no DOI. Look for one first: `xlibris find-doi "TITLE"` asks CrossRef,
OpenAlex and DataCite. When there is none, the document can be imported
with its details given:

    xlibris import --no-doi thesis --title "Effects of Plate Subduction on the Earth's Deep Water Cycles" \
        --author "Rüpke, Lars Helmuth" --year 2004 --in "Christian-Albrechts-Universität zu Kiel" ruepke.pdf

The kinds are `thesis` (`--degree masters` for a master's), `abstract`,
`poster`, `slides` (of a talk or a lecture), `report`, `chapter`,
`lecture-notes`, `manual` (of software or an instrument), `article`,
`manuscript`, `supplement`, and `other` for anything that fits none of
these. `--in` is where it was published or held: the university,
meeting, meeting or course (slides), institution or report series, book,
journal, or the organization or project that publishes a manual. `--place`,
`--date`, `--publisher`, `--volume`, `--issue`, `--pages` and `--url` are
optional. `--id` keeps a permanent identifier, `handle:`, `urn:`, `isbn:`,
`report:` or `abstract:`, such as `--id report:SAND92-1382`; no two entries
can share one, however it is written. A supplement names its paper with
`--supplement-of DOI`, and is linked to it whether or not the paper is in
the library.

As for a DOI, the title and at least one author's surname must be on the
PDF's first pages, or it is not imported. The stored name has
`nodoi-` and part of the PDF's SHA-256 where a DOI would be, and the kind
where the journal would be, as in `Rüpke-PhD-2004-nodoi-56cc35f4.pdf`; it
is not changed when details are corrected with `xlibris edit`. In BibTeX
they are `@phdthesis`, `@mastersthesis`, `@inproceedings` (abstracts),
`@techreport`, `@incollection`, `@manual`, `@misc` (posters, slides,
lecture notes, supplements and others), `@article` and `@unpublished`.
Posters and slides with a DOI, as Zenodo and figshare register them, are
given their kind on import, as theses and reports are.

`xlibris nodoi` lists every entry without a DOI, `--find TEXT` those whose
title, authors or identifiers contain it. When a DOI turns up later,
`xlibris set-doi FILE DOI` makes the entry an ordinary one, keeping its
tags, if the DOI's record matches the PDF.

`xlibris nodoi --search` looks for those DOIs: it searches each entry's
title as `find-doi` does, and lists the works found, with the `xlibris
set-doi` command for each that shares an author with the entry. Check
that a work is the document itself before running it: a paper published
from a poster, an abstract or a thesis is another work, to import on its
own. Entries that will never have a DOI, such as lecture notes or a
workshop's abstracts, can be marked so with `xlibris no-doi-expected
FILE...` (`--undo` takes the mark off), or at import with
`--no-doi-expected`; the search leaves them out, unless `--force`. Its
requests are paced as any other, so a search of many entries takes a
while.

No file is stored twice: importing a PDF that is already in the library,
with a DOI or without, only adds the tags, and says which entry it is.

These entries need the database's schema version 4, which adds a table of
identifiers. `xlibris downgrade 3` takes the database back for an older
xlibris, once there are no such entries.

### Searching the papers' text

The text of each PDF is extracted, with `pdftotext`, when it is imported,
and kept page by page for search:

    xlibris search '"compaction pressure"' --tag imp

lists the passages that have every word, with the words in double quotes
as a phrase, best first, each with its paper's stored name, DOI and page.
Case, accents, ligatures (and the `ti` PowerPoint's PDFs lose, as in
`Convec=on`), word endings (weaken, weakening) and words
hyphenated across lines don't matter. `--tag` (more than once, for papers
with all the tags), `--author SURNAME`, `--venue NAME` and `--year
2005-2011` narrow it; `-n` limits the passages, 20 by default, and
`--per-paper` those from one paper, 3. `--json` prints them for programs,
in a format described in [docs/search.md](docs/search.md). `xlibris page
FILE PAGE` prints the kept text of a page.

For papers imported before search existed, `xlibris extract` extracts
what isn't kept yet, and can be stopped and run again; it also notices a
PDF that changed. `xlibris scans` lists PDFs with no text, such as scans
without OCR, which search can't find. A placeholder has no text and is
never found.

    xlibris ocr FILE...
    xlibris scans --ocr

give scans a text layer with OCRmyPDF, which must be installed, and keep
their text for search. It runs `ocrmypdf --redo-ocr`, which reads each
page's image even where a page has a line of text already, such as the
one a publisher stamps on a download, and keeps the page images as they
are. The stored PDF is replaced only when the result has the same pages
and more text; it is then searchable and its text can be selected in any
viewer. `xlibris ocr` reads a PDF that has text already only with
`--force`. An import refused because its PDF is a scan says so, with the
`ocrmypdf` command that gives it a text layer to import instead.

Extracted text is imperfect: equations, tables and two-column layouts come
out garbled, and OCR'd text has errors. A passage is a pointer to a page,
not a substitute for reading it. Search runs on this machine, without the
mount or the network; the text is kept in `text.sql3` beside the library's
database. How it is built is in [docs/search.md](docs/search.md).

### Preprints and manuscripts

A preprint, such as one on arXiv or EGUsphere, is imported under its own
DOI and kept as its own entry, linked to the paper it became: its record
names the paper, or else OpenAlex, which merges the two, may know it. The
published paper is imported as well, with the same tags, looking for its
PDF as below but without asking; failing that, a placeholder stands in.
Open-access sources often give the preprint again for the paper: a PDF
that is the same file as the preprint, or that looks like a preprint (an
arXiv stamp, a preprint server's cover sheet, "submitted to",
"manuscript"), is refused, and the placeholder stands in for it too.

A placeholder names the paper and links to it. When the library holds the
paper's preprint, or else its author's manuscript, the placeholder names
that version on its first page, with links to it online and to its file in
the library, and the version's pages follow, so opening the paper shows
what there is to read. Its text is still not searched as the paper's, and
importing the paper's PDF replaces it. A placeholder is made again when a
version of its paper is imported or removed.

    xlibris wanted [--open-access]

lists the papers held only as a placeholder, each with its title, year,
note, links and doi.org link, and the version its placeholder shows.
Download one, then `xlibris import FILE` puts it in place of the
placeholder. `--open-access` asks Unpaywall for a legal copy of each (one
request a paper, and only with `user_email` set); `--json` prints the
list for programs. `--format markdown` or `--format text` prints it to
keep or send to someone who can get the papers: each paper's citation,
note, tags and links, as a checklist or a numbered list, with `--tag`
for one subject:

    xlibris wanted --format markdown --tag cold_nose > cold-nose-papers.md

The list is also where papers to download go:

    xlibris want 10.1016/j.pepi.2017.05.008 --url https://hal.science/hal-01623155 \
        --note "The interplate domain" --tag imp --tag cold_nose

imports the paper's record with a placeholder, and keeps the links it may
be downloaded from, in the order given, with its doi.org link always
last. Wanting it again adds links and tags, and replaces the note; a
paper already held with its PDF is only tagged. A paper leaves the list
when its PDF is imported, by `fetch`, `import` or `watch`; its links and
note go with it. `xlibris unwant FILE or DOI` takes one off the list and
keeps its entry and placeholder (`xlibris want DOI` puts it back), and
`xlibris remove FILE` removes the entry altogether.

    xlibris fetch [--tag TAG] [--move] [FILE or DOI ...]

goes through the list, or the papers tagged or named:

    [1/12] Arcay-PEPI-2017-10.1016\j.pepi.2017.05.008.pdf
        Modelling the interplate domain in thermo-mechanical simulations of subduction (2017)
        The interplate domain
      1) https://hal.science/hal-01623155
      2) https://doi.org/10.1016/j.pepi.2017.05.008
    Press a number to open it in your browser, Enter for the next paper, x to take it off the list, q to stop:

Each is one key, without Enter. Up to nine links are shown at a time;
with more, the Up and Down arrows show the others. A number opens that
link in your browser, and the PDF you download there,
once it arrives in your downloads folder, is imported in place of the
placeholder, if it is the paper. If it isn't, or none arrives, the links
are shown again. `x` takes the paper off the list, as `unwant` does. A
paper imported while fetch runs, as by `watch` in another terminal, is
passed over. `--move` deletes each download once it is imported.

A preprint server keeps one DOI for all of a preprint's versions, so its
record takes the newest title while an older PDF still prints the old one,
and the title check refuses it. When the DOI is a preprint's and all its
authors (at least two) are on the PDF's first pages, xlibris says so, and
the title as printed can be given:

    xlibris import --doi 10.31223/X51K5G --pdf-title "Hydrated peridotites control the scarcity of water subduction to mid-upper mantle depths" preprint.pdf

It must be on the PDF's first pages as given. xlibris prints both titles,
and keeps the printed one with the entry (`pdf_title` in `xlibris edit`,
and a note in BibTeX). For anything else, `--pdf-title` changes nothing.

A PDF with no title in its text, such as a chapter whose title is an
image, fails the title check too. If its first page prints the DOI given,
xlibris says so, and once you have seen that the DOI is printed as the
PDF's own (in a header, a footer or on a cover page, not as a reference),
`--doi-printed` imports it:

    xlibris import --doi 10.1007/978-3-642-05146-3_2 --doi-printed chapter.pdf

xlibris checks that the first page prints exactly that DOI; the decision
that it is the PDF's own is yours.

An author's manuscript, the accepted text without the journal's layout,
has no DOI of its own:

    xlibris import --manuscript-of 10.1038/nature09828 manuscript.pdf

It is kept as its own entry, of type `manuscript`, linked to the paper,
whose title must be on its first pages, and the paper is imported as
well. Its file is named as the paper's would be, with `manuscript-of-`
before the DOI. In BibTeX a preprint is a `@misc` and a manuscript an
`@unpublished`, each with a note naming the published paper.

### The check against the PDF

An import checks the details against the PDF's first pages with text on
them, past blank pages and notices such as a microfilm publisher's: the
title on the first two, the authors on the first three. Each is scored
from 0 to 1, ignoring case, spacing, punctuation, hyphens, line breaks,
ligatures and accents, so OCR errors and marks against names (`Furuichi1*`)
cost little. A long title passes at 0.85; one of 6 words or fewer only
exactly, as short titles turn up on pages that only cite them. The `ti`
ligature that PowerPoint's PDFs lose (`Convec=on`) is read as `ti`. A surname
is scored against whole words by its wrong letters over its length, and
passes at 0.85, so one wrong letter is allowed only in a name of 7 letters
or more and `Li` or `Wu` must be exact. A DOI import needs the title;
an import without a DOI, the title and one author. Every import prints the
scores and the pages they were found on, and a refusal the thresholds
missed. See docs/check.md for how the thresholds were chosen.

When you have looked at a PDF and know what it is, the thresholds and the
pages read can be set for that one file:

    xlibris import --doi 10.7907/541t-s191 --title-match 0.6 --check-pages 5 thesis.pdf

A threshold given holds for a title of any length, so `--title-match 0.95`
lets a short title pass with one letter wrong. A threshold of 0 accepts
anything. The entry records the settings and the
scores, and `xlibris overrides` lists such entries. Agents are told to use
these only for a file you have named.

### Checking the library's files

    xlibris lint

lists, changing nothing, the files in the documents folder that no entry
names, and entries whose file is missing.  The exit status is 1 when it
finds any.  The unnamed files are sorted:

- extra copies of files the library holds, such as an entry's old file
  that an older xlibris left behind when an import renamed the entry;
- other versions of an entry's PDF: named for its DOI, with other bytes,
  such as a scan from before it was OCR'd.  Import one to use it instead
  of the entry's file, or delete it;
- PDFs not in the library, to import.

It also lists placeholders that don't show the preprint or manuscript the
library now holds of their paper, as those made before placeholders
showed one. `xlibris lint --fix` removes the extra copies and makes those
placeholders again; the rest is reported with the command to import it.  An import that renames an entry
now removes its old file itself.

Lint lists authors too (`--fix` never changes them): people who may be
one person, each group with the `xlibris alias` command that would join
them under the name of the one with an ORCID, if only one has, or else
the most fully written name, to run once you have checked they are one;
and papers whose author was placed with a person by a guess.
Surnames are compared ignoring case and accents, with umlauts written
out or not: `Rüpke` may be `Ruepke` or `Rupke`.  See below.

### Authors, people and ORCIDs

Each author in xlibris is a person, with an id shown as `#12`.  Two
people may share a name; the mount gives each their own folder,
`author/Quill, Dana #12`.  Commands take an author as `"Surname, Given"`,
as `#12` (or the folder's name), or as an ORCID; a name two people share is
refused, listing them, so give one by its `#id`.

    xlibris authors [QUERY]

shows each person: their spellings, ORCID and where it came from, their
papers, and whom they were affirmed different from.

ORCIDs come from the records of a person's own papers, never from a
search by name: CrossRef's and DataCite's on import, and then OpenAlex's
for authors the record gives none for (`orcids_from_openalex` in the
settings).  OpenAlex links papers to people by its own inference, so its
ORCID never replaces a publisher's.  `xlibris orcid --backfill` looks up
the papers already in the library: one request a paper, and one to
OpenAlex per 50 papers.  Where a record disagrees with the library it is
reported, and nothing is changed.

`xlibris orcid --check` asks orcid.org itself about each ORCID the library
has, one request a person, and reports an ORCID deprecated in favour of
another (as when someone has two accounts and closes one), one with no
record or deactivated, and a record whose family name is none of the
person's spellings: a mistake in a paper's record, or a changed name.
`--check --fix` replaces each deprecated ORCID with the one orcid.org gives,
recorded as from orcid.org, which no paper's record replaces; one another
person already has is only reported, as they may be one person.  It also
gives people the names their records give (below).

Each paper's author is placed with a person by, in order: their ORCID;
being the only person of the name; of several, the one who has published
with the paper's other authors; otherwise a guess, the one with most
papers, which lint lists. For a name nobody has exactly, an import asks
whether it is the one person who has it written differently, in case,
accents or punctuation (`Van Der Lee, Suzan` and `van der Lee, Suzan`,
`D.W.` and `D. W.`), or else the one person whose name it may be (the
same surname, given names that agree, as `Brown, J.` and `Brown, Jed`)
who alone has published with the paper's other authors; someone with
another ORCID is never asked about. Yes places it with them, as the
operator's decision; no, or no terminal to ask at (as for an agent),
makes a new person, whom lint lists beside the other.  Two authors of one paper are always different
people.  An author typed for an import without a DOI, whose name nobody
in the library has exactly, is placed with the one person whose name it
may be (the same surname, ignoring case and accents, with umlauts
written out or not, and given names that agree, as `Quill, Dana` and
`Quill, Dana Q.`), and the import says so;
with several such people, or none, they are a new person.

What you decide, each undone the same way:

- `xlibris alias SPELLING... PERSON` makes spellings one person.  Their
  papers stay filed under the spelling, so `xlibris alias --undo SPELLING`
  separates it again exactly.  (An xlibris before ORCIDs moved a
  spelling's papers to the person when it was joined, so undoing one of
  those aliases gives back only the papers imported since.)
  Refused for people with different ORCIDs, or affirmed different.
- `xlibris different A B` affirms two people are not one, so lint stops
  listing them; `xlibris different --undo A B` withdraws it, and
  `xlibris lint --ignore-affirmed` lists them anyway, marked, to check.
- `xlibris assign FILE NAME PERSON` moves one of a paper's authors to
  another person, `#id`, or `new` for a new person of the same name.
  Nothing xlibris does later undoes it; assign back to undo.
- `xlibris rename PERSON "Surname, Given"` changes a person's name.
  Renaming back undoes it.

A person's name is the one the mount, `xlibris authors` and search by
author use: the name of the person you join spellings to, or one given
with `rename`. Each paper keeps the name it printed, and BibTeX cites
that, so its author field and its key never change when a person is
joined to another spelling or renamed.

Someone's ORCID record is their own word on their name. `xlibris orcid
--check` lists each person whose record names them otherwise than the
library, and `--check --fix` gives them that name, as it is written there:
`Mueller` stays `Mueller`, and a family name in capitals stays in
capitals. When the record's owner put their names in each other's fields,
its given name being their surname, the two are read the other way round.
A record whose name can't be the person's at all is only reported, as an
ORCID a paper's record gave the wrong author: names are compared ignoring
case and accents, with umlauts written out (`ü` and `ue`), and with one
surname holding all the other's words (`Godoy Rubio` and `Rubio`, `Head
III` and `Head`).

### What the library holds twice

A file is never stored twice. Importing a file already in the library as
the same paper only adds the tags; as another entry, it is refused,
naming that entry. DOIs are compared in any case.

    xlibris duplicates

lists, changing nothing: published papers stored with their own
preprint's or manuscript's PDF (old imports could do this);
one paper under two forms of its DOI; other entries whose PDFs are the
same file; and published papers whose PDF looks like a preprint. Then:

- `xlibris duplicates --repair` stands a placeholder in for each
  published paper of the first kind, keeping its preprint or manuscript,
  and all tags.
- `xlibris merge KEEP DROP` makes DROP part of KEEP: its tags, identifiers
  and versions move to KEEP, and DROP is removed. Only for one paper under
  two forms of its DOI, or two entries whose PDFs are the same file.
- `xlibris placeholder FILE` stands a placeholder in for one published
  paper's PDF.

### Links, and where PDFs come from

For a link, the DOI is taken from the link itself when it holds one, so
the page is not needed. ScienceDirect links hold a PII, Elsevier's own
identifier, which CrossRef turns into the DOI; so do PIIs printed on older
Elsevier PDFs that have no DOI. Otherwise the page is read for a DOI. Many
publishers block scripts. If a page can't be read, import by DOI, or save
the PDF from your browser and import the file.

For a DOI, xlibris looks for the PDF in three places:

1. Unpaywall, for a legal open-access copy (with `user_email` set).
2. The publisher's page, which in practice works only for open access.
   It is asked for with xlibris's own header first. Only if the site
   refuses that (HTTP 403, or a page asking you to prove you are human) is
   it asked once more as a browser, Firefox 24 by default
   (`browser_user_agent` in the settings; `None` turns this off). A site
   that refused is sent the browser header from then on.
3. You. xlibris asks for a PDF, and `b` opens the article in your own
   browser, with your VPN and sign-ins; download the PDF there and xlibris
   imports it as soon as it appears in your downloads folder
   (`browser_download_dir` in the settings, by default XDG's or
   `~/Downloads`). Enter stops waiting. Otherwise give a path to a PDF, or
   press Enter to store a placeholder with a link to the article.

Editing
-------

CrossRef's records are sometimes wrong: a title in capitals, a misspelled
name. To fix one:

    xlibris edit paper.pdf                         # opens $EDITOR on a form
    xlibris edit paper.pdf 'title=A Better Title' 'authors=King, Scott D.'

The fields are title, authors, editors, year, pages, venue, abbreviation,
volume, issue, book_title, publisher, isbn, type and url. The venue is
where an entry appeared, the word bibliographic tools use for it: the
journal, the meeting of an abstract or poster, a chapter's book series, a
thesis's university, a preprint's server. `journal=` is taken for
`venue=`. A venue's title and abbreviation change it for all its entries;
changing the volume, issue or book title moves just this article. The PDF
is renamed when its name changes.

`xlibris show` labels the venue by the kind of entry: Journal, Meeting,
University, Institution, Course, Server, or Venue for the rest.

The filesystem
--------------

    xlibris mount                 # at mountpoint_dir from the settings
    xlibris mount ~/papers        # or anywhere else
    xlibris unmount

The library appears as read-only folders of PDFs:

    all/                          every PDF
    author/Surname, Given/        PDFs an author wrote or edited
    venue/Title/                  a venue's PDFs: a journal, meeting, book series, university...
    tag/name/                     a tag's PDFs
    publication_year/1998/        PDFs by year

Imports, edits and tags show up without remounting. `mkdir tag/name`
creates a tag and `rmdir` removes an empty one; nothing else can be
changed through the mount. A '/' in a venue or author name is shown
as '\'.

`xlibris mount` does nothing if the library is already mounted, and if
an earlier xlibris crashed and left "Transport endpoint is not connected"
behind, it unmounts that first. `-f` keeps it in the foreground and `-d`
shows each FUSE request, for debugging; `-o allow_other` and other FUSE
options are passed on. `shell/bash/bashrc` and `shell/zsh/zshrc` mount the
library when a shell starts, and set `XLIBRIS_MOUNT` to where it is.

### As a service (Linux)

    xlibris service install       # set up, or update, and start it
    xlibris service show          # print the unit files it writes
    xlibris service status
    xlibris service remove        # stop it; mount by hand again

`xlibris service install` runs the mount as a systemd user service: it
starts at login, restarts if it crashes, and takes over from a mount
started by hand, even one in use (with `xlibris unmount --lazy`: a shell
inside the old mount keeps seeing it until it leaves).  A second unit watches the installed xlibris, and when
it is reinstalled (with `uv tool install`, say) restarts the mount under
the new version, once the new `xlibris` runs.  Run `install` again after
moving the settings file or the `xlibris` command; it rewrites the units
and restarts the service.  The shell snippets leave mounting to the
service when it is enabled.  The service isn't available on macOS yet;
`docs/macos.md` has notes for it.

Tests
-----

The tests run offline: CrossRef is answered from XML captured in
`test/fixtures/unixref`, and doi.org, DataCite and OpenAlex from JSON
captured beside it. A test that tries to reach the network fails.

    python3 test/test.py

To check that live CrossRef still returns the format the captures have
(this needs the network):

    XLIBRIS_LIVE_TESTS=1 python3 test/test.py

It compares which fields xlibris can read, not their values, so CrossRef
correcting a name or page does not fail it. If it fails, refresh the
captures and see what changed:

    python3 test/update_fixtures.py
    git diff test/fixtures

`update_fixtures.py` also takes DOIs to capture for new tests.

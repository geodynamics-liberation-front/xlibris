# Using xlibris as an agent

xlibris is the operator's library of papers: each PDF is filed under its
DOI with details from CrossRef, and papers are grouped by tags.  Follow
these instructions when adding papers to it or finding papers in it.

## Rules

- Use only the `xlibris` command.  Never read or change its database, and
  never add, rename or delete files in its library folder.
- Never guess a DOI.  A paper you cannot identify with confidence is
  reported to the operator, not imported.
- Run one `xlibris import` at a time, never several in parallel.  Each
  import asks CrossRef for one record, and xlibris spaces its requests.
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

## 3. Import it

    xlibris import --doi DOI --tag PROJECT --tag SUBJECT FILE

Give `--tag` once for each tag.  xlibris looks the DOI up in CrossRef and
checks that its title appears on the PDF's first pages.

- Exit status 0: the paper is in the library.  Its stored name is printed
  after "Stored as".
- Exit status 1: it was not imported, and the message says why.  If the
  title did not match, check the DOI again; never work around the check.
  If it still does not match, report the file to the operator.
- Importing a paper that is already in the library only adds the tags, so
  it is safe to run again.

When you have finished, tell the operator how many papers you imported
with each tag, and list every file you did not import with the reason.

## Finding papers in the library

- `xlibris bibtex FILE` prints a BibTeX entry for a stored paper; FILE is
  its stored name.
- When the library is mounted, its folder has `tag/TAG/`, `author/`,
  `journal/` and `publication_year/` views of the papers, read only.
  Importing doesn't need the mount; only finding papers this way does.
  The end of this guidance says whether it is mounted.

from . import doi
from . import pii
import html
import os
import re
import subprocess
import tempfile
from unidecode import unidecode

# Function that converts a PDF to text using pdfttext
pdf_to_text=None

def set_pdf_to_text(f):
    global pdf_to_text
    pdf_to_text=f

def pdf_to_text_pdftotext(pdf):
    with open(os.devnull) as nul:
        return subprocess.check_output(["pdftotext",pdf,'-'],stderr=nul).decode('utf-8','replace')

def first_pages_text(pdf,pages=2):
    """The text of a PDF's first pages, where a paper prints its title and DOI"""
    try:
        with open(os.devnull) as nul:
            return subprocess.check_output(["pdftotext","-f","1","-l",str(pages),pdf,'-'],
                                           stderr=nul).decode('utf-8','replace')
    except (OSError,subprocess.CalledProcessError):
        return pdf_to_text(pdf)

def pdf_to_text_ps2ascii(pdf):
    with open(os.devnull) as nul:
        return subprocess.check_output(["ps2ascii",pdf],stderr=nul).decode('utf-8','replace')

def pdf_to_text_pdfminer(pdf):
    pass

def _pdf_string(s):
    return '(%s)'%s.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')

def simple_pdf(lines,links=None):
    """
    A single page PDF of lines of text, in Helvetica.  links: {line index:
    URI}, making those lines links.  Returns the name of a temporary file,
    the caller is responsible for removing it.
    """
    lines=[unidecode(l) for l in lines]
    text=''.join(['%s Tj T*\n'%_pdf_string(l) for l in lines])
    stream='BT /F1 11 Tf 14 TL 72 720 Td\n%sET'%text
    annots=[]
    for i,uri in sorted((links or {}).items()):
        # Line i's baseline is 14 points below the one before
        y=720-14*i
        annots.append('<< /Type /Annot /Subtype /Link /Rect [72 %d 540 %d] /Border [0 0 0] '
                      '/A << /S /URI /URI %s >> >>'%(y-3,y+11,_pdf_string(unidecode(uri))))
    annot_refs=' /Annots [%s]'%' '.join('%d 0 R'%(6+n) for n in range(len(annots))) if annots else ''
    objects=['<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R '
            '/Resources << /Font << /F1 5 0 R >> >>%s >>'%annot_refs,
        '<< /Length %d >>\nstream\n%s\nendstream'%(len(stream),stream),
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']+annots
    out='%PDF-1.4\n'
    offsets=[]
    for n,o in enumerate(objects):
        offsets.append(len(out))
        out+='%d 0 obj\n%s\nendobj\n'%(n+1,o)
    xref=len(out)
    out+='xref\n0 %d\n0000000000 65535 f \n'%(len(objects)+1)
    out+=''.join(['%010d 00000 n \n'%offset for offset in offsets])
    out+='trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n'%(len(objects)+1,xref)
    with tempfile.NamedTemporaryFile(suffix='.pdf',delete=False) as f:
        f.write(out.encode('ascii'))
    return f.name

# Fields of the document information dictionary read for identifiers.
# Custom fields are read too: Elsevier, for one, adds 'doi'.
INFO_SKIPPED=('Creator','Producer','CreationDate','ModDate','Tagged','UserProperties',
    'Suspects','Form','JavaScript','Pages','Encrypted','Page size','Page rot','File size',
    'Optimized','PDF version','Custom Metadata','Metadata Stream','Trapped')

def _pdfinfo(pdf,*options):
    """pdfinfo's output, or '' when it fails or is not installed"""
    try:
        with open(os.devnull,'w') as nul:
            return subprocess.check_output(['pdfinfo',*options,pdf],stderr=nul).decode('utf-8','replace')
    except (OSError,subprocess.CalledProcessError):
        return ''

def get_pdf_info(pdf):
    """The PDF's document information, {field: value}, custom fields included"""
    info={}
    for line in _pdfinfo(pdf,'-custom','-enc','UTF-8').splitlines():
        key,sep,value=line.partition(':')
        if sep and key.strip() not in INFO_SKIPPED and value.strip():
            info[key.strip()]=value.strip()
    return info

def get_pdf_xmp_text(pdf):
    """The text of each element of the PDF's XMP metadata, one per line"""
    xmp=_pdfinfo(pdf,'-meta')
    return '\n'.join(t.strip() for t in re.findall(r'>([^<>]+)<',xmp) if t.strip())

# Titles that tools write instead of the document's: 'Microsoft Word -
# paper.doc', 'untitled', a file name
_NOT_A_TITLE=re.compile(r'^(microsoft (word|powerpoint)|untitled|title|document\d*)\b'
    r'|\.(docx?|tex|dvi|pdf|ps|eps|indd|qxd|rtf|txt)\b',re.I)

_JOURNAL_DOI=re.compile(r'/\(ISSN\)',re.I)

def plausible_title(title):
    """Whether a metadata title looks like an article's title"""
    return (title!=None and len(title.split())>=3
            and not _NOT_A_TITLE.search(title.strip()) and doi.doi_from_string(title)==[])

def get_metadata_from_pdf(pdf):
    """
    Identifiers in a PDF's metadata, which can hold them when its text does
    not: {'doi': [...], 'pii': [...], 'title': title or None}.  The title
    is only given when it looks like an article's.
    """
    info=get_pdf_info(pdf)
    lines=['%s: %s'%(k,v) for k,v in info.items()]+get_pdf_xmp_text(pdf).splitlines()
    dois=[]
    piis=[]
    for line in lines:
        # Wiley adds the journal's own DOI, 10.1002/(ISSN)1944-8007
        dois.extend(d for d in doi.doi_from_string(line) if d not in dois and not _JOURNAL_DOI.search(d))
        piis.extend(p for p in pii.pii_from_string(line) if p not in piis)
    # Some publishers write entities: 'Long&hyphen;Lived', 'World&apos;s'
    title=html.unescape(info['Title']) if 'Title' in info else None
    return {'doi':dois,'pii':piis,'title':title if plausible_title(title) else None}

def get_pii_from_pdf(pdf):
    """
    PIIs labelled 'PII' on a PDF's first pages, as older Elsevier articles
    print them
    """
    return pii.pii_from_string(first_pages_text(pdf))

def get_doi_from_pdf(pdf):
    """
    The DOIs on a PDF's first pages, in order.  A paper prints its own DOI
    there; the reference list further on holds the DOIs of papers it cites.
    """
    doi_numbers=[]
    for line in first_pages_text(pdf).splitlines():
        doi_numbers.extend(doi.doi_from_string(line))
    unique_doi=[]
    [unique_doi.append(d) for d in  doi_numbers if d not in unique_doi]
    return unique_doi


# What a preprint or author's manuscript prints on its first page and a
# published paper does not.  Not 'Manuscript received ...', which many
# journals print.
_PREPRINT_MARKS=[
    ('an arXiv stamp',re.compile(r'\barXiv:\s?(\d{4}\.\d{4,5}|[a-z\-]+(\.[A-Z]{2})?/\d{7})',re.I)),
    ("a preprint server's cover sheet",re.compile(
        r'non-?\s?peer[\s-]+reviewed|this (manuscript|paper|article) is a(n? \w+)? preprint'
        r'|\b(EarthArXiv|ESS Open Archive|bioRxiv|medRxiv|Research Square|Authorea|SSRN)\b',re.I)),
    ('"preprint"',re.compile(r'\bpre-?print\b',re.I)),
    ('"submitted to"',re.compile(r'\bsubmitted\s+to\b',re.I)),
    ('"manuscript"',re.compile(r"\b(author'?s'?\s+(accepted\s+)?manuscript|accepted\s+manuscript"
                               r'|manuscript\s+(draft|version|submitted|under\s+review|in\s+preparation))\b',re.I)),
]

# How a thesis says it was submitted, which is not a mark of a preprint:
# 'A dissertation submitted to ETH Zurich for the degree of ...'
_THESIS_SUBMISSION=re.compile(r'\b(dissertation|thesis)\s+(is\s+)?submitted\s+to\b'
                              r'|\bsubmitted\s+to\b[^.]{0,200}?\b(for\s+the\s+degree|in\s+partial\s+fulfil)',re.I)

def preprint_marks(pdf,version_doi=None):
    """
    Why the PDF looks like a preprint or an author's manuscript, from its
    first page: an arXiv stamp, a preprint server's cover sheet, "submitted
    to", "manuscript", or version_doi, the preprint's own DOI, printed on
    it.  None when nothing marks it as one.
    """
    text=' '.join(first_pages_text(pdf,1).split())
    text=_THESIS_SUBMISSION.sub(' ',text)
    if version_doi and version_doi.lower() in text.lower():
        return 'the preprint\'s DOI, %s'%version_doi
    for reason,pattern in _PREPRINT_MARKS:
        if pattern.search(text):
            return reason
    return None

# What is checked against the details given for a PDF: its first pages
# with something on them, past blank pages and notices put in front of a
# scan; the title on CHECK_TITLE_PAGES of them, and the authors, who may
# close a preface, on CHECK_AUTHOR_PAGES
CHECK_TITLE_PAGES=2
CHECK_AUTHOR_PAGES=3
CHECK_MAX_PAGES=8
_BLANK_LETTERS=15
_NOTICE=re.compile(r'information to users|reproduced from the microfilm|this manuscript has been reproduced'
                   r'|\bUMI\b|ProQuest|University Microfilms|Early English Books',re.I)

class CheckPages(object):
    """The text of a PDF's pages that the details given for it are checked against"""
    def __init__(self,title_pages,author_pages,skipped):
        self.title_pages=title_pages      # [(page number, text)]
        self.author_pages=author_pages
        self.skipped=skipped              # [(page number, why)]
    @property
    def title_text(self):
        return '\n'.join(t for _,t in self.title_pages)
    @property
    def author_text(self):
        return '\n'.join(t for _,t in self.author_pages)
    def describe(self):
        """Which pages were read, as a refusal says"""
        def pages(ps):
            ns=[n for n,_ in ps]
            if not ns:
                return 'none'
            return 'page %d'%ns[0] if len(ns)==1 else 'pages %s'%', '.join(str(n) for n in ns)
        said='the title was looked for on %s and the authors on %s'%(
            pages(self.title_pages),pages(self.author_pages))
        if self.skipped:
            said+=', after skipping %s'%', '.join('page %d (%s)'%(n,why) for n,why in self.skipped)
        return said

def check_pages(pdf,pages=None):
    """
    The pages of a PDF its details are checked against: the first ones
    with text, skipping blank pages and notices such as a microfilm
    publisher's 'Information to users'.  pages, if given, is how many of
    them are read for both the title and the authors.
    """
    title_pages=pages or CHECK_TITLE_PAGES
    author_pages=pages or CHECK_AUTHOR_PAGES
    try:
        with open(os.devnull) as nul:
            out=subprocess.check_output(["pdftotext","-f","1","-l",str(max(CHECK_MAX_PAGES,author_pages+5)),pdf,'-'],
                                        stderr=nul).decode('utf-8','replace')
        texts=out.split('\f')
    except (OSError,subprocess.CalledProcessError):
        texts=[pdf_to_text(pdf) or '']
    content=[]
    skipped=[]
    for n,text in enumerate(texts,1):
        if len(content)>=max(title_pages,author_pages):
            break
        if sum(c.isalpha() for c in text)<_BLANK_LETTERS:
            if n<len(texts) or text.strip():
                skipped.append((n,'blank'))
            continue
        if not content and _NOTICE.search(text):
            skipped.append((n,'a notice'))
            continue
        content.append((n,text))
    # Trailing blank pages past the end of the PDF are not worth naming
    skipped=[(n,why) for n,why in skipped if n<=max([c for c,_ in content],default=0) or why!='blank']
    return CheckPages(content[:title_pages],content[:author_pages],skipped)

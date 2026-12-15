from . import doi
from . import pii
import os
import subprocess
import tempfile
import textwrap
from unidecode import unidecode

# Function that converts a PDF to text using pdfttext
pdf_to_text=None

def set_pdf_to_text(f):
    global pdf_to_text
    pdf_to_text=f

def pdf_to_text_pdftotext(pdf):
    with open(os.devnull) as nul:
        return subprocess.check_output(["pdftotext",pdf,'-'],stderr=nul).decode('utf-8','replace')

def pdf_to_text_ps2ascii(pdf):
    with open(os.devnull) as nul:
        return subprocess.check_output(["ps2ascii",pdf],stderr=nul).decode('utf-8','replace')

def pdf_to_text_pdfminer(pdf):
    pass

def get_proxy(article):
    """
    Creates a single page PDF that stands in for an article whose actual PDF
    is not available.  Returns the name of a temporary file, the caller is 
    responsible for removing it.
    """
    lines=['Proxy for an article whose PDF was not available','']
    for s in (article.title,'doi:%s'%article.doi,article.url):
        lines.extend(textwrap.wrap(unidecode('%s'%(s or '')),80))
    text=''.join(['(%s) Tj T*\n'%l.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
        for l in lines])
    stream='BT /F1 11 Tf 14 TL 72 720 Td\n%sET'%text
    objects=['<< /Type /Catalog /Pages 2 0 R >>',
        '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R '
            '/Resources << /Font << /F1 5 0 R >> >> >>',
        '<< /Length %d >>\nstream\n%s\nendstream'%(len(stream),stream),
        '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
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

def get_pii_from_pdf(pdf):
    """PIIs labelled 'PII' in a PDF, as older Elsevier articles print them"""
    return pii.pii_from_string(pdf_to_text(pdf))

def get_doi_from_pdf(pdf):
    doi_numbers=[]
    #
    for line in pdf_to_text(pdf).splitlines():
        doi_numbers.extend(doi.doi_from_string(line))
    unique_doi=[]
    [unique_doi.append(d) for d in  doi_numbers if d not in unique_doi]
    return unique_doi


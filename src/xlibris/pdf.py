import doi
import os
import subprocess

# Function that converts a PDF to text using pdfttext
pdf_to_text=None

def set_pdf_to_text(f):
    global pdf_to_text
    pdf_to_text=f

def pdf_to_text_pdftotext(pdf):
    with open(os.devnull) as nul:
        return subprocess.check_output(["pdftotext",pdf,'-'],stderr=nul)

def pdf_to_text_ps2ascii(pdf):
    with open(os.devnull) as nul:
        return subprocess.check_output(["ps2ascii",pdf],stderr=nul)

def pdf_to_text_pdfminer(pdf):
    pass

def get_doi_from_pdf(pdf):
    doi_numbers=[]
    #
    for line in pdf_to_text(pdf).splitlines():
        doi_numbers.extend(doi.doi_from_string(line))
    unique_doi=[]
    [unique_doi.append(d) for d in  doi_numbers if d not in unique_doi]
    return unique_doi


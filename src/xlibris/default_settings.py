import os
import xlibris.pdf as xpdf

# The root XLibris directory
xlibris_dir=os.path.expanduser('~/Documents/xlibris')

# The directory where documents are saved when downloaded
download_dir=os.path.join(xlibris_dir,'downloads')

# The directory where the acutal documents are housed
doc_dir=os.path.join(xlibris_dir,'.docs')

# the directory the database is stored in
db_dir=os.path.join(xlibris_dir,'db')

# location and name of the database
db_file=os.path.join(db_dir,'xlibris.sql3')

# the mount point for the virtual filesystem
mountpoint_dir=os.path.join(xlibris_dir,'docs')

# prompt when multiple DOI are found?
prompt_doi=True

# Delete the original file when importing?
move_file=False

# Ask OpenAlex, on import, for the ORCIDs of authors the paper's record
# gives none for.  One request per paper; OpenAlex's links between papers
# and people are its own inference, so its ORCID never replaces a
# publisher's or DataCite's.
orcids_from_openalex=True

# A place to dump logs and other stuff
log_dir=os.path.join(xlibris_dir,'log')

# Set the PDF to Text function
xpdf.set_pdf_to_text(xpdf.pdf_to_text_pdftotext)

# The format of the bibTex key
bibtex_key='{article.authors[0].surname}{article.issue.journal.abbreviation}{article.earliest_publication.year:04d}{iter}'

# Proxy information.  This can be used to access
# journal websites behind a paywall when off
# of a campus network.  It is used for http and https.
#import xlibris.www as www
# username/password if the proxy requires authentication
#www.proxy_user = 'your_user_name'
#www.proxy_password = 'your_password'
# proxy hostname and port
#www.proxy_address = 'proxy.example.com'
#www.proxy_port = 8080

# Your email.  It is sent with each request to:
#  - CrossRef, where articles' details come from, so that they can contact
#    you about xlibris's requests rather than block them; it also gets
#    their more reliable service;
#  - Unpaywall, which finds legal open-access PDFs, and requires an email.
# Without it nothing is sent, and Unpaywall is not used.
#user_email = 'you@example.org'

# The browser header sent to a publisher that refuses xlibris's own, once
# per page.  Without it, Firefox 24 on an old Mac; None never sends one.
#browser_user_agent = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10.8; rv:24.0) Gecko/20100101 Firefox/24.0'

# Where your browser saves downloads, watched when you choose to download
# a PDF in your browser.  Without it, your downloads folder (XDG's, or
# ~/Downloads).
#browser_download_dir = os.path.expanduser('~/Downloads')

# A new journal's abbreviation, used in filenames, is made from its title:
# PEPI for Physics of the Earth and Planetary Interiors, Sci for Science,
# NatGeo for Nature Geoscience.  To use your own rule instead:
#def abbreviate_journal(title):
#    return ...

# Fuction that returns a base filename for an article.
# This function must return a unique filename or bad thing happen
def format_filename(article):
    doi=article.doi.replace("/","\\")
    abbrev=article.issue.journal.abbreviation
    year=article.get_publication_year()
    # Edited books are named after their editors
    people=article.authors or article.editors
    if len(people)==0:
        # Some records, often book chapters, list no authors
        return "Anonymous-%s-%s-%s"%(abbrev,year,doi)
    sn=people[0].surname.replace(' ','_')

    if len(people)==1:
        filename="%s-%s-%s-%s"%(sn,abbrev,year,doi)
    elif len(people)==2:
        author2=people[1]
        sn2=author2.surname.replace(' ','_')
        filename="%s,%s-%s-%s-%s"%(sn,sn2,abbrev,year,doi)
    else:
        filename="%s,etal-%s-%s-%s"%(sn,abbrev,year,doi)
    return filename

if __name__=='__main__':
    import sys
    print((locals()[sys.argv[1]]))

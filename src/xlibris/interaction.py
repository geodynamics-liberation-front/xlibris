from . import browser
from . import registry
from . import lookup
from . import pii as xpii
import os
import select
from . import settings
import sys
import time
from subprocess import Popen
from . import LOG

PROXY='__proxy__'

class NullProgress(object):
    def start(self):
        pass
    def end(self):
        pass
    def progress(self,amt=None):
        pass

class TerminalProgress(object):
    """
    A progress bar on out, which is standard error, so that what a command
    prints, such as JSON, is not mixed with it
    """
    def __init__(self,width=80,out=sys.stderr):
        self.width=int(width)-2
        self.out=out
        self._val=-2
        self._step=1

    def _cursor(self,shown):
        # Written to out, not by setterm to standard output
        if getattr(self.out,'isatty',lambda: False)():
            self.out.write('\x1b[?25h' if shown else '\x1b[?25l')

    def start(self):
        self._cursor(False)
        self.out.write('[')
        self.out.write(' '*self.width)
        self.out.write(']')
        self.out.flush()

    def end(self):
        self.out.write('\n')
        self._cursor(True)
        self.out.flush()

    def progress(self,amt=None):
        if amt==None:
            val=self._val+self._step
            if val==(self.width-1) or val==0:
                self._step*=-1
            if val<0:
                val=0
            s=' '*(val)
            s=s+'*'
        else:
            val=int((self.width-1)*amt)
            s='='*(val+1)
        if val!=self._val:
            self.out.write('\b'*(self.width+1))
            self.out.write(s)
            self.out.write(' '*(self.width-len(s)))
            self.out.write(']')
            self.out.flush()
            self._val=val
    
# Escape sequences of the arrow keys a terminal sends
ARROWS = {b'[A': 'up', b'OA': 'up', b'[B': 'down', b'OB': 'down'}


def read_key(fd):
    """
    One key pressed on the terminal fd, without Enter: 'enter', 'up',
    'down', 'escape', or the character typed, in lower case.  Ctrl-C still
    stops the command.
    """
    import termios
    import tty
    old = termios.tcgetattr(fd)
    try:
        # TCSANOW keeps a key typed ahead, which the default would discard
        tty.setcbreak(fd, termios.TCSANOW)
        ch = os.read(fd, 1)
        if ch == b'\x1b':
            # An arrow's sequence follows at once; Escape alone has none
            seq = b''
            while len(seq) < 2 and select.select([fd], [], [], 0.05)[0]:
                seq += os.read(fd, 1)
            return ARROWS.get(seq, 'escape')
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)
    if ch in (b'\n', b'\r'):
        return 'enter'
    return ch.decode('utf-8', 'replace').lower()


class TerminalInteraction(object):
    def __init__(self,out=sys.stdout,err=sys.stderr):
        self.output=out
        self.err=err

    def writeln(self,s=''):
        self.output.write(s+'\n')

    def write(self,s):
        self.output.write(s)
        self.output.flush()

    def error(self,s=''):
        self.err.write(s)
        self.err.write('\n')
        self.err.flush()

    def read(self,s=''):
        return input(s)

    def confirm(self,question):
        """
        True or False, from y or n typed after the question, asked again
        until one is.  None when standard input isn't a terminal, as for an
        agent, or at the end of input: nobody was there to say.
        """
        try:
            terminal=sys.stdin.isatty()
        except (AttributeError,ValueError):
            terminal=False
        if not terminal:
            return None
        while True:
            try:
                answer=self.read(question).strip().lower()
            except EOFError:
                return None
            if answer in ('y','yes'):
                return True
            if answer in ('n','no'):
                return False

    def read_key(self,s=''):
        """
        One key, as read_key gives it, after the prompt s.  When standard
        input isn't a terminal, a line is read instead: empty for 'enter',
        or 'up' and 'down' typed out.
        """
        try:
            terminal=sys.stdin.isatty()
        except (AttributeError,ValueError):
            terminal=False
        if not terminal:
            line=self.read(s).strip().lower()
            return line or 'enter'
        self.write(s)
        key=read_key(sys.stdin.fileno())
        self.write('%s\n'%('' if key=='enter' else key))
        return key

    def input_ready(self,timeout):
        """Waits up to timeout seconds; True if a line can be read"""
        try:
            if sys.stdin.isatty():
                return bool(select.select([sys.stdin],[],[],timeout)[0])
        except (OSError,ValueError):
            pass
        time.sleep(timeout)
        return False

    def event(self,event):
        """Says what is being done, and returns its progress bar: both on standard error"""
        self.err.write("%s\n" % event )
        self.err.flush()
        return TerminalProgress(out=self.err)

    def edit_file(self,f):
        try:
            editor=os.environ['EDITOR']
        except KeyError:
            self.writeln("Default editor not set.\nSelect editor or [enter] to skip")
            editor=self.read("editor: ")
        if editor!="":
            Popen([editor,f]).wait()
            
    def edit_text(self,text):
        """Opens the user's editor on text and returns it as saved"""
        import tempfile
        with tempfile.NamedTemporaryFile('w',suffix='.txt',delete=False,encoding='utf-8') as f:
            f.write(text)
        try:
            self.edit_file(f.name)
            with open(f.name,encoding='utf-8') as edited:
                return edited.read()
        finally:
            os.unlink(f.name)

    def no_doi(self,source):
        LOG.debug("Found 0 DOI in %s",source)
        article=None
        while article==None:
            self.write("Could not find DOI in %s, enter a DOI, PII or title, or [Enter] to skip.\n"%source)
            doi_number=self.read('DOI: ').strip()
            if doi_number=='':
                break
            article=self._get_input_article(doi_number)
        return article

    def verify_doi(self,article):
        a=None
        LOG.debug("Found 1 DOI: %s",article.doi)
        if settings.settings.prompt_doi:
            while a==None:
                self.write("%s : '%s'\n"%(article.doi,article.title))
                authors=', '.join(["%s %s"%(author.given_name,author.surname) for author in article.authors])
                self.write('%s    by %s\n'%(' '*len(article.doi),authors))
                self.write('%s    %s (%s)\n'%(' '*len(article.doi),article.issue.journal.title,article.get_publication_year()))
                self.write('\n')
                self.write("[Enter] to accept, 's' to skip, or enter a DOI, PII or title.\n")
                input_str=self.read('DOI: ').strip()
                if input_str=='':
                    a=article
                elif input_str=='s' or input_str=='S':
                    break
                else:
                    a=self._get_input_article(input_str)
        else:
            a=article
        return a

    def select_doi(self,articles,source):
        LOG.debug("Got multiple DOIs: %s"%[a.doi for a in articles])
        article=None
        if settings.settings.prompt_doi:
            while article==None:
                sys.stderr.write("Multiple DOI found, select the correct DOI for %s.\n"%source)
                for n,a in enumerate(articles):
                    self.write("[%3d] %s : '%s'\n"%(n,a.doi,a.title))
                    authors=', '.join(["%s %s"%(author.given_name,author.surname) for author in a.authors])
                    self.write('      %s    by %s\n'%(' '*len(a.doi),authors))
                    self.write('      %s    %s (%s)\n'%(' '*len(a.doi),a.issue.journal.title,a.get_publication_year()))
                    self.write('\n')
                self.write("Select DOI 0 to %d, 's' to skip, or enter a DOI, PII or title.\n"%(len(articles)-1))
                input_str=self.read('DOI [0]: ').strip()
                if input_str=='':
                    article=articles[0]
                elif input_str=='s' or input_str=='S':
                    break
                else:
                    try:
                        article=articles[int(input_str)]
                    except ValueError:
                        article=self._get_input_article(input_str)
                    except Exception:
                        pass
        else:
            article=articles[0]
        return article

    def _get_titled_article(self,title):
        """The article chosen from those best matching a title"""
        articles=lookup.articles_for_title(
            title,lambda dois: [registry.get_article_from_doi(d) for d in dois],keep_all=True)
        if len(articles)==0:
            self.error("No article found titled '%s'\n"%title)
            return None
        return self.select_doi(articles,"'%s'"%title)

    # How long to wait for a PDF from the browser, and how often to look
    BROWSER_WAIT=15*60
    BROWSER_POLL=1.0

    def no_pdf(self,source,page=None):
        """
        Asks for a PDF when none could be downloaded.  With page, the PDF
        can be downloaded from it in the user's browser.
        """
        pdf=None
        self.write("Unable to download the PDF for %s.\n"%source)
        while pdf == None:
            browser_option="'b' to download it in your browser, " if page else ''
            input_str=self.read("'s' to skip, %spath to PDF or [enter] to import with proxy PDF\n"%browser_option)
            if input_str=='s':
                break
            elif input_str=='b' and page:
                pdf=self.download_in_browser(page)
            elif input_str == '':
                pdf=PROXY
            else:
                if os.path.exists(input_str):
                    pdf=input_str
        return pdf

    def download_in_browser(self,page):
        """
        Opens page in the user's browser and waits for a PDF to arrive in
        their downloads folder: its path, or None to ask again
        """
        directory=getattr(settings.settings,'browser_download_dir',None) or browser.default_download_dir()
        watcher=browser.DownloadWatcher(directory)
        if browser.open_page(page):
            self.write("Opened %s in your browser.\n"%page)
        else:
            self.write("Open %s in your browser.\n"%page)
        self.write("Download the PDF there and it is imported once it appears in %s.\n"
                   "[enter] to stop waiting\n"%directory)
        waited=0
        while waited<self.BROWSER_WAIT:
            pdf=watcher.poll()
            if pdf:
                self.write("Found %s\n"%pdf)
                return pdf
            if self.input_ready(self.BROWSER_POLL):
                self.read()
                return None
            waited+=self.BROWSER_POLL
        self.write("No PDF arrived in %d minutes.\n"%(self.BROWSER_WAIT//60))
        return None

    def verify_pdf(self,pdf):
        return pdf

    def select_pdf(self,pdfs,source):
        LOG.debug("Got multiple pdfs: %s" % pdfs )
        pdf=None
        if settings.settings.prompt_pdf:
            while pdf==None:
                self.write("Multiple PDFs found, select the correct PDF for %s.\n"%source)
                for n,p in enumerate(pdfs):
                    sys.stderr.write("[%3d] %s '\n"%(n,p))
                self.write("Select PDF 0 to %d, 's' to skip, 'p' for proxy PDF or or compete path to PDF\n"%(len(pdfs)-1))
                input_str=self.read('PDF [0]: ').strip()
                if input_str=='':
                    pdf=pdfs[0]
                elif input_str=='p' or input_str=='P':
                    pdf=PROXY
                elif input_str=='s' or input_str=='S':
                    break
                else:
                    try:
                        pdf=pdfs[int(input_str)]
                    except ValueError:
                        if os.path.exists(input_str):
                            pdf=input_str
                    except Exception:
                        pass
        else:
            pdf=pdfs[0]
        return pdf

    def _get_input_article(self,doi_number):
        """The article for a DOI, PII or title typed in"""
        doi_number=doi_number.strip()
        if doi_number.lower().startswith('http') and not doi_number.lower().startswith(('http://dx.doi.org/','https://doi.org/','https://dx.doi.org/')): # a url
            pass
        elif '10.' in doi_number:
            # strip any prefix doi: "doi " dx.doi.org/  http://dx.doi.org
            doi_number=doi_number[doi_number.index('10.'):]
        elif xpii.is_pii(doi_number):
            dois=lookup.dois_for_pii(doi_number)
            if len(dois)==0:
                self.error("No DOI found for PII %s\n"%doi_number)
                return None
            doi_number=dois[0]
        elif lookup.is_title(doi_number):
            return self._get_titled_article(doi_number)
        else:
            self.error("'%s' is not a DOI, PII or title\n"%doi_number)
            return None

        article=registry.get_article_from_doi(doi_number)
        if article==None:
            self.error("Unable to get metadata for DOI: %s\n"%doi_number)

        return article

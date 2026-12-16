"""
Builds src/xlibris/utl.json, the table BibTeX output is translated with:
each non-ASCII character to LaTeX.  Run it after changing the sources.

Sources: utf8ienc.dtx, LaTeX's own inputenc definitions, then
unicode_latex.txt for what that lacks.  Only non-ASCII characters are
translated: ASCII ones such as _ and ~ are left for the user, as they are
needed as they are in DOIs and URLs.  A translation whose LaTeX itself holds
non-ASCII characters, such as '\\=Ü', is left out, as it would not make the
output ASCII.  unicode_latex.txt writes most backslashes doubled, as in
Python source, and they are undoubled.
"""
import ast
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
TABLE = os.path.join(HERE, '..', '..', 'src', 'xlibris', 'utl.json')


def build(directory=HERE):
    """The table, as {codepoint: LaTeX}"""
    translation_table = {}

    # LaTeX's base package
    with open(os.path.join(directory, 'utf8ienc.dtx'), encoding='utf-8') as f:
        for line in f:
            m = re.match(r'%.*\DeclareUnicodeCharacter\{(\w+)\}\{(.*)\}', line)
            if m:
                codepoint, latex = m.groups()
                latex = latex.replace('@tabacckludge', '')  # remove useless (??) '@tabacckludge'
                if latex[-1] != '}':
                    latex = latex + '{}'
                translation_table[int(codepoint, 16)] = latex

    # Additional translations from the internet
    with open(os.path.join(directory, 'unicode_latex.txt'), encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line.startswith('#') or not line:
                continue
            m = re.match(r'(\S+).*?"(.*)"', line)
            if m is None:
                print('Line did not match regular expression : %s' % line)
                continue
            unichar, latex = m.groups()
            try:
                codepoint = ord(ast.literal_eval(unichar))
            except (TypeError, ValueError, SyntaxError):
                print('Unable to process unicode character %s' % unichar)
                continue
            latex = latex.replace('\\\\', '\\')
            if codepoint not in translation_table and latex.isascii():
                translation_table[codepoint] = latex
    return {c: latex for c, latex in translation_table.items() if c >= 128}


def write(translation_table, path=TABLE):
    """One character per line, in codepoint order, so diffs are readable"""
    lines = ['  %s: %s' % (json.dumps(chr(c), ensure_ascii=False), json.dumps(latex))
             for c, latex in sorted(translation_table.items())]
    with open(path, 'w', encoding='utf-8') as f:
        f.write('{\n' + ',\n'.join(lines) + '\n}\n')


if __name__ == '__main__':
    table = build()
    write(table)
    print("été à l'eau".translate(table))
    print('Mühlhaus, H.-B.'.translate(table))

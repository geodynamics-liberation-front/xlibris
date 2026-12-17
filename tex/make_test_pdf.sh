#!/bin/sh

mkdir -p ../test/pdf

for t in  \
	article_10.prefix  \
	article_doi_prefix  \
	article_dx.doi.org_prefix  \
	duplicate_author  \
	duplicate_issue  \
	duplicate_journal  \
	article_pii  \
	article_metadata_doi  \
	article_metadata_title  \
	article_metadata_xmp  \
	article_preprint  \
	article_arxiv  \
	article_retitled_preprint  \
	chapter_doi_footer  \
	doi_on_page_two  \
	fulltext_paper  \
	fulltext_other  \
	fulltext_scan  \
	book ; do
		echo $t
		pdflatex $t.tex
		cp $t.pdf ../test/pdf
done

# cleanup
rm -f *.aux *.log *.pdf



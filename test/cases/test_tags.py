"""Tagging and untagging, and which tags are left afterwards"""
from .test_import import LibraryTest
import xlibris.command as cmd
import xlibris.xlibris_store as xlstore

JELLINEK = '10.1038/nature09828'
SHARED_ISSUE = '10.1038/nature09839'
OTHER_ISSUE = '10.1038/nature12037'


class TagTests(LibraryTest):
    def setUp(self):
        LibraryTest.setUp(self)
        self.filenames = self.import_dois([JELLINEK, SHARED_ISSUE, OTHER_ISSUE])
        self.store = self.settings.store

    def file(self, doi):
        return self.filenames[doi]

    def tags(self):
        return sorted(t.name for t in self.store.get_all_tag())

    def tags_of(self, doi):
        article = self.store.get_article_by_filename(self.file(doi))
        return sorted(t.name for t in article.tags)

    def make_empty_tag(self, name):
        # As mkdir in the mounted tag folder does
        self.store.store_tag(xlstore.Tag(name))

    def test_an_empty_tag_outlives_other_untagging(self):
        self.make_empty_tag('to read')
        cmd.tag([self.file(JELLINEK)], ['volcanoes'])
        cmd.untag([self.file(JELLINEK)], ['volcanoes'])
        self.assertEqual(self.tags(), ['to read'])

    def test_an_empty_tag_outlives_removing_an_article(self):
        self.make_empty_tag('to read')
        cmd.tag([self.file(JELLINEK)], ['volcanoes'])
        cmd.remove([self.file(JELLINEK)])
        self.assertEqual(self.tags(), ['to read'])

    def test_a_tag_still_in_use_is_kept(self):
        cmd.tag([self.file(JELLINEK), self.file(OTHER_ISSUE)], ['volcanoes'])
        cmd.untag([self.file(JELLINEK)], ['volcanoes'])
        self.assertEqual(self.tags(), ['volcanoes'])
        self.assertEqual(self.tags_of(OTHER_ISSUE), ['volcanoes'])

    def test_a_misspelled_tag_removes_nothing(self):
        cmd.tag([self.file(JELLINEK)], ['volcanoes', 'mantle'])
        cmd.untag([self.file(JELLINEK)], ['volcanos'])
        self.assertEqual(self.tags_of(JELLINEK), ['mantle', 'volcanoes'])
        self.assertIn('There is no tag volcanos', cmd._interaction.out.getvalue())

    def test_a_misspelled_tag_beside_a_real_one(self):
        cmd.tag([self.file(JELLINEK)], ['volcanoes', 'mantle'])
        cmd.untag([self.file(JELLINEK)], ['volcanos', 'mantle'])
        self.assertEqual(self.tags_of(JELLINEK), ['volcanoes'])

    def test_no_tag_named_removes_each_files_own_tags(self):
        cmd.tag([self.file(JELLINEK)], ['volcanoes'])
        cmd.tag([self.file(SHARED_ISSUE)], ['droughts'])
        cmd.tag([self.file(OTHER_ISSUE)], ['volcanoes', 'kept'])
        cmd.untag([self.file(JELLINEK), self.file(SHARED_ISSUE)])
        self.assertEqual(self.tags_of(JELLINEK), [])
        self.assertEqual(self.tags_of(SHARED_ISSUE), [])
        self.assertEqual(self.tags_of(OTHER_ISSUE), ['kept', 'volcanoes'])
        self.assertEqual(self.tags(), ['kept', 'volcanoes'])

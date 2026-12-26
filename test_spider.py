import unittest
import voisona_spider as v


class MirrorTest(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(v.kind(v.ROOT + "/song/pc"), "page")
        self.assertEqual(v.kind(v.SITE + "/" + "a"*32), "page")
        for path in ["/en", "/api/test", "/ja/../outside", ".example/ja"]:
            self.assertIsNone(v.kind(v.SITE + path))

    def test_relative_links(self):
        page = v.ROOT + "/talk/pc"
        self.assertEqual(v.resolve(page, "#block-abcd"), (page, "abcd"))
        self.assertEqual(v.relative(v.paths(page)[1], v.paths(v.ROOT)[1]), "../../ja.md")

    def test_languages(self):
        tag = v.BeautifulSoup("<a>English</a>", "lxml").a
        self.assertFalse(v.localized(tag, v.SITE + "/" + "a"*32))

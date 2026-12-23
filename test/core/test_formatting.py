import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src import formatting


class FormattingTests(unittest.TestCase):
    def test_normalize_format_values(self):
        self.assertEqual(formatting.normalize_format(None), "plain")
        self.assertEqual(formatting.normalize_format(""), "plain")
        self.assertEqual(formatting.normalize_format(" Plain "), "plain")
        self.assertEqual(formatting.normalize_format("MARKDOWN"), "markdown")
        self.assertEqual(formatting.normalize_format("html"), "html")
        for bad in ("rtf", 1, [], "plain,html"):
            with self.subTest(bad=bad):
                with self.assertRaises(formatting.FormatError):
                    formatting.normalize_format(bad)

    def test_supports_format_parses_capabilities(self):
        self.assertTrue(formatting.supports_format("plain,markdown,html", "markdown"))
        self.assertFalse(formatting.supports_format("plain", "html"))
        self.assertFalse(formatting.supports_format(None, "plain"))

    def test_plain_mail_bodies_escape_html(self):
        plain, html_text = formatting.render_mail_bodies("<b>hello</b>\nworld", "plain")
        self.assertEqual(plain, "<b>hello</b>\nworld")
        self.assertIn("&lt;b&gt;hello&lt;/b&gt;", html_text)
        self.assertNotIn("<b>hello</b>", html_text)
        self.assertIn("<!DOCTYPE html>", html_text)

    def test_markdown_mail_bodies_render_common_markup(self):
        plain, html_text = formatting.render_mail_bodies(
            "# Title\n\n"
            "**bold** and *italic* and `code` and [link](https://example.com).\n\n"
            "- one\n- two\n\n"
            "| A | B |\n| --- | ---: |\n| 1 | 2 |\n\n"
            "> quote\n\n"
            "```py\nprint(1)\n```\n"
            "<script>bad()</script>",
            "markdown",
        )
        self.assertIn("# Title", plain)
        self.assertIn("<h1>Title</h1>", html_text)
        self.assertIn("<strong>bold</strong>", html_text)
        self.assertIn("<em>italic</em>", html_text)
        self.assertIn("<code>code</code>", html_text)
        self.assertIn('<a href="https://example.com">link</a>', html_text)
        self.assertIn("<li>one</li>", html_text)
        self.assertIn("<td>1</td>", html_text)
        self.assertIn("<blockquote>", html_text)
        self.assertIn("<pre><code", html_text)
        self.assertIn("print(1)", html_text)
        self.assertIn("&lt;script&gt;bad()&lt;/script&gt;", html_text)
        self.assertNotIn("<script>", html_text)

    def test_html_mail_bodies_strip_tags_for_plain(self):
        plain, html_text = formatting.render_mail_bodies(
            "<h2>Hello</h2><p>World &amp; all</p><script>bad()</script>", "html"
        )
        self.assertIn("<h2>Hello</h2><p>World &amp; all</p>", html_text)
        self.assertIn("<!DOCTYPE html>", html_text)
        self.assertIn("Hello", plain)
        self.assertIn("World & all", plain)
        self.assertNotIn("<h2>", plain)
        self.assertNotIn("bad()", plain)

    def test_full_html_document_is_preserved(self):
        document = "<!doctype html><html><body><p>Hi</p></body></html>"
        _, html_text = formatting.render_mail_bodies(document, "html")
        self.assertEqual(html_text, document)


if __name__ == "__main__":
    unittest.main()

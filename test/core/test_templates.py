import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from src.templates import (
    Template,
    TemplateError,
    list_templates,
    load_template,
    render,
)


def _write_template(root: Path, filename: str, payload) -> Path:
    target = root / "templates" / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, str):
        target.write_text(payload, encoding="utf-8")
    else:
        target.write_text(json.dumps(payload), encoding="utf-8")
    return target


class TemplateTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


class LoadTemplateTest(TemplateTestBase):
    def test_load_valid_template(self):
        path = _write_template(
            self.root,
            "release.json",
            {"subject": "Release {{ version }}", "text": "Hello {{ name }}"},
        )
        template = load_template(self.root, "release")
        self.assertIsInstance(template, Template)
        self.assertEqual(template.id, "release")
        self.assertEqual(template.subject, "Release {{ version }}")
        self.assertEqual(template.text, "Hello {{ name }}")
        self.assertEqual(template.subject, "Release {{ version }}")
        self.assertTrue(path.exists())

    def test_empty_subject_and_text_allowed(self):
        _write_template(self.root, "empty.json", {"subject": "", "text": ""})
        template = load_template(self.root, "empty")
        self.assertEqual(template.subject, "")
        self.assertEqual(template.text, "")
        self.assertEqual(template.url, "")

    def test_optional_fields_default_to_empty_strings(self):
        _write_template(self.root, "only-text.json", {"text": "Hello"})
        only_text = load_template(self.root, "only-text")
        self.assertEqual(only_text.subject, "")
        self.assertEqual(only_text.text, "Hello")
        self.assertEqual(only_text.url, "")
        self.assertEqual(only_text, Template(id="only-text", subject="", text="Hello"))

        _write_template(self.root, "only-subject.json", {"subject": "Subject"})
        only_subject = load_template(self.root, "only-subject")
        self.assertEqual(only_subject.subject, "Subject")
        self.assertEqual(only_subject.text, "")
        self.assertEqual(only_subject.url, "")

        _write_template(self.root, "only-url.json", {"url": "https://example.com"})
        only_url = load_template(self.root, "only-url")
        self.assertEqual(only_url.subject, "")
        self.assertEqual(only_url.text, "")
        self.assertEqual(only_url.url, "https://example.com")

        _write_template(self.root, "no-fields.json", {})
        empty = load_template(self.root, "no-fields")
        self.assertEqual(empty, Template(id="no-fields", subject="", text="", url=""))

    def test_url_loaded_and_rendered(self):
        _write_template(
            self.root,
            "link.json",
            {
                "subject": "Read {{ name }}",
                "text": "Details inside",
                "url": "https://example.com/{{ id }}",
            },
        )
        template = load_template(self.root, "link")
        self.assertEqual(template.url, "https://example.com/{{ id }}")
        self.assertEqual(render(template.url, {"id": "owner"}), "https://example.com/owner")

    def test_format_loaded_and_validated(self):
        _write_template(
            self.root,
            "rich.json",
            {"text": "**Hi**", "format": "Markdown"},
        )
        template = load_template(self.root, "rich")
        self.assertEqual(template.format, "markdown")
        _write_template(self.root, "bad-format.json", {"text": "x", "format": "rtf"})
        with self.assertRaises(TemplateError) as ctx:
            load_template(self.root, "bad-format")
        self.assertIn("format", str(ctx.exception))

    def test_missing_template_names_path(self):
        path = self.root / "templates" / "missing.json"
        with self.assertRaises(TemplateError) as ctx:
            load_template(self.root, "missing")
        self.assertIn(str(path), str(ctx.exception))

    def test_invalid_template_id_rejected(self):
        for bad in ("", "Release", "../config", "a/b", "-bad", "a b"):
            with self.subTest(bad=bad):
                with self.assertRaises(TemplateError):
                    load_template(self.root, bad)

    def test_malformed_json_reports_path_and_position(self):
        path = _write_template(self.root, "broken.json", "{bad")
        with self.assertRaises(TemplateError) as ctx:
            load_template(self.root, "broken")
        message = str(ctx.exception)
        self.assertIn(str(path), message)
        self.assertIn("line", message)
        self.assertIn("column", message)

    def test_invalid_field_shapes_rejected(self):
        cases = [
            ([], "object"),
            ({"subject": 1, "text": "t"}, "subject"),
            ({"subject": "s", "text": ["t"]}, "text"),
            ({"subject": None, "text": "t"}, "subject"),
            ({"subject": "s", "text": "t", "url": 5}, "url"),
            ({"subject": "s", "text": "t", "url": None}, "url"),
            ({"subject": "s", "text": "t", "url": []}, "url"),
        ]
        for payload, fragment in cases:
            with self.subTest(payload=payload):
                path = _write_template(self.root, "bad.json", payload)
                with self.assertRaises(TemplateError) as ctx:
                    load_template(self.root, "bad")
                message = str(ctx.exception)
                self.assertIn(str(path), message)
                self.assertIn(fragment, message)
                path.unlink()

    def test_unreadable_template_is_error(self):
        target = self.root / "templates" / "folder.json"
        target.mkdir(parents=True)
        with self.assertRaises(TemplateError) as ctx:
            load_template(self.root, "folder")
        self.assertIn(str(target), str(ctx.exception))

    def test_extra_fields_are_ignored(self):
        _write_template(
            self.root,
            "extra.json",
            {"subject": "s", "text": "t", "note": "ignored"},
        )
        template = load_template(self.root, "extra")
        self.assertEqual(template, Template(id="extra", subject="s", text="t"))


class ListTemplatesTest(TemplateTestBase):
    def test_missing_templates_directory_is_empty(self):
        self.assertEqual(list_templates(self.root), [])

    def test_lists_only_json_templates_sorted(self):
        _write_template(self.root, "zeta.json", {"subject": "z", "text": "z"})
        _write_template(self.root, "alpha.json", {"subject": "a", "text": "a"})
        (self.root / "templates" / "notes.txt").write_text("ignore", encoding="utf-8")
        (self.root / "templates" / "sub").mkdir()
        self.assertEqual(list_templates(self.root), ["alpha", "zeta"])

    def test_templates_path_must_be_directory(self):
        target = self.root / "templates"
        target.write_text("not a dir", encoding="utf-8")
        with self.assertRaises(TemplateError) as ctx:
            list_templates(self.root)
        self.assertIn(str(target), str(ctx.exception))

    def test_invalid_template_filename_rejected(self):
        path = _write_template(self.root, "Bad.json", {"subject": "s", "text": "t"})
        with self.assertRaises(TemplateError) as ctx:
            list_templates(self.root)
        self.assertIn(str(path), str(ctx.exception))

    def test_non_regular_template_json_rejected(self):
        path = self.root / "templates" / "folder.json"
        path.mkdir(parents=True)
        with self.assertRaises(TemplateError) as ctx:
            list_templates(self.root)
        self.assertIn(str(path), str(ctx.exception))


class RenderTest(unittest.TestCase):
    def test_replaces_tokens_with_and_without_spaces(self):
        text = "Hi {{ name }}, order {{order}} for {{ amount }} USD"
        result = render(text, {"name": "Alice", "order": 7, "amount": 12.5})
        self.assertEqual(result, "Hi Alice, order 7 for 12.5 USD")

    def test_repeats_token_and_stringifies_values(self):
        text = "{{a}} {{ a }} {{b}} {{c}}"
        result = render(text, {"a": 1, "b": True, "c": None})
        self.assertEqual(result, "1 1 True None")

    def test_extra_variables_are_ignored(self):
        self.assertEqual(render("Hello {{ name }}", {"name": "A", "extra": "B"}), "Hello A")

    def test_missing_variable_names_token(self):
        with self.assertRaises(TemplateError) as ctx:
            render("Hello {{ missing }}", {"name": "A"})
        self.assertIn("missing", str(ctx.exception))

    def test_empty_token_is_unknown(self):
        with self.assertRaises(TemplateError):
            render("Hello {{ }}", {})

    def test_no_tokens_returns_same_text(self):
        self.assertEqual(render("plain {single} text", {}), "plain {single} text")

    def test_triple_braces_replace_inner_token(self):
        self.assertEqual(render("{{{ name }}}", {"name": "Alice"}), "{Alice}")

    def test_unclosed_braces_are_literal(self):
        self.assertEqual(render("Hi {{ name", {"name": "Alice"}), "Hi {{ name")

    def test_nested_outer_token_is_not_expanded(self):
        self.assertEqual(
            render("{{ outer {{ inner }} }}", {"inner": "X"}),
            "{{ outer X }}",
        )

    def test_replacement_values_are_not_reprocessed(self):
        result = render("{{ a }} {{ b }}", {"a": "{{ b }}", "b": "X"})
        self.assertEqual(result, "{{ b }} X")

    def test_nested_missing_token_raises(self):
        with self.assertRaises(TemplateError) as ctx:
            render("{{ outer {{ missing }} }}", {})
        self.assertIn("missing", str(ctx.exception))

    def test_non_string_text_rejected(self):
        with self.assertRaises(TemplateError):
            render(None, {})


if __name__ == "__main__":
    unittest.main()

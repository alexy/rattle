#!/usr/bin/env python3
"""Tests for the presentation and stock-compiler stages of the Lean bridge."""
import json
from pathlib import Path
import tempfile
import time
import unittest

import kernel_pair
import lean_strings as ls
import quote_project as project


def words(xs, tail="List-nil-con"):
    return "".join("(List-cons-con " + ls.constructors(x) + " " for x in xs) + tail + ")" * len(xs)


class TextTests(unittest.TestCase):
    def test_exact_scalars(self):
        pointed = "אַהֲרֹן"
        self.assertEqual(list(map(ord, pointed)), [1488, 1463, 1492, 1458, 1512, 1465, 1503])
        values = ["", pointed, "Ἀαρών", "e\u0301", "é", 'quote "\t\r\n\\\0', "🛶",
                  "\u200fאב\u200d\u2067", "s1 in s2", "--", "{- -}", "[]", "a ∷ b"]
        for v in values:
            with self.subTest(v=v):
                human = ls.fold(ls.constructors(v))
                self.assertEqual(human, ls.quote(v))
                self.assertEqual(ls.read_quote(human, 0), (v, len(human)))
                code, used = ls.stock(human)
                self.assertEqual(used, {"strLit"})
                self.assertEqual(code, "(strLit " + ls.stock_quote(v) + ")")
                self.assertEqual(ls.read_quote(code, 8), (v, len(code) - 1))
                self.assertNotRegex(code, "[\u0590-\u05ff\u200d\u200f\u2067]")
        self.assertNotEqual(ls.quote("é"), ls.quote("e\u0301"))
        self.assertEqual(ls.stock_quote("א"), r'"\u{5d0}"')

    def test_bad_literals(self):
        for s in (r'"\u{d800}"', r'"\u{110000}"', r'"\u{}"', r'"\x81"', r'"\q"', '"x',
                  '"\n"', '"\u202e"', 'charLit "ab"', '[ "x", ]', '[ "x" "y" ]', '{- "literal" {- -}'):
            with self.subTest(s=s), self.assertRaises(ValueError):
                ls.stock(s)
        for n in ("55296", "1114112", "1" * 5000):
            term = f"String-of_list (List-cons-con (Char-of_nat {n}) List-nil-con)"
            self.assertEqual(ls.fold(term), term)

    def test_list_and_shared_tail(self):
        source = words(["the", "יָם", "sea"])
        self.assertEqual(ls.fold(source), '[ "the", "יָם", "sea" ]')
        compiled, used = ls.stock(ls.fold(source))
        self.assertEqual(used, {"[]", "◌∷◌"})
        self.assertEqual(compiled, r'[ "the", "\u{5d9}\u{5b8}\u{5dd}", "sea" ]')
        head = ls.fold(words(["this", "day"], "s30"))
        self.assertEqual(head, '("this" ∷ "day" ∷ s30)')
        self.assertEqual(ls.stock(head), (head, {"◌∷◌"}))
        long = ls.fold(words(["a" * 55, "b" * 55, "c" * 55]))
        self.assertIn("\n", long)
        self.assertEqual(ls.stock(long)[0], long)
        self.assertEqual(ls.stock("[]"), ("[]", {"[]"}))

    def test_dynamic(self):
        self.assertEqual(ls.fold("String-of_list xs"), "String-of_list xs")
        self.assertEqual(ls.fold("Char-of_nat n"), "Char-of_nat n")
        t = "String-of_list (List-cons-con (Char-of_nat 65) xs)"
        self.assertEqual(ls.fold(t), 'String-of_list (List-cons-con (charLit "A") xs)')
        self.assertEqual(ls.fold("Other-Char-of_nat 65"), "Other-Char-of_nat 65")
        self.assertEqual(ls.fold("List-cons-con (Char-of_nat 65) List-nil-con"), 'charList "A"')
        self.assertEqual(ls.fold("String-of_list List-nil-con"), '""')

    def test_wrapped_character(self):
        # A long spelling comparison in the Exodus material wraps here.
        text = ("from ml.Init.Prelude use Char, Char-of_nat\n\n"
                "initial : Char\ninitial = Char-of_nat\n    1505\n")
        compiled, readable, counts = project.layout(text)
        self.assertEqual(counts["characters"], 1)
        self.assertNotIn("Char-of_nat", readable)
        self.assertIn('initial = charLit "ס"', readable)
        self.assertIn(r'initial = charLit "\u{5e1}"', compiled)

    def test_inferred_scalar_aliases(self):
        # YomaPlantWord mixes explicit and inferred types for the same word.
        t = ("value =\n  let s1 : Char = Char-of_nat 1490 in\n"
             "  let s2 = Char-of_nat 1512 in\n  let s3 = Char-of_nat\n    1497 in\n"
             "  String-of_list (List-cons-con s1 (List-cons-con s2 (List-cons-con s1"
             " (List-cons-con s3 (List-cons-con s2 List-nil-con)))))")
        self.assertEqual(ls.fold(t), 'value =\n  "גרגיר"')
        self.assertEqual(ls.stock(ls.fold(t))[0],
                         'value =\n' r'  (strLit "\u{5d2}\u{5e8}\u{5d2}\u{5d9}\u{5e8}")')

    def test_inferred_scalar_shadow_and_dynamic_value(self):
        body = "(String-of_list (List-cons-con s1 List-nil-con))"
        source = "test =\n  let s1 = Char-of_nat 1488 in\n  f (λ s1. " + body + ") " + body
        self.assertEqual(ls.fold(source), 'test =\n  f (λ s1. ' + body + ') "א"')
        dynamic = "test n =\n  let s1 = Char-of_nat n in\n  " + body
        self.assertEqual(ls.fold(dynamic), dynamic)

    def test_bound_aliases(self):
        src = ("value =\n  let s1 : Char = Char-of_nat 1488 in\n"
               "  let s2 = List {0} Char in\n"
               "  let s3 : s2 = List-cons-con s1 List-nil-con in\n"
               "  let s4 : String = String-of_list s3 in\n"
               "  let s5 = List-cons {0} {α = String} in\n"
               "  s5 s4 (s5 s4 List-nil-con)")
        self.assertEqual(ls.fold(src), 'value =\n  [ "א", "א" ]')
        dyn = src.split("  let s4")[0] + "  f s1 (String-of_list s3)"
        self.assertEqual(ls.fold(dyn), 'value =\n  let s1 : Char = charLit "א" in\n  f s1 "א"')

    def test_shadowed_alias(self):
        body = "(String-of_list (List-cons-con s1 List-nil-con))"
        src = "value =\n  let s1 : Char = Char-of_nat 65 in\n  f (λ s1. " + body + ") " + body
        self.assertEqual(ls.fold(src), 'value =\n  f (λ s1. ' + body + ') "A"')
        src = ("value =\n  f (\n    let s1 : Char = Char-of_nat 65 in\n    " + body +
               ") (\n    let s1 : Char = Char-of_nat 66 in\n    " + body + ")")
        self.assertEqual(ls.fold(src), 'value =\n  f (\n    "A") (\n    "B")')
        v = "s1 (s02) s1"
        src = "v =\n  let s1 : String = " + ls.constructors(v)[1:-1] + " in\n  f s1"
        self.assertEqual(ls.fold(src), 'v =\n  f "' + v + '"')

    def test_untouched_regions(self):
        s = '-- "x"\n{- "a" {- "b" -} "c" -}\n-- [ "x" ]\n'
        self.assertEqual(ls.stock(s), (s, set()))
        self.assertEqual(ls.fold("x = Char-of_nat 65 -- already documented"), "x = Char-of_nat 65 -- already documented")
        with self.assertRaises(ValueError):
            ls.fold("strLit = Char-of_nat 65")
        self.assertEqual(ls.fold("v = " + ls.constructors("a" * 12000)), 'v = "' + "a" * 12000 + '"')

    def test_imports_and_profiles(self):
        header = "from ml.Init.Prelude use String, String-of_list, List-nil-con, Char-of_nat\n"
        names = "from ml.Other use " + ", ".join(f"Item{i}" for i in range(90)) + "\n"
        raw = (names + header + "\nentry : String\nentry = record { key = n; english = " +
               ls.constructors("literal; greek = keep") + "; greek = " + ls.constructors("Ἀ") + " }")
        compiled, src, _ = project.layout(raw)
        self.assertNotIn("Char-of_nat", src)
        self.assertIn("from ml.Init.Prelude use String\n", src)
        self.assertIn('english = "literal; greek = keep";\n    greek = "Ἀ"', src)
        self.assertTrue(all(len(row) < 105 for row in src.splitlines()))
        self.assertEqual(project.layout(raw, src)[0], compiled)


class ProjectTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.src = self.base / "old"
        (self.src / "src/Init").mkdir(parents=True)
        self.config = {"name": "ml", "native-extensions": ["nat"], "axioms": project.AXIOMS}
        (self.src / "antt-project.json").write_text(json.dumps(self.config))
        (self.src / "src/Lib.antt").write_text("pub mod Init\npub mod Demo\n")
        (self.src / "src/Init/Prelude.antt").write_text("pub Char-of_nat : X\nabbrev pub String-of_list : Y\n")
        self.demo = self.src / "src/Demo.antt"
        self.demo.write_text("name = " + ls.constructors("אַהֲרֹן") + "\n")

    def test_edit_and_repeat(self):
        original = self.demo.read_bytes()
        out, out2 = self.base / "out", self.base / "out2"
        counts = project.convert(self.src, out)
        self.assertEqual(counts["changed"], 1)
        self.assertEqual(self.demo.read_bytes(), original)
        self.assertEqual((out / "src/LeanText.antt").read_text(), ls.LEAN_TEXT)
        human = out / "reading/src/Demo.antt.in"
        self.assertEqual(human.read_text(), 'name = "אַהֲרֹן"\n')
        human.write_text('name = "א"\n')
        project.convert(self.src, out2, out / "reading")
        self.assertIn(r'(strLit "\u{5d0}")', (out2 / "src/Demo.antt").read_text())
        self.assertEqual(json.loads((out2 / "antt-project.json").read_text())["axioms"], project.AXIOMS)
        self.assertEqual(self.demo.read_bytes(), original)

    def test_protect_original_and_fail_closed(self):
        for bad in (self.src, self.src / "tree", self.base):
            with self.assertRaises(ValueError):
                project.convert(self.src, bad)
        target = self.base / "result"
        edit = self.base / "edit"
        (edit / "src").mkdir(parents=True)
        link = edit / "src/Demo.antt.in"
        link.symlink_to(self.demo)
        with self.assertRaises(ValueError):
            project.convert(self.src, target, edit)
        link.unlink()
        link.write_text('name = "')
        with self.assertRaises(ValueError):
            project.convert(self.src, target, edit)
        self.assertFalse(target.exists())

    def test_no_literals(self):
        self.demo.write_text("name = f x\n")
        out = self.base / "out"
        project.convert(self.src, out)
        self.assertFalse((out / "src/LeanText.antt").exists())
        self.assertEqual(json.loads((out / "antt-project.json").read_text()), self.config)


class KernelTests(unittest.TestCase):
    def test_pair_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            proof = cache / "proof"
            proof.write_bytes(b"original")
            mode = proof.stat().st_mode
            def answer(kernel):
                self.assertFalse(proof.stat().st_mode & 0o222)
                time.sleep(0.03)
                return {"items": 10, "modules": 2}
            self.assertTrue(kernel_pair.pair(cache, answer, expected=10)["parallel"])
            with self.assertRaises(ValueError):
                kernel_pair.pair(cache, answer, expected=9)
            self.assertEqual(proof.stat().st_mode, mode)

    def test_omission(self):
        header = ("kernel: proved\nchecked: 12 items\n"
                  "2 modules checked; not checked: 0 files with statements alone, 0 second files with the same items;\n")
        self.assertEqual(kernel_pair.accepted(header, "proved", "passed")["items"], 12)
        for bad in (header.replace("0 files", "1 files"), header * 2, header.replace("proved", "new")):
            with self.assertRaises(ValueError):
                kernel_pair.accepted(bad, "proved", "passed")


if __name__ == "__main__":
    unittest.main()

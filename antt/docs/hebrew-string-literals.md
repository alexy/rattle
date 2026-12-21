# Proposed patch for native Hebrew string literals

Allow a reader to write the same pointed name directly in a quoted AnTT
string that they can write in Lean. This is a proposal for the surface
language. The bridge must keep emitting stock-compatible files whether
or not this patch lands.

## Reproduction

Lean 4.35 accepts the following proof by reflexivity.

```lean
example : "אַהֲרֹן" = "\u05d0\u05b7\u05d4\u05b2\u05e8\u05b9\u05df" := rfl
```

With the native string extension enabled, try these two spellings in
the same AnTT expression.

```text
"אַהֲרֹן"
"\u{5d0}\u{5b7}\u{5d4}\u{5b2}\u{5e8}\u{5b9}\u{5df}"
```

At upstream revision `3237c1496bb7566637d2bacf51c67d8c984d4e56`, the
surface lexer rejects the first spelling at U+05D0. The second spelling
works. The stored sequence is 1488, 1463, 1492, 1458, 1512, 1465, 1503.
Reversing or normalizing it would change the data.

## Scope of the change

* Start in `crates/antt-elab/src/token.rs`, in `fn text` after
  `antt_text::quoted::scan` has established the token boundaries. Allow
  visible Hebrew letters and punctuation there, with their vowel points
  and cantillation marks. Use the existing Unicode classification and a
  narrow allowlist. Keep controls, directional overrides, isolates, hidden
  formatting and unassigned code points escaped.
* Keep the existing checks for names, quoted identifiers in core text,
  comments, project files and text outside the closing quote. A global
  change to `is_forbidden` would affect all these contexts. Review the
  formatter, syntax highlighting, diagnostics and language server for
  the same distinction. Document the visual reordering risk of mixed text.
* Preserve code-point order and byte offsets. Isolate the displayed text
  from surrounding code in rich views. Keep an ASCII escape option for
  plain terminals, source reviews and export to unmodified AnTT.
* Keep the kernel rules, supported axioms, string representation and wire
  format unchanged. The existing literal decoder can supply the value.

## Acceptance tests

1. Check that the two spellings above are definitionally equal. Test final
   letters, two consecutive marks, maqaf, punctuation next to numbers,
   escaped quotes, an empty string, a Hebrew word list and mixed scripts.
   A swapped mark or changed letter must fail the equality check.
2. Exercise unterminated strings and comment delimiters inside strings.
   Reject a raw bidi override even inside quotes. Reject a Hebrew letter
   outside a literal and verify the precise diagnostic span after it.
3. Round-trip through formatting and parsing. Compare the exact scalar
   sequence with Lean. Run both stock kernels in parallel on the same
   immutable cache. Replay the escaped export with the unmodified front end.

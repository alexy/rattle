# Quoted strings in a Lean translation

Read the name on the page. To check the spelling yourself, change one letter and ask the checker again.

```antt
abbrev pub name : String
name = "אַהֲרֹן"

abbrev pub witness : List {0} String
witness = [ "the", "sea", "יָם", "ἡ θάλασσα" ]
```

These lines are from the editable input format, `.antt.in`. For the first definition the stock source contains

```antt
name = (strLit "\u{5d0}\u{5b7}\u{5d4}\u{5b2}\u{5e8}\u{5b9}\u{5df}")
```

Read the scalars in order, starting with aleph and its vowel. The seven scalars survive exactly. Turning the pointed name into the four letters `אהרן` would change its value. The [native Hebrew proposal](../../docs/hebrew-string-literals.md) explains why the generated `.antt` needs escapes.

## Start from Lean

Use the [translator](translate/README.md) and the usual [driver](run.sh). The Rust translator still emits its full drafts. The final layout step in [check.py](check.py) recognizes closed literals in ordinary `ml` projects with the translated string prelude. It writes the following files on each run.

| File under `WORK` | Purpose |
| --- | --- |
| `tree/reading/src/<module>.antt.in` | Editable UTF-8 for a changed module |
| `tree/src/<module>.antt` | Stock source, including the original modules that need no changes |
| `tree/src/LeanText.antt` | Transparent definitions shared by all the changed modules |
| `tree/antt-project.json` | Mounts, native extensions and the three original allowed axioms |
| `kernels.json` | Two kernel results, counts, cache digest and overlapping execution times |
| `statements/` and `new-kernel/` | Printed statements and kernel reports |
| `left-out.tsv` | Translations the driver could not use |

The driver regenerates `tree`. Save edits outside that directory. For the original constructor layout, run `python3 check.py --expanded WORK ANTT LEAN_NAME...` on the same drafts in a separate work directory. The `--over` and `--library` modes keep their original encodings. A translation without the required prelude also keeps its constructor layout.

## Start from a checked project

Use Python 3.11 or later. For the two-kernel check use Linux. The pinned stock build reads its own ELF build ID through `/proc/self/exe`. A system where it cannot identify itself can still run the front end, but it leaves no cache for the kernels. Put the matching stock `antt` and `antt-core` on `PATH`. The original `ml` project must have its `src/` and `antt-project.json` together, with the original native `nat` extension and library mounts valid on this machine. The commands below run from `antt/mathlib/tools`. Choose fresh output directories.

```sh
python3 -B quote_project.py /tmp/original /tmp/quoted --check -j 4
cp -R /tmp/quoted/reading /tmp/edits
# Edit a .antt.in file under /tmp/edits/src
python3 -B quote_project.py /tmp/original /tmp/revised \
  --edits /tmp/edits --check -j 4
```

A successful edit produces a **new** proof project. Compare the statement with the original. Even a passing check can concern a different claim if you changed both the statement and its proof. Leave the archived project and its receipts intact. Use `--stock-only` to omit the extra input files. When preparing a large collection, process each distinct source digest once, including alternate versions of the same path. Assemble each batch from its own manifest. A cached source file does not replace checking the assembled library.

## What the bridge does

Lean strings in this translation use the translated `String` record. AnTT's native text has a different type. `strLit` reads a native string, `charList` turns its scalars into a translated list of characters and `charLit` applies the translated character constructor to the scalar number. The definitions appear in [lean_strings.py](lean_strings.py). Stock AnTT can unfold them all the way to the original constructors. They introduce no axioms or holes. A project that uses them enables the stock `nat`, `char` and `string` extensions. The new `LeanText` module contributes six checked items.

A list with a known end prints as `[ "one", "two" ]`. A prefix whose tail is shared prints as `("one" ∷ "two" ∷ s3)`. The variable still refers to the same tail. Computed characters and unknown lists keep their computations. The formatter tracks local binding scopes, removes a generated helper only when no use survives and wraps long lists between words. The input format accepts quoted strings, `[]` for an empty list of strings, explicit `charLit "A"` and `charList "abc"`. Use escaped forms for controls. No normalization or bidirectional reordering takes place.

Apply the converter to generated Lean bridge sources only. A handwritten AnTT file may already use native strings, other constructors or unrelated notation. The converter deliberately leaves unrecognized patterns intact and rejects conflicting helper names. The compiler checks every emitted module.

## Why the number of checked items can change

Do not assume that the total will rise by six. For example, the Leviticus entries in a large Bible citation directory went from 607 numbered definitions to 532 after quoting. Both versions still define `citations_lev`. The [elaborator rule F5](../../docs/elaborator/s5-metavariables.md#59-the-comparison-and-the-spelling-of-a-solution) describes how AnTT names a shared part of a large term `f.@k`. A different spelling can change how many such definitions AnTT needs.

Check each version on a fresh cache. Require the two kernels to agree on the total for that version and reject any omission. To account for a difference between versions, compare the module inventories, item names, kinds and statement axioms. Count the numbered definitions under each owner separately. Check the statements and their proofs as well. Equal counts alone cannot tell you whether the printed words still occur in the same order.

## Verify the result

Run `python3 -B test_lean_strings.py` for the fast tests, including shadowed names, mixed scripts, malformed escapes, long strings, dynamic tails and rejected omissions. On Linux with the matching `lean`, `lean-dump`, `lean-to-antt`, `antt` and `antt-core` on `PATH`, set `TR_OV` to the corresponding `overrides.dump` and run [test_quoted.sh](test_quoted.sh). The test checks the original project, the generated one, a rebuild from the editable inputs and a deliberately wrong letter. For a real proof try [ReadingDemo.lean](translate/ReadingDemo.lean) with the Lean toolchain used by the bridge. Check `ReadingDemo.words`, `ReadingDemo.sameName`, `ReadingDemo.empty` and `ReadingDemo.mixed` together. Change only the first aleph to a bet in the editable definition. `sameName` must then fail. Restore the letter and the proof must pass again.

The driver elaborates once and runs the stock `new` and `proved` kernels concurrently against the same read-only cache. It checks the reports for omissions, equal item and module counts and actual overlap. It also checks the cache digest before and after the run. The proved kernel prints the selected statements for the original axiom and statement checks. `JOBS` sets the front-end worker count and `KERNEL_JOBS` sets threads per kernel, defaulting to half of `JOBS` with a minimum of one. Use `SERIAL_KERNELS_REASON` only when the pair cannot fit. The driver records the reason.

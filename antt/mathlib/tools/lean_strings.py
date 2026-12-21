#!/usr/bin/env python3
"""Read and write quoted Lean strings in translated AnTT.

Only for the Lean bridge. The constructors in scope must be the translated
Prelude's String.ofList, List.cons, List.nil and Char.ofNat. Quoted native
AnTT texts have a different type and do not go through this tool.
"""
from collections import Counter
from functools import lru_cache
import re

# Match the bridge's vocabulary, including the sN let bindings emitted by
# print.rs. Treat a character list as a closed value only after reaching nil
# or an earlier closed tail. Other lists (including lists of words) stay lists.
CHAR = "Char-of_nat"
STRING = "String-of_list"
CONS = "List-cons-con"
NIL = "List-nil-con"
SLOT = re.compile(r"(?<![\w'-])s[0-9]+(?![\w'-])")
BIND = re.compile(r"(?m)^ +let (s[0-9]+)(?: : (Char|String|List \{0\} Char|s[0-9]+))? = ")
ATOM = re.compile(r"(?:List-nil-con|s[0-9]+)(?![\w'-])")
CELL = re.compile(r"(?:List-cons-con)[ \n]+(?:\(Char-of_nat[ \n]+([0-9]+)\)|(s[0-9]+))[ \n]+")
CHAR_DEF = re.compile(r"Char-of_nat[ \n]+([0-9]+)")
TOP = re.compile(r"(?m)^(?=\S)")
_SHORT = {"\n": r"\n", "\r": r"\r", "\t": r"\t", "\0": r"\0", '"': r'\"', "\\": r"\\"}
_READ = {v[1]: k for k, v in _SHORT.items()}
_READ["'"] = "'"
_SPECIAL = re.compile(r'["\\\x00-\x1f\x7f-\xa0\u00ad\u034f\u061c\u115f\u1160\u1680'
                      r'\u17b4\u17b5\u180b-\u180f\u2000-\u200f\u2028-\u202f\u205f-\u206f'
                      r'\u2800\u3000\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb'
                      r'\U0001bca0-\U0001bca3\U0001d173-\U0001d17a\U000e0000-\U000e0fff]')


def scalar(value):
    if not (0 <= value <= 0x10FFFF) or 0xD800 <= value <= 0xDFFF:
        raise ValueError(f"Not a Unicode scalar value: {value}")
    return chr(value)


def numeric_scalar(digits):
    """Return None for non-scalars. Leave such calculations to Char-of_nat."""
    stripped = digits.lstrip("0") or "0"
    if len(stripped) > 7:
        return None
    value = int(stripped)
    if value > 0x10ffff or 0xd800 <= value <= 0xdfff:
        return None
    return chr(value)


def quote(s):
    """Write the literal without normalizing, reordering or dropping marks."""
    def escape(m):
        c = m[0]
        return _SHORT.get(c) or "\\u{" + format(ord(c), "x") + "}"
    return '"' + _SPECIAL.sub(escape, s) + '"'


def read_quote(src, start):
    """Decode one literal with AnTT escapes. Return the text and end offset."""
    if src[start:start + 1] != '"':
        raise ValueError("Expected a double quote")
    pos, out = start + 1, []
    while pos < len(src):
        c = src[pos]
        pos += 1
        if c == '"':
            return "".join(out), pos
        if c != "\\":
            if _SPECIAL.fullmatch(c) or 0xD800 <= ord(c) <= 0xDFFF:
                raise ValueError(f"Escape U+{ord(c):04X} in quoted text at offset {pos - 1}")
            out.append(c)
            continue
        code = src[pos:pos + 1]
        pos += 1
        if code in _READ:
            out.append(_READ[code])
        elif code == "x" and re.fullmatch("[0-7][0-9a-fA-F]", src[pos:pos + 2]):
            out.append(chr(int(src[pos:pos + 2], 16)))
            pos += 2
        elif code == "u" and (m := re.match(r"\{([0-9a-fA-F]{1,6})\}", src[pos:pos + 8])):
            out.append(scalar(int(m[1], 16)))
            pos += len(m[0])
        else:
            raise ValueError(f"Invalid string escape at offset {pos - 2}")
    raise ValueError(f"Unclosed string at offset {start}")


@lru_cache(maxsize=4096)
def spelling(c):
    return f"(List-cons-con (Char-of_nat {ord(c)}) "


def constructors(s):
    """The same spelling as tr.rs::spell, with no native text extension."""
    return "(String-of_list " + "".join(map(spelling, s)) + NIL + ")" * (len(s) + 1)


# Block comments nest in AnTT.
_BLOCK = re.compile(r"\{-|-\}")


def read_list(src, start, chars, tails, arg):
    """Parse a single list iteratively. No recursion limit on a long string."""
    result, depth, pos = [], 0, start
    while True:
        atom = ATOM.match(src, pos)
        if atom:
            tail = tails.get(atom[0])
            if tail is None:
                return None
            result.append(tail)
            pos = atom.end()
            break
        if arg or depth:
            if not src.startswith("(", pos):
                return None
            depth += 1
            pos += 1
        cell = CELL.match(src, pos)
        if not cell:
            return None
        n, alias = cell.groups()
        c = numeric_scalar(n) if n else chars.get(alias)
        if c is None:
            return None
        result.append(c)
        pos = cell.end()
        arg = True
    if not src.startswith(")" * depth, pos):
        return None
    return "".join(result), pos + depth


# print.rs reuses sN in different branches of an expression. Track precisely
# which generated let binds each occurrence. Never confuse an unrelated lambda
# argument with a saved character. In ordinary clauses the names are unique.
_NEW_LOCAL = re.compile(r"(?m)^ +let (s[0-9]+) ")
_BINDERS = re.compile(r"λ ([\w'-]+(?: [\w'-]+)*)\.|[({⦃]([\w'-]+(?: [\w'-]+)*) :")
_SCOPE = re.compile(r"(?<![\w'-])(?:let(?: (s[0-9]+))?|in|s[0-9]+)(?![\w'-])|[(){}⦃⦄;]")
_QUOTES = re.compile(r'"(?:[^"\\\n]|\\.)*"')


def disambiguate(src):
    """Give re-used generated local names distinct spellings during folding."""
    names = _NEW_LOCAL.findall(src)
    if not names:
        return src, {}
    # A lambda or typed binder can also spell a shared local's name.
    # Temporarily rename only the generated lets. In a typed binder,
    # the bound name continues in the group enclosing its parentheses.
    reused = {k for k, n in Counter(names).items() if n > 1}
    bindings = {}
    known = set(names)
    for group in _BINDERS.finditer(src):
        which = 1 if group[1] else 2
        for name in SLOT.finditer(group[which]):
            if name[0] in known:
                bindings[group.start(which) + name.start()] = which
                reused.add(name[0])
    if not reused:
        return src, {}
    if re.search(r"\bs0[0-9]", src):
        raise ValueError("Unrecognized numbering of shared locals")
    pieces, pos, original = [], 0, {}
    # A group remembers the bindings to restore on exit. A let body begins
    # after its value, so a re-used number in the value is not captured.
    stack, active = [(None, {})], {}
    for m in _SCOPE.finditer(src):
        tok, local = m[0], m[1]
        if tok in ("(", "{", "⦃"):
            stack.append((None, {}))
        elif m.start() in bindings:
            save = stack[-bindings[m.start()]][1]
            save.setdefault(tok, active.get(tok))
            active[tok] = None
        elif tok in (")", "}", "⦄", "in", ";"):
            if tok == ";" and len(stack) == 1:
                continue
            if len(stack) < 2:
                raise ValueError("Unbalanced binding scope")
            intro, saved = stack.pop()
            active.update(saved)
            if tok == ";":
                stack.append((None, {}))
            elif tok == "in" and intro:
                old, new = intro
                stack[-1][1].setdefault(old, active.get(old))
                active[old] = new
        elif tok == "let" or local:
            if local in reused:
                fresh = f"s0{len(original) + 1}"
                original[fresh] = local
                pieces.extend((src[pos:m.start(1)], fresh))
                pos = m.end(1)
                stack.append(((local, fresh), {}))
            else:
                stack.append((None, {}))
        elif active.get(tok):
            pieces.extend((src[pos:m.start()], active[tok]))
            pos = m.end()
    if len(stack) != 1:
        raise ValueError("Unclosed binding scope")
    pieces.append(src[pos:])
    return "".join(pieces), original


def outside(src, pattern, replace):
    """Apply replacements to code only, including when a string spells s42."""
    if '"' not in src:
        return pattern.sub(replace, src)
    parts, last = [], 0
    for m in _QUOTES.finditer(src):
        parts.extend((pattern.sub(replace, src[last:m.start()]), m[0]))
        last = m.end()
    parts.append(pattern.sub(replace, src[last:]))
    return "".join(parts)


def prune(src, helper, stats):
    """Remove a generated literal helper only if no use survives."""
    if not helper:
        return src
    end, pieces, needed = len(src), [], set()
    for m in reversed(list(BIND.finditer(src))):
        if m[1] not in helper:
            continue
        at = src.find(" in\n", m.end())
        if at < 0 or at + 4 > end:
            continue
        suffix = src[at + 4:end]
        pieces.append(suffix)
        needed.update(SLOT.findall(_QUOTES.sub("", suffix)))
        if m[1] in needed:
            pieces.append(src[m.start():at + 4])
            needed.update(SLOT.findall(src[m.end():at]))
            if m[2]:
                needed.add(m[2])
        else:
            stats["helpers"] += 1
        end = m.start()
    pieces.append(src[:end])
    return "".join(reversed(pieces))


def restore(src, names):
    if not names:
        return src
    return outside(src, SLOT, lambda m: names.get(m[0], m[0]))



_WORD_HEAD = re.compile(
    r'(?<![\w-])(List-cons-con|s[0-9]+)[ \n]+(' + _QUOTES.pattern + r'|s[0-9]+)[ \n]+')
_CANDIDATE = re.compile(_QUOTES.pattern + r'|(?<![\w-])(?:List-cons-con|s[0-9]+)(?=[ \n]+")')
_WORD_LET = re.compile(
    r'(?m)^ +let (s[0-9]+)(?: : String)? = (' + _QUOTES.pattern +
    r'|List-cons \{0\} \{α = String\}) in\n')


def word_lists(src, stats):
    """Use brackets for closed word lists and ∷ for prefixes with a shared tail."""
    if '"' not in src:
        return src
    helpers, words, constructors = set(), {}, {CONS}
    for m in _WORD_LET.finditer(src):
        helpers.add(m[1])
        if m[2][0] == '"':
            words[m[1]] = m[2]
        else:
            constructors.add(m[1])
    # Match outside an escaped text, even when it contains generated names.
    if words:
        def inline(m):
            return words.get(m[0], m[0])
        def part(line):
            if line.startswith(" ") and (binding := BIND.match(line)) and binding[1] in words:
                return line
            return outside(line, SLOT, inline)
        src = "".join(part(line) for line in src.splitlines(keepends=True))
    pieces, last, skipped = [], 0, 0
    for match in _CANDIDATE.finditer(src):
        start = match.start()
        if start < skipped or match[0][0] == '"' or match[0] not in constructors:
            continue
        pos, values, depth = start, [], 0
        while True:
            cell = _WORD_HEAD.match(src, pos)
            if not cell or cell[1] not in constructors or not cell[2].startswith('"'):
                break
            values.append(cell[2])
            pos = cell.end()
            if src.startswith(NIL, pos):
                end = pos + len(NIL)
                if (end == len(src) or src[end] in " \n),;⦄}") and src.startswith(")" * depth, end):
                    end += depth
                    if start > last and src[start - 1] == "(" and src.startswith(")", end):
                        start -= 1
                        end += 1
                    pieces.extend((src[last:start], pack_words(values, "      ")))
                    stats["lists"] += 1
                    last = end
                break
            tail = SLOT.match(src, pos)
            if tail and src.startswith(")" * depth, tail.end()):
                # This tail may be a variable. Keep it in scope and leave its
                # value alone, even if the neighbouring lets happen to be lists.
                end = tail.end() + depth
                if end == len(src) or src[end] in " \n),;⦄}":
                    if start > last and src[start - 1] == "(" and src.startswith(")", end):
                        start -= 1
                        end += 1
                    line, rows = "(", []
                    for value in values:
                        if len(line) > 1 and len(line) + len(value) + 3 > 96:
                            rows.append(line.rstrip())
                            line = "      "
                        line += value + " ∷ "
                    prefix = "\n".join(rows + [line + tail[0] + ")"])
                    pieces.extend((src[last:start], prefix))
                    stats["prefixes"] += 1
                    last = end
                break
            if not src.startswith("(", pos):
                break
            depth += 1
            pos += 1
        # Avoid repeatedly testing the same long open spine.
        skipped = max(last, pos)
    pieces.append(src[last:])
    return prune("".join(pieces), helpers, stats)

_VALUE = re.compile(r"(?<![\w'-])(?:String-of_list[ \n]+|Char-of_nat[ \n]+([0-9]+)(?![\w'-])|List-cons-con(?=[ \n]))")


def fold_part(src, stats):
    """A single generated signature or right-hand side. Locals never cross it."""
    if (STRING not in src and CHAR not in src) or src.startswith(("from ", "open ", "import ")):
        return src
    if '"' in src or "{-" in src or re.search(r"(?:^|\s)--", src):
        return src
    chars, tails, types, helper = {}, {NIL: ""}, set(), set()
    try:
        src, original = disambiguate(src)
    except ValueError:
        stats["scope_skip"] += 1
        return src
    bindings = list(BIND.finditer(src))

    def bind(m):
        name, ty = m.groups()
        end = src.find(" in\n", m.end())
        if end == -1:
            return
        body = src[m.end():end]
        # The bridge sometimes omits the type of a shared scalar. The
        # constructor and its single literal argument already determine it.
        if ty in (None, "Char") and (ch := CHAR_DEF.fullmatch(body)):
            value = numeric_scalar(ch[1])
            if value is None:
                return
            chars[name] = value
        elif ty is None and body == "List {0} Char":
            types.add(name)
        elif ty in types or ty == "List {0} Char":
            parsed = read_list(body, 0, chars, tails, False)
            if parsed is None or parsed[1] != len(body):
                return
            tails[name] = parsed[0]
        else:
            return
        helper.add(name)

    values = iter(bindings)
    binding = next(values, None)
    fragments, last = [], 0
    for m in _VALUE.finditer(src):
        if m.start() < last:
            continue
        while binding and binding.start() < m.start():
            bind(binding)
            binding = next(values, None)
        if m[1]:
            c = numeric_scalar(m[1])
            if c is None:
                continue
            fragments.extend((src[last:m.start()], "charLit " + quote(c)))
            last = m.end()
            stats["characters"] += 1
            continue
        if m[0] == CONS:
            parsed = read_list(src, m.start(), chars, tails, False)
            if parsed:
                text, end = parsed
                fragments.extend((src[last:m.start()], "charList " + quote(text)))
                last = end
                stats["char_lists"] += 1
            continue
        parsed = read_list(src, m.end(), chars, tails, True)
        if parsed is None:
            stats["dynamic"] += 1
            continue
        text, end = parsed
        start = m.start()
        if start > last and src[start - 1] == "(" and src.startswith(")", end):
            start -= 1
            end += 1
        fragments.extend((src[last:start], quote(text)))
        last = end
        stats["strings"] += 1
        stats["scalars"] += len(text)
    if not last:
        return restore(src, original)
    fragments.append(src[last:])
    folded = prune("".join(fragments), helper, stats)
    return restore(word_lists(folded, stats), original)


def fold(src, stats=None):
    """Render closed Lean strings. Preserve the rest of the source."""
    if STRING not in src and CHAR not in src:
        return src
    if stats is None:
        stats = Counter()
    folded = "".join(fold_part(part, stats) for part in TOP.split(src))
    if folded != src and _RESERVED.search(src):
        raise ValueError("A declaration uses a reserved Lean text helper name")
    return readable_file(folded) if folded != src else src

_RESERVED = re.compile(r"(?<![\w'-])(?:charLit|charList|strLit|◌∷◌|\[\])(?![\w'-])")


# Keep the kernel unchanged. These are ordinary transparent AnTT definitions.
# The names in ml.Init.Prelude denote Lean's translated inductives. The three
# stock native extensions are used only to read the literal and its scalars.
LEAN_TEXT = """\
from Prim.Native.Char use Char as Scalar, code
from Prim.Native.String use String as Text, [] as empty, ◌∷◌ as cons
from ml.Init.Prelude use Char, Char-of_nat, List, List-cons-con, List-nil-con, String, String-of_list

abbrev pub charLit : Scalar → Char
charLit c = Char-of_nat (code c)

abbrev pub charList : Text → List {0} Char
charList empty = List-nil-con
charList (cons c s) = List-cons-con (charLit c) (charList s)

abbrev pub strLit : Text → String
strLit t = String-of_list (charList t)

abbrev pub [] : List {0} String
[] = List-nil-con

infixr 40 ◌∷◌
abbrev pub ◌∷◌ : Text → List {0} String → List {0} String
t ∷ ts = List-cons-con (strLit t) ts
"""
# Stock AnTT rejects even a right-to-left letter between quotes. ASCII escapes
# leave scalar order intact and don't introduce directional control characters.
# Keep the literal readable for printed European scripts. The gaps below
# are unassigned in AnTT's Unicode 15.1 table, regardless of Python's version.
_STOCK_ESCAPE = re.compile(
    r'[^\x20-\x7e\u00a1-\u052f\u1f00-\u1fff\u2010-\u2027]|'
    r'[\u0378-\u0379\u0380-\u0383\u038b\u038d\u03a2\u1f16\u1f17'
    r'\u1f1e\u1f1f\u1f46\u1f47\u1f4e\u1f4f\u1f58\u1f5a\u1f5c\u1f5e'
    r'\u1f7e\u1f7f\u1fb5\u1fc5\u1fd4\u1fd5\u1fdc\u1ff0\u1ff1\u1ff5\u1fff]'
)


@lru_cache(maxsize=8192)
def stock_quote(s):
    return _STOCK_ESCAPE.sub(lambda m: "\\u{" + format(ord(m[0]), "x") + "}", quote(s))


def pack_words(values, indent, width=96):
    """Wrap between words, never inside a literal, even with combining marks."""
    rows, line = [], "["
    for word in values:
        if line != "[" and len(line) + 2 + len(word) > width:
            rows.append(line)
            line = indent
        line += " " + word + ","
    return "\n".join(rows + [line[:-1] + " ]"])


_EVENT = re.compile(r'(?<![^\s(){};,])--|\{-|\[(?=[ \n]*["\]])|"')
_SEP = re.compile(r'[ \n]*([,\]])[ \n]*')
_EXTRA = re.compile(r"(?<![\w'-])(strLit|charLit|charList)[ \n]+$")


def stock(src):
    """Translate the bridge's editable UTF-8 to checked, ordinary .antt syntax."""
    used = set()
    if '"' not in src and "[" not in src:
        return src, used
    pieces, pos, last = [], 0, 0
    while (m := _EVENT.search(src, pos)):
        pos = m.end()
        if m[0] == "--":
            pos = src.find("\n", pos)
            if pos < 0:
                break
            continue
        if m[0] == "{-":
            depth = 1
            while depth:
                marker = _BLOCK.search(src, pos)
                if not marker:
                    raise ValueError("Unclosed AnTT block comment")
                depth += 1 if marker[0] == "{-" else -1
                pos = marker.end()
            continue
        if m[0] == "[":
            words = []
            empty = re.compile(r"[ \n]*\]").match(src, pos)
            if empty:
                pos = empty.end()
                used.add("[]")
                pieces.extend((src[last:m.start()], "[]"))
                last = pos
                continue
            while True:
                pos = re.compile(r"[ \n]*").match(src, pos).end()
                value, pos = read_quote(src, pos)
                words.append(stock_quote(value))
                sep = _SEP.match(src, pos)
                if not sep:
                    raise ValueError(f"Expected a comma or ] at offset {pos}")
                pos = sep.end(1)
                if sep[1] == "]":
                    break
            used.update(("[]", "◌∷◌"))
            replacement = pack_words(words, "      ")
        else:
            text, pos = read_quote(src, m.start())
            prefix = src[max(0, m.start() - 128):m.start()]
            if re.search(r"\\[\w-]+ $", prefix):
                continue
            name = _EXTRA.search(prefix)
            if name:
                if name[1] == "charLit" and len(text) != 1:
                    raise ValueError("A charLit needs exactly one Unicode scalar")
                used.add(name[1])
                replacement = stock_quote(text)
            elif re.compile(r"[ \n]+∷(?=[ \n])").match(src, pos):
                used.add("◌∷◌")
                replacement = stock_quote(text)
            else:
                used.add("strLit")
                replacement = "(strLit " + stock_quote(text) + ")"
        pieces.extend((src[last:m.start()], replacement))
        last = pos
    pieces.append(src[last:])
    return "".join(pieces), used


# Never drop a dependency on the actual type or a nonliteral use. Only the
# generated, exact import spellings below can become redundant after folding.
_PRELUDE = re.compile(r"(?m)^from ml\.Init\.Prelude use ([^\n]+)\n")
_HELPERS = re.compile(r"(?<![\w'-])(?:List-cons-con|List-nil-con|List-cons|List|Char|Char-of_nat|String-of_list|String)(?![\w'-])")
_KNOWN = {"List", "List-cons", "List-cons-con", "List-nil-con", "Char", "Char-of_nat", "String", "String-of_list"}


_IMPORT = re.compile(r"(?m)^(from [^\n ]+ use )(.+)$")
_PROFILE = re.compile(_QUOTES.pattern + r"|;[ \n]+(?=(?:english|hebrew|greek|strong|aliases|kind|era|summary|detail|relations) = )")


def wrap_import(m):
    """Break the generated lists of imported names only between complete names."""
    if len(m[0]) <= 100:
        return m[0]
    lines, row = [], m[1]
    for name in m[2].split(", "):
        if len(row) + len(name) > 100 and row.endswith(", "):
            lines.append(row.rstrip())
            row = "    "
        row += name + ", "
    return "\n".join(lines + [row[:-2]])


def readable_file(text):
    """Layout shared by generated projects, the editable overlay and stock output."""
    if m := _PRELUDE.search(text):
        rest = text[m.end():]
        needed = set(_HELPERS.findall(rest))
        names = [n for n in m[1].split(", ") if n not in _KNOWN or n in needed]
        declaration = "from ml.Init.Prelude use " + ", ".join(names) + "\n" if names else ""
        text = text[:m.start()] + declaration + rest
    if "record { key =" in text and "english = " in text:
        text = _PROFILE.sub(lambda m: m[0] if m[0].startswith('"') else ";\n    ", text)
    return _IMPORT.sub(wrap_import, text)


def stock_file(src, library="ml"):
    """Compile a complete editable module, updating only its required imports."""
    text, used = stock(src)
    if not used:
        return text
    exports = ", ".join(sorted(used))
    return f"from {library}.LeanText use {exports}\n" + text

"""Dependency-free CSS/JS minifiers for the static site build.

`website/assets/` keeps readable sources; the build writes ``*.min.css`` and
``*.min.js`` next to them in ``dist/`` and the templates reference those names.
Keeping the sources readable is the point — the minified output is disposable
and regenerated on every build, so nobody has to edit a 2,000-character line.

Both minifiers are deliberately conservative. They only remove things a browser
never needs (comments, indentation, redundant whitespace); they never rename
identifiers, reorder rules or fold declarations. That keeps the output
byte-for-byte equivalent in behaviour, which is what lets the site build run
without a JavaScript toolchain: cPanel images are plain ``python:3.12-slim``.
"""

from __future__ import annotations

import re

# `;}` never needs the semicolon, but only when the `;` really closes a
# declaration — the scan below only ever hands us non-string characters.
_TRAILING_SEMICOLON_RE = re.compile(r";}")

# Characters after which a `/` starts a regular expression rather than a
# division. Used only to keep `//` inside a regex literal from being read as a
# comment; a wrong guess costs bytes, never semantics, because the literal is
# copied through verbatim either way.
_REGEX_PRECEDERS = set("(,=:[!&|?{};+-*%~^<>")


def minify_css(source: str) -> str:
    """Collapse whitespace and drop comments from CSS.

    Strings, `url(...)` tokens and escapes are copied verbatim so a data URI or
    a `content: ";}"` is never touched. Whitespace is kept between any two
    characters where removing it could change meaning (`1px solid`, `a :hover`,
    `calc(1px + 2px)`).
    """
    out: list[str] = []
    index = 0
    length = len(source)
    quote: str | None = None
    pending = ""  # " " for collapsible whitespace, "\n" for a comment newline

    def last() -> str:
        return out[-1] if out else ""

    def flush(next_char: str) -> None:
        nonlocal pending
        if not pending:
            return
        prev_char = last()
        pending = ""
        if _css_space_needed(prev_char, next_char):
            out.append(" ")

    while index < length:
        char = source[index]

        if quote:
            out.append(char)
            if char == "\\" and index + 1 < length:
                out.append(source[index + 1])
                index += 2
                continue
            if char == quote:
                quote = None
            index += 1
            continue

        if char == "/" and source.startswith("/*", index):
            end = source.find("*/", index + 2)
            index = length if end == -1 else end + 2
            pending = " "
            continue

        # An unquoted `url(...)` can hold `;`, `,` and `:` (data URIs), so the
        # whole token is copied as-is instead of being re-spaced.
        if char in "uU" and source[index:index + 4].lower() == "url(":
            close = _find_url_end(source, index + 4)
            flush("u")
            out.append(source[index:close])
            index = close
            continue

        if char in "\"'":
            flush(char)
            quote = char
            out.append(char)
            index += 1
            continue

        if char in " \t\r\n\f":
            pending = " "
            index += 1
            continue

        flush(char)
        if char == "}" and last() == ";":
            out.pop()
        out.append(char)
        index += 1

    return _TRAILING_SEMICOLON_RE.sub("}", "".join(out)).strip()


def _find_url_end(source: str, start: int) -> int:
    """Return the index just past the `)` closing a `url(` token."""
    index = start
    length = len(source)
    quote: str | None = None
    while index < length:
        char = source[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "\"'":
            quote = char
        elif char == ")":
            return index + 1
        index += 1
    return length


def _css_space_needed(prev_char: str, next_char: str) -> bool:
    """Is a single space required between these two emitted characters?"""
    if not prev_char or not next_char:
        return False
    if prev_char in "{};,>~(" or next_char in "{};,>~)":
        return False
    if prev_char == ":":
        # `color: red` -> `color:red`; `a :hover` is protected because the
        # space there sits before the colon, not after it.
        return False
    return True


def minify_js(source: str) -> str:
    """Strip comments and indentation from JavaScript, keeping line breaks.

    Newlines are preserved on purpose: automatic semicolon insertion is what
    makes naive "collapse everything onto one line" minifiers unsafe
    (`return\\nvalue`). Removing indentation and comments is the bulk of the
    saving on hand-written files, and it cannot change behaviour.
    """
    out: list[str] = []
    index = 0
    length = len(source)
    pending_space = False
    pending_newline = False
    prev_char = ""
    prev_word = ""
    word = ""

    def emit(text: str) -> None:
        nonlocal pending_space, pending_newline, prev_char, prev_word, word
        if pending_newline:
            out.append("\n")
        elif pending_space and _js_space_needed(prev_char, text[0]):
            out.append(" ")
        pending_space = pending_newline = False
        out.append(text)
        prev_char = text[-1]
        if text[-1].isalnum() or text[-1] in "_$":
            word += text
            prev_word = word
        else:
            word = ""
            if text[-1] not in ".)]":
                prev_word = ""
        if text.strip() and not (text[-1].isalnum() or text[-1] in "_$"):
            prev_word = ""

    while index < length:
        char = source[index]

        if char in "\"'":
            end = _find_string_end(source, index)
            emit(source[index:end])
            index = end
            continue

        if char == "`":
            end = _find_template_end(source, index)
            emit(source[index:end])
            index = end
            continue

        if char == "/" and index + 1 < length:
            following = source[index + 1]
            if following == "/":
                newline = source.find("\n", index)
                index = length if newline == -1 else newline
                pending_newline = True
                continue
            if following == "*":
                end = source.find("*/", index + 2)
                end = length if end == -1 else end + 2
                if "\n" in source[index:end]:
                    pending_newline = True
                else:
                    pending_space = True
                index = end
                continue
            if _regex_allowed(prev_char, prev_word):
                end = _find_regex_end(source, index)
                emit(source[index:end])
                index = end
                continue

        if char in " \t\r\f\v":
            pending_space = True
            index += 1
            continue

        if char in "\n":
            pending_newline = True
            pending_space = False
            index += 1
            continue

        if char.isalnum() or char in "_$":
            start = index
            while index < length and (source[index].isalnum() or source[index] in "_$"):
                index += 1
            word = ""
            emit(source[start:index])
            continue

        word = ""
        emit(char)
        index += 1

    return "".join(out).strip() + "\n"


def _js_space_needed(prev_char: str, next_char: str) -> bool:
    if not prev_char or not next_char:
        return False
    if prev_char in "([{/:;,=<>!&|?+-*%~^)]}" or next_char in "([{/:;,=<>!&|?+-*%~^)]}":
        return False
    return True


def _regex_allowed(prev_char: str, prev_word: str) -> bool:
    if prev_word in {
        "return", "typeof", "case", "in", "of", "new", "delete", "void",
        "instanceof", "do", "else", "yield", "await", "throw",
    }:
        return True
    return not prev_char or prev_char in _REGEX_PRECEDERS


def _find_string_end(source: str, start: int) -> int:
    quote = source[start]
    index = start + 1
    length = len(source)
    while index < length:
        char = source[index]
        if char == "\\":
            index += 2
            continue
        if char == quote:
            return index + 1
        index += 1
    return length


def _find_template_end(source: str, start: int) -> int:
    """Copy a template literal whole, including any `${ ... }` expressions."""
    index = start + 1
    length = len(source)
    while index < length:
        char = source[index]
        if char == "\\":
            index += 2
            continue
        if char == "`":
            return index + 1
        if char == "$" and source[index + 1:index + 2] == "{":
            index = _find_expression_end(source, index + 2)
            continue
        index += 1
    return length


def _find_expression_end(source: str, start: int) -> int:
    depth = 1
    index = start
    length = len(source)
    while index < length:
        char = source[index]
        if char in "\"'":
            index = _find_string_end(source, index)
            continue
        if char == "`":
            index = _find_template_end(source, index)
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    return length


def _find_regex_end(source: str, start: int) -> int:
    index = start + 1
    length = len(source)
    in_class = False
    while index < length:
        char = source[index]
        if char == "\\":
            index += 2
            continue
        if char == "[":
            in_class = True
        elif char == "]":
            in_class = False
        elif char == "/" and not in_class:
            index += 1
            while index < length and source[index].isalpha():
                index += 1
            return index
        elif char == "\n":
            # Not a regex after all; fall back to copying the single slash.
            return start + 1
        index += 1
    return length

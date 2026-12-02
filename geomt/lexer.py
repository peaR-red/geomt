from __future__ import annotations
from dataclasses import dataclass
from .errors import Span


RESERVED = set('(){}[],;:.=!&|<>+-*/^#"°')


@dataclass
class Tok:
    kind: str      
    value: str
    span: Span


def _name_char(c):
    return not c.isspace() and c not in RESERVED


def tokenize(text: str, filename: str) -> list[Tok]:
    toks: list[Tok] = []
    i, n, line, ls, depth = 0, len(text), 1, 0, 0

    def span(a, b):
        return Span(filename, line, a - ls + 1, b - ls + 1)

    while i < n:
        c = text[i]
        if c == "\n":
            
            if depth == 0 and toks and toks[-1].kind != "NL":
                toks.append(Tok("NL", "\n", span(i, i + 1)))
            i += 1; line += 1; ls = i
            continue
        if c.isspace():
            i += 1
            continue
        if text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        if text[i:i + 2] in ("->", "=>", "!=", "&&", "||", "<=", ">="):
            toks.append(Tok("SYM", text[i:i + 2], span(i, i + 2)))
            i += 2
            continue
        if c in RESERVED:
            if c in "([":
                depth += 1
            elif c in ")]":
                depth = max(0, depth - 1)
            toks.append(Tok("SYM", c, span(i, i + 1)))
            i += 1
            continue
        j = i
        while j < n and _name_char(text[j]):
            j += 1
        word = text[i:j]
        if word.isascii() and word.isdigit():
            
            if j + 1 < n and text[j] == "." and text[j + 1].isascii() and text[j + 1].isdigit():
                k = j + 1
                while k < n and text[k].isascii() and text[k].isdigit():
                    k += 1
                if k >= n or not _name_char(text[k]):
                    j, word = k, text[i:k]
            toks.append(Tok("NUM", word, span(i, j)))
        else:
            toks.append(Tok("NAME", word, span(i, j)))
        i = j
    if toks and toks[-1].kind != "NL":
        toks.append(Tok("NL", "\n", span(n, n)))
    toks.append(Tok("EOF", "", span(n, n)))
    return toks

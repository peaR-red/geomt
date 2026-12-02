from __future__ import annotations
import hashlib
from dataclasses import dataclass, fields, is_dataclass
from typing import Callable

from . import ast as A
from .ir import LInc, LCol, LPerp, LLt, LEq

BUILTIN_CALLS = {"points", "rad"}


class _Impure(Exception):
    pass


def _canon_node(n, names):
    if isinstance(n, A.Ref):
        if n.name == "_":
            return ("ph",)
        if not n.name.startswith("_"):
            raise _Impure(n.name)                       
        return ("v", names.setdefault(n.name, len(names)))
    if isinstance(n, (list, tuple)):
        return tuple(_canon_node(x, names) for x in n)
    if is_dataclass(n):
        if isinstance(n, A.Call) and n.method not in BUILTIN_CALLS:
            raise _Impure(n.method)                     
        out = [type(n).__name__]
        for f in fields(n):
            if f.name not in ("span", "extent"):            
                out.append(_canon_node(getattr(n, f.name), names))
        return tuple(out)
    return n


def canon(m: A.MethodDef):
    names: dict = {}
    for p in list(m.params) + list(m.outs):
        names.setdefault(p.name, len(names))
    try:
        return (tuple(p.kind for p in m.params), tuple(p.kind for p in m.outs), _canon_node(m.body, names))
    except _Impure:
        return None


def fingerprint(m: A.MethodDef) -> str | None:
    c = canon(m)
    return None if c is None else hashlib.sha256(repr(c).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Summary:
    name: str
    fingerprint: str
    build: Callable            
    text: str                  
    proof: str                 


def _tag(lits, label):
    for l in lits:
        l.src = label
    return lits


def _perp(P, O):
    (l, m), (a,) = P, O
    return [LInc(a, l), LInc(a, m), LPerp(l, m)]


def _midpoint(P, O):
    (a, b), (m,) = P, O
    return [LCol(a, b, m), LEq(("d", a, m), ("d", b, m))]


def _between(P, O):
    (a, c), (b,) = P, O
    return [LCol(a, c, b), LLt(("d", a, b), ("d", a, c)), LLt(("d", b, c), ("d", a, c))]


def _beyond(P, O):
    (a, b), (c,) = P, O
    return [LCol(a, b, c), LLt(("d", a, b), ("d", a, c)), LLt(("d", b, c), ("d", a, c))]


REGISTRY = {s.fingerprint: s for s in (
    Summary("perp", "f898f33c8ad933dd", _perp,
            "a lies on l and on m, and l is perpendicular to m",
            "Take any b != a on l (the body forces b != a: otherwise d = a = b, but d != b is required), let d be "
            "the reflection of b in a, g and h the circles through the other point about b and d, x one of the two "
            "apexes of the equilateral triangle on bd.  x lies on the perpendicular bisector of bd, which is the "
            "perpendicular to l at a, and x != a, so m = ax is that perpendicular: body => (a on l, a on m, "
            "l perp m).  Conversely, given a on l, a on m, l perp m, choose b != a on l and construct d, g, h, x "
            "as above: m = ax, and b, d, x, g, h are pairwise distinct (|bx| = |bd| > 0, centres b != d)."),
    Summary("midpoint", "d3182aca543aa9e2", _midpoint,
            "a, b, m are collinear and |am| = |bm|",
            "There is a line through a, b and m exactly when the three points are collinear (also if two "
            "coincide); the single scratch object is that line, so no distinctness constraint arises."),
    Summary("between", "bd084bc568d70bd6", _between,
            "a, b, c are collinear, |ab| < |ac| and |bc| < |ac|",
            "As for midpoint: the scratch line exists iff a, c, b are collinear; the two inequalities do not "
            "mention scratch objects and are kept."),
    Summary("beyond", "8fe59199c19d3ba7", _beyond,
            "a, b, c are collinear, |ab| < |ac| and |bc| < |ac|",
            "As for between: the scratch line through a, b exists iff a, b, c are collinear; the inequalities "
            "are kept as they stand."),
)}


def lookup(m: A.MethodDef) -> Summary | None:
    fp = fingerprint(m)
    return REGISTRY.get(fp) if fp else None


def apply(summary: Summary, params, outs, label):
    return _tag(summary.build(list(params), list(outs)), label)

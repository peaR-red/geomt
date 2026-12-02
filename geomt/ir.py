from __future__ import annotations
import math
from dataclasses import dataclass
from typing import Any


@dataclass(eq=False)
class Obj:
    id: int
    kind: str            
    name: str            
    span: Any
    hidden: bool = False  
    owner: str | None = None


@dataclass
class LInc:
    p: Obj
    c: Obj
    pos: bool = True
    src: Any = None           
    span: Any = None          
    via: tuple = ()           


@dataclass
class LCenter:
    c: Obj
    o: Obj
    pos: bool = True
    src: Any = None
    span: Any = None
    via: tuple = ()           


@dataclass
class LEq:
    a: tuple
    b: tuple
    pos: bool = True
    cosform: bool = False     
    absolute: bool = False    
    src: Any = None
    span: Any = None
    via: tuple = ()           


@dataclass
class LLt:
    a: tuple
    b: tuple
    strict: bool = True
    absolute: bool = False
    angle: bool = False       
    pos: bool = True
    src: Any = None
    span: Any = None
    via: tuple = ()           


@dataclass
class LCol:
    p: Obj
    q: Obj
    r: Obj
    pos: bool = True
    src: Any = None
    span: Any = None
    via: tuple = ()           


@dataclass
class LPerp:
    l: Obj
    m: Obj
    pos: bool = True
    src: Any = None
    span: Any = None
    via: tuple = ()           


@dataclass
class Clause:                 
    alts: list
    span: Any = None


@dataclass
class Shadow:
    label: str                
    method: str
    stage: int                
    iface: list               
    objs: list                
    clauses: list             
    span: Any = None


@dataclass
class Record:                 
    span: Any
    text: str
    kind: str
    c0: int
    c1: int
    o0: int
    o1: int
    s0: int = 0               
    s1: int = 0


def show_expr(e, deg=False, top=True):
    t = e[0]
    if t == "c":
        return f"{math.degrees(e[1]):.10g}°" if deg else f"{e[1]:.10g}"
    if t == "d":
        return f"dist({e[1].name},{e[2].name})"
    if t == "a":
        return f"angle({e[1].name},{e[2].name},{e[3].name})"
    if t == "r":
        return f"radius({e[1].name})"
    if t == "neg":
        return f"-{show_expr(e[1], deg, False)}"
    s = f"{show_expr(e[1], deg, False)} {t} {show_expr(e[2], deg, False)}"
    return s if top else f"({s})"


def show_lit(l):
    if isinstance(l, LInc):
        return f"{l.p.name} {'∈' if l.pos else '∉'} {l.c.name}"
    if isinstance(l, LCenter):
        return f"center({l.c.name}) = {l.o.name}"
    if isinstance(l, LLt):
        return f"{show_expr(l.a, l.angle)} {'<' if l.strict else '≤'} {show_expr(l.b, l.angle)}"
    if isinstance(l, LCol):
        return f"collinear({l.p.name},{l.q.name},{l.r.name})"
    if isinstance(l, LPerp):
        return f"{l.l.name} ⟂ {l.m.name}"
    return f"{show_expr(l.a, l.cosform)} {'=' if l.pos else '≠'} {show_expr(l.b, l.cosform)}"


def show_clause(c):
    return "   OR   ".join(" ∧ ".join(show_lit(l) for l in alt) for alt in c.alts)


def lit_origin(l):
    return l.span, (l.via[0][1] if l.via else None)

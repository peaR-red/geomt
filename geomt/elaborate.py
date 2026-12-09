from __future__ import annotations
import dataclasses, itertools, math, os
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from . import ast as A
from .errors import Diagnostics
from .ir import Obj, LInc, LCenter, LEq, LLt, Clause, Record, Shadow
from . import summaries as SUM
from .lexer import tokenize
from .parser import Parser

RESERVED_WORDS = {"point", "points", "line", "lines", "circle", "circles", "method", "import", "assert", "dist", "angle"}
BUILTIN = {("points", "line"), ("points", "circle"), ("rad", "circle")}
MAX_ALTS = 64
STDLIB = os.path.join(os.path.dirname(__file__), "stdlib")
_ids = itertools.count(1)


def _canon_expr(e):
    t = e[0]
    if t == "d":
        return ("d",) + tuple(sorted((e[1].id, e[2].id)))
    if t == "a":
        return ("a", e[2].id) + tuple(sorted((e[1].id, e[3].id)))
    if t == "neg":
        return ("neg", _canon_expr(e[1]))
    if t in ("+", "-", "*", "/"):
        return (t, _canon_expr(e[1]), _canon_expr(e[2]))
    return e


def dimname(d):
    return {(0, 0): "a plain number", (1, 0): "a length", (0, 1): "an angle"}.get(d, f"length^{d[0]}·angle^{d[1]}")


@dataclass(eq=False)
class MethodDef:
    name: str
    rkinds: tuple             
    params: list              
    rnames: tuple
    body: list
    snapshot: dict            
    mtable: dict              
    span: Any
    file: str
    deps: set = field(default_factory=set)
    poisoned: bool = False
    summary: Any = None       

    @property
    def rkind(self):          
        return ", ".join(self.rkinds)

    def signature(self):
        ps = ", ".join(f"{k}.{n}" for k, n in self.params)
        outs = ", ".join(f"{k}.{n}" for k, n in zip(self.rkinds, self.rnames))
        return f"method {self.name}: ({ps}) -> " + (f"({outs})" if len(self.rkinds) > 1 else outs)


@dataclass
class ImportLog:
    module: str
    path: str
    names: list
    deps: list
    span: Any


@dataclass
class AssertionIR:
    name: str
    span: Any
    is_global: bool
    params: list
    hyp: Any
    test: Any
    units: list
    hyp_text: list
    local: dict


@dataclass
class Program:
    file: str
    objects: list
    clauses: list
    records: list
    defined: list
    imports: list
    elab: Any = None          
    shadows: list = field(default_factory=list)   
    assertions: list = field(default_factory=list)   


class Sink:
    def __init__(self):
        self.objects, self.clauses, self.records, self.shadows = [], [], [], []


class Scope:
    def __init__(self, glob, local=None, label=None, ph=None, declaring=frozenset(), methods=None):
        self.glob, self.local, self.label, self.ph, self.declaring = glob, local, label, ph, declaring
        self.methods = methods          
        self.used = set()
        self.recv_ids = set()           

    def with_ph(self, ph, declaring):
        s = Scope(self.glob, self.local, self.label, ph, declaring, self.methods)
        s.used, s.recv_ids = self.used, self.recv_ids
        return s


class Elaborator:
    def __init__(self, diags: Diagnostics, sources: dict, search: list, file: str,
                 is_module=False, cache=None, loading=(), summaries=True):
        self.use_summaries = summaries
        self.d, self.sources, self.search, self.file = diags, sources, search, file
        self.is_module = is_module
        self.cache = cache if cache is not None else {}
        self.loading = loading
        self.G: dict[str, Obj] = {}
        self.methods: dict[tuple, MethodDef] = {}
        self.defined: list[MethodDef] = []
        self.imports: list[ImportLog] = []
        self.sink = Sink()
        self.dry = 0
        self.callcount = Counter()
        self.call_stack: list = []
        self.deps_stack: list = []
        self._abs = False
        self.testing = 0                      
        self.assertions: list = []

    
    def err(self, code, msg, span, notes=()):
        notes = list(notes)
        if self.call_stack:
            m, sp = self.call_stack[-1]
            notes.append(f"while expanding `.{m}` called at {sp}")
        self.d.error(code, msg, span, notes)

    def warn(self, code, msg, span, notes=()):
        self.d.warning(code, msg, span, list(notes))

    def src_line(self, span):
        lines = self.sources.get(span.file, [])
        return lines[span.line - 1].strip() if 0 < span.line <= len(lines) else ""

    def stmt_text(self, st):
        ex = getattr(st, "extent", None)
        sp = ex or st.span
        lines = self.sources.get(sp.file, [])
        if not 0 < sp.line <= len(lines):
            return ""
        if ex is None or sp.end <= 0:
            return lines[sp.line - 1][max(sp.col - 1, 0):].split("//")[0].strip()
        last = sp.end_line or sp.line
        parts = []
        for ln in range(sp.line, min(last, len(lines)) + 1):
            t = lines[ln - 1].split("//")[0]
            a = sp.col - 1 if ln == sp.line else 0
            b = sp.end - 1 if ln == last else len(t)
            parts.append(t[max(a, 0):b].strip())
        return " ".join(p for p in parts if p)

    def new_obj(self, kind, name, span, hidden=False, owner=None):
        return Obj(next(_ids), kind, name, span, hidden, owner)

    
    def run(self, stmts):
        top = Scope(self.G, methods=self.methods)
        for st in stmts:
            if self.is_module and isinstance(st, (A.Decl, A.TupleDecl, A.Constraint, A.AssertDef)):
                self.err("E112", "modules may only contain method definitions and imports", st.span,
                         ["global objects and constraints in a module would leak into every importer",
                          "assertions are not importable yet"])
                continue
            self.exec_stmt(st, top, top=True)

    def program(self):
        s = self.sink
        return Program(self.file, s.objects, s.clauses, s.records, self.defined, self.imports, elab=self,
                       shadows=s.shadows, assertions=self.assertions)

    
    def exec_stmt(self, st, sc, top=False):
        if isinstance(st, A.MethodDef):
            return self.define(st)
        if isinstance(st, A.Import):
            return self.do_import(st)
        if isinstance(st, A.AssertDef):
            return self.assertion(st)
        rec = top and not self.dry
        c0, o0, s0 = len(self.sink.clauses), len(self.sink.objects), len(self.sink.shadows)
        if isinstance(st, A.Decl):
            self.exec_decl(st, sc)
            kind = "decl"
        elif isinstance(st, A.TupleDecl):
            self.exec_tuple_decl(st, sc)
            kind = "decl"
        else:
            self.exec_cond(st.cond, sc)
            kind = "constraint"
        if rec:
            self.sink.records.append(Record(st.span, self.stmt_text(st), kind, c0,
                                            len(self.sink.clauses), o0, len(self.sink.objects),
                                            s0, len(self.sink.shadows)))

    
    def assertion(self, st):
        if self.is_module:
            self.err("E112", "modules may only contain method definitions and imports", st.span,
                     ["assertions are not importable yet"])
            return
        prev = next((a for a in self.assertions if a.name == st.name), None)
        if prev is not None:
            self.err("E130", f"assertion `{st.name}` is already declared", st.span, [f"first declared at {prev.span}"])
            return
        is_global = st.params is not None
        label = f"assert {st.name}"
        local, params = {}, []
        if is_global:
            for p in st.params:
                if not p.name.startswith("_") or p.name == "_":
                    self.err("E131", f"parameter `{p.name}` of an assertion must be a scratch name like `_a`", p.span)
                    continue
                if p.name in local:
                    self.err("E102", f"parameter `{p.name}` is declared twice", p.span)
                    continue
                o = self.new_obj(p.kind, p.name, p.span)
                local[p.name] = o
                params.append(o)
        sc = Scope({} if is_global else self.G, local, label, methods=self.methods)
        saved = (self.sink, self.testing, self.use_summaries)
        hyp, test = Sink(), Sink()
        hyp_text = []
        try:
            self.sink = hyp                                   
            for h in st.hyps:
                hyp_text.append(self.stmt_text(h))
                self.exec_stmt(h, sc, top=True)
            self.sink, self.testing, self.use_summaries = test, 1, False     
            units = []
            for t in st.body:
                c0 = len(test.clauses)
                self.exec_stmt(t, sc)
                kind = "decl" if isinstance(t, (A.Decl, A.TupleDecl)) else "test"
                units.append((t.span, self.stmt_text(t), kind, c0, len(test.clauses)))
        finally:
            self.sink, self.testing, self.use_summaries = saved
        self.assertions.append(AssertionIR(st.name, st.span, is_global, params, hyp, test, units, hyp_text, local))

    def exec_decl(self, st, sc):
        for item in st.items:
            n = len(item.names)
            specs = [None] * n if item.spec is None else self.broadcast(item.spec, n)
            if specs is None:
                specs = [None] * n          
            for ref, spec in zip(item.names, specs):
                self.declare_one(st.kind, ref, spec, sc)

    def make_obj(self, kind, ref, sc, taken=()):
        n = ref.name
        table = sc.glob if sc.local is None else sc.local
        prob = None
        if n == "_" or n in RESERVED_WORDS:
            prob = ("E104", f"`{n}` cannot be used as an object name", [])
        elif sc.local is None and n.startswith("_"):
            prob = ("E106", f"`{n}`: names starting with `_` are reserved for method scratch variables", [])
        elif sc.local is not None and not n.startswith("_"):
            prob = ("E107", f"inside a method, new objects must use scratch names, not `{n}`",
                    [f"write `_{n}` instead; this keeps methods independent of later global declarations"])
        elif n in table or n in taken:
            prob = ("E102", f"`{n}` is already declared; objects cannot be overwritten",
                    [f"first declared at {table[n].span}"] if n in table else [])
        if prob:
            self.err(prob[0], prob[1], ref.span, prob[2])
            return None
        hidden = sc.local is not None
        obj = self.new_obj(kind, f"{sc.label}.{n}" if hidden else n, ref.span, hidden, sc.label)
        self.sink.objects.append(obj)
        return obj

    def declare_one(self, kind, ref, spec, sc):
        obj = self.make_obj(kind, ref, sc)
        if obj is None:
            return
        n = ref.name
        table = sc.glob if sc.local is None else sc.local
        if spec is not None:
            self.exec_cond(spec, sc.with_ph(obj, sc.declaring | {n}))
        table[n] = obj               
        if spec is not None or obj.id in sc.recv_ids:
            sc.used.add(n)           

    def exec_tuple_decl(self, st, sc):
        table = sc.glob if sc.local is None else sc.local
        for item in st.items:
            n = len(item.groups)
            calls = self.broadcast(item.spec, n)
            if calls is None:
                calls = [dataclasses.replace(item.spec, args=[a for a in item.spec.args if not isinstance(a, A.Group)])] * n
            for refs, call in zip(item.groups, calls):
                objs, taken, ok = [], set(), True
                for kind, ref in zip(st.kinds, refs):
                    o = self.make_obj(kind, ref, sc, taken)
                    taken.add(ref.name)
                    ok = ok and o is not None
                    objs.append(o)
                if not ok:
                    continue
                self.call(call, sc.with_ph(None, sc.declaring | {r.name for r in refs}), recv_objs=objs)
                for ref, o in zip(refs, objs):
                    table[ref.name] = o
                    sc.used.add(ref.name)

    
    def broadcast(self, spec, n):
        bad = []

        def fix(call, i):
            args = []
            for a in call.args:
                if isinstance(a, A.Group):
                    if len(a.items) != n:
                        bad.append(1)
                        self.err("E113", f"bracket group has {len(a.items)} element(s) but {n} name(s) are declared",
                                 a.span, ["each `[x, y, ...]` supplies one argument slot, one entry per declared name"])
                        args.append(a.items[0])
                    else:
                        args.append(a.items[i])
                else:
                    args.append(a)
            return dataclasses.replace(call, args=args)

        out = [self.map_calls(spec, lambda c, i=i: fix(c, i)) for i in range(n)]
        return None if bad else out

    def map_calls(self, node, fn):
        if isinstance(node, A.Call):
            return fn(node)
        if isinstance(node, (A.And, A.Or)):
            return dataclasses.replace(node, items=[self.map_calls(c, fn) for c in node.items])
        if isinstance(node, A.Not):
            return dataclasses.replace(node, x=self.map_calls(node.x, fn))
        return node

    
    def dnf(self, n, pos):
        if isinstance(n, A.Inc):
            if len(n.names) == 1:
                return [[(n, pos)]]
            return self.dnf(A.And([A.Inc([r], r.span) for r in n.names], n.span), pos)
        if isinstance(n, (A.Rel, A.Call, A.Lit)):
            return [[(n, pos)]]
        if isinstance(n, A.Not):
            return self.dnf(n.x, not pos)
        parts = [self.dnf(c, pos) for c in n.items]
        if any(p is None for p in parts):
            return None
        if isinstance(n, A.And) == pos:                      
            out = [[]]
            for p in parts:
                out = [a + b for a in out for b in p]
                if len(out) > MAX_ALTS:
                    self.err("E121", f"condition expands to more than {MAX_ALTS} alternatives", n.span)
                    return None
            return out
        return [alt for p in parts for alt in p]             

    def exec_cond(self, cond, sc):
        if self.testing:
            cond = self.expand_builtins(cond, sc)
        dnf = self.dnf(cond, True)
        if dnf is None:
            return
        calls = [(a, p) for alt in dnf for a, p in alt if isinstance(a, A.Call)]
        if calls and (len(dnf) > 1 or any(not p for _, p in calls)):
            self.err("E120", "methods may only appear in plain conjunctions (not under `||` or `!`)",
                     calls[0][0].span,
                     ["a method can create hidden objects, and \"there is no such construction\" is not a "
                      "constraint GeoMT can state; if-then logic is on the roadmap"])
            return
        alts = []
        for alt in dnf:
            lits = []
            for atom, pos in alt:
                if isinstance(atom, A.Call):
                    self.call(atom, sc)
                    continue
                lit = self.lower(atom, pos, sc)
                if lit is None:
                    return                                   
                lits.append(lit)
            alts.append(lits)
        if alts != [[]]:
            self.sink.clauses.append(Clause(alts, getattr(cond, "span", None)))

    def resolve(self, ref, sc, want=None):
        n = ref.name
        obj = None
        if n == "_":
            if sc.ph is None:
                self.err("E105", "`_` is only valid inside the condition of a declaration", ref.span,
                         ["it stands for the object being declared, e.g. `point: {l} && dist(A,_) = dist(B,_) -> M`"])
                return None
            obj = sc.ph
        elif n.startswith("_"):
            if sc.local is None:
                self.err("E106", f"`{n}`: scratch names exist only inside method bodies", ref.span)
                return None
            obj = sc.local.get(n)
            if obj is None:
                self.err("E101", f"undefined scratch name `{n}`", ref.span)
                return None
            sc.used.add(n)
        else:
            obj = sc.glob.get(n)
            if obj is None:
                notes = []
                if n in sc.declaring:
                    notes.append("inside its own condition an object is written `_`")
                elif sc.local is not None and not sc.glob and (sc.label or "").startswith("assert "):
                    notes.append("a global assertion speaks about its parameters only; use a local assertion "
                                 "(no parameter list) for the objects of this file")
                elif sc.local is not None:
                    notes.append("globals used by a method must be declared before the method definition")
                self.err("E101", f"undefined object `{n}`", ref.span, notes)
                return None
        if want and obj.kind not in want:
            self.err("E109", f"`{n}` is a {obj.kind}, but a {' or '.join(want)} is required here", ref.span)
            return None
        return obj

    def lower(self, atom, pos, sc):
        lit = self._lower(atom, pos, sc)
        if lit is not None and lit.span is None:
            lit.span = getattr(atom, "extent", None) or getattr(atom, "span", None)
            lit.via = tuple(self.call_stack)
        return lit

    def _lower(self, atom, pos, sc):
        if isinstance(atom, A.Lit):
            return dataclasses.replace(atom.lit, pos=pos)
        if isinstance(atom, A.Inc):
            p = sc.ph
            if p is None:
                self.err("E105", "`{...}` constrains the object being declared and is only valid in a declaration",
                         atom.span, ["for an existing point use `l.points(P)`"])
                return None
            if p.kind != "point":
                self.err("E109", f"`{{...}}` states that a point lies on curves; the declared object is a {p.kind}",
                         atom.span, ["use `.points(...)` on a line or circle"])
                return None
            c = self.resolve(atom.names[0], sc, want=("line", "circle"))
            return LInc(p, c, pos) if c else None
        return self.lower_rel(atom, pos, sc)

    
    def coerce(self, t, dim):
        e, d, c = t
        if d == dim:
            return t
        if c is not None and d == (0, 0):
            v = math.radians(c) if dim == (0, 1) else c      
            if dim[0] != 0 and c != 0:
                self._abs = True
            return (("c", v, dim[0]), dim, v)
        return None

    NEGATED = {"=": "!=", "!=": "=", "<": ">=", ">": "<=", "<=": ">", ">=": "<"}

    def lower_rel(self, rel, pos, sc):
        op = rel.op if pos else self.NEGATED[rel.op]          
        self._abs = False
        a, b = self.num(rel.lhs, sc), self.num(rel.rhs, sc)
        if not a or not b:
            return None
        if a[1] != b[1]:
            r = self.coerce(b, a[1]) or None
            if r:
                b = r
            elif (r := self.coerce(a, b[1])):
                a = r
            else:
                self.err("E115", f"dimension mismatch: {dimname(a[1])} compared with {dimname(b[1])}", rel.span)
                return None
        if a[2] is not None and b[2] is not None:
            self.warn("W203", "relation between two constants", rel.span)
        elif not self.testing and op in ("=", "<=", ">=") and _canon_expr(a[0]) == _canon_expr(b[0]):
            self.warn("W207", "both sides are the same quantity: the relation is true by definition and constrains nothing",
                      getattr(rel, "extent", None) or rel.span,
                      ["`dist` and `angle` are undirected: dist(A,B) is dist(B,A), angle(A,B,C) is angle(C,B,A)"])
        if op in ("=", "!="):
            cos = a[1] == (0, 1) and a[0][0] in ("a", "c") and b[0][0] in ("a", "c")
            return LEq(a[0], b[0], op == "=", cos, self._abs)
        if op in (">", ">="):                                   
            a, b = b, a
        return LLt(a[0], b[0], strict=op in ("<", ">"), absolute=self._abs, angle=a[1] == (0, 1))

    def num(self, n, sc):
        if isinstance(n, A.NumLit):
            v = math.radians(n.value) if n.deg else n.value
            return (("c", v, 0), (0, 1) if n.deg else (0, 0), v)
        if isinstance(n, A.Neg):
            r = self.num(n.x, sc)
            if not r:
                return None
            e, d, c = r
            return (("neg", e), d, None) if c is None else (("c", -c, d[0]), d, -c)
        if isinstance(n, A.FuncCall):
            return self.func(n, sc)
        l, r = self.num(n.lhs, sc), self.num(n.rhs, sc)
        if not l or not r:
            return None
        return self.binop(n.op, l, r, n.span)

    def binop(self, op, l, r, span):
        if op in "+-" and l[1] != r[1]:
            rr = self.coerce(r, l[1])
            if rr:
                r = rr
            elif (ll := self.coerce(l, r[1])):
                l = ll
            else:
                self.err("E115", f"cannot {'add' if op == '+' else 'subtract'} {dimname(l[1])} and {dimname(r[1])}", span)
                return None
        (ea, da, ca), (eb, db, cb) = l, r
        if op in "+-":
            dim = da
        elif op == "*":
            dim = (da[0] + db[0], da[1] + db[1])
        else:
            dim = (da[0] - db[0], da[1] - db[1])
            if cb == 0:
                self.err("E116", "division by zero", span)
                return None
        if ca is not None and cb is not None:
            v = {"+": ca + cb, "-": ca - cb, "*": ca * cb, "/": ca / cb if cb else 0.0}[op]
            return (("c", v, dim[0]), dim, v)
        return ((op, ea, eb), dim, None)

    def func(self, n, sc):
        need = {"dist": 2, "angle": 3}.get(n.name)
        if need is None:
            self.err("E114", f"unknown function `{n.name}`", n.span, ["available functions: dist(A,B), angle(A,B,C)"])
            return None
        if len(n.args) != need:
            self.err("E122", f"`{n.name}` takes {need} points, got {len(n.args)}", n.span)
            return None
        objs = [self.resolve(a, sc, want=("point",)) for a in n.args]
        if any(o is None for o in objs):
            return None
        if n.name == "dist":
            if objs[0] is objs[1]:
                self.warn("W204", f"dist({n.args[0].name},{n.args[1].name}) is identically 0", n.span)
            return (("d", *objs), (1, 0), None)
        if objs[1] is objs[0] or objs[1] is objs[2]:
            self.err("E117", "the vertex of an angle must differ from both of its endpoints", n.span)
            return None
        return (("a", *objs), (0, 1), None)

    
    def resolve_call(self, call, sc, recv_objs=None):
        if recv_objs is None:
            if call.recvs is not None:
                recv_objs = [self.resolve(r, sc) for r in call.recvs]
                ids = [o.id for o in recv_objs if o is not None]
                if len(set(ids)) != len(ids):
                    self.err("E126", "the receivers of a tuple call must be distinct objects", call.span)
                    return None
            elif call.receiver is not None:
                recv_objs = [self.resolve(call.receiver, sc)]
            elif sc.ph is not None:
                recv_objs = [sc.ph]
            else:
                recv_objs = [None]
                self.err("E105", f"`.{call.method}(...)` needs a receiver here", call.span,
                         [f"write `X.{call.method}(...)`, or use it inside a declaration: `point: .{call.method}(...) -> X`"])
        ok = all(o is not None for o in recv_objs)
        args = []
        for a in call.args:
            if isinstance(a, A.Group):
                self.err("E113", "`[...]` groups are only valid in declarations with several names", a.span)
                ok = False
                continue
            o = self.resolve(a, sc)
            if o is None:
                ok = False
            else:
                args.append(o)
        if not ok:
            return None
        return recv_objs, args

    def call(self, call, sc, recv_objs=None):
        r = self.resolve_call(call, sc, recv_objs)
        if r is None:
            return
        recv_objs, args = r
        kinds = tuple(o.kind for o in recv_objs)
        if len(recv_objs) == 1 and (call.method, kinds[0]) in BUILTIN:
            return self.builtin(call, recv_objs[0], args)
        md = sc.methods.get((call.method, kinds))
        if md is None:
            have = sorted({k for (m, k) in list(sc.methods) if m == call.method} |
                          {(k,) for (m, k) in BUILTIN if m == call.method})
            show = lambda ks: ks[0] if len(ks) == 1 else "(" + ", ".join(ks) + ")"
            notes = []
            if have:
                notes.append(f"`.{call.method}` exists for: {', '.join(show(k) for k in have)}")
            multi = [k for k in have if len(k) > 1]
            if multi and len(kinds) == 1:
                notes.append(f"`.{call.method}` constructs several objects together; attach a tuple, e.g. "
                             f"`({', '.join('x' + str(i + 1) for i in range(len(multi[0])))}).{call.method}(...)`, "
                             f"or declare them: `{show(multi[0])}: .{call.method}(...) -> (...)`")
            what = f"a {kinds[0]} receiver" if len(kinds) == 1 else f"receivers {show(kinds)}"
            self.err("E108", f"no method `.{call.method}` for {what}", call.span, notes)
            return
        for o in recv_objs:
            sc.recv_ids.add(o.id)      
        self.invoke(md, call, recv_objs, args)

    def builtin(self, call, recv, args):
        lits = self.builtin_lits(call, recv, args)
        if lits is not None:
            self.sink.clauses.append(Clause([lits], call.span))

    def expand_builtins(self, n, sc):
        if isinstance(n, A.Call):
            r = self.resolve_call(n, sc)
            if r is None:
                return A.And([], n.span)
            recvs, args = r
            if len(recvs) == 1 and (n.method, recvs[0].kind) in BUILTIN:
                lits = self.builtin_lits(n, recvs[0], args)
                if lits is None:
                    return A.And([], n.span)
                return A.And([A.Lit(l, n.span) for l in lits], n.span)
            return n
        if isinstance(n, (A.And, A.Or)):
            return dataclasses.replace(n, items=[self.expand_builtins(c, sc) for c in n.items])
        if isinstance(n, A.Not):
            return dataclasses.replace(n, x=self.expand_builtins(n.x, sc))
        return n

    def builtin_lits(self, call, recv, args):
        for a, ref in zip(args, [x for x in call.args if isinstance(x, A.Ref)]):
            if a.kind != "point":
                self.err("E109", f"`{ref.name}` is a {a.kind}, but `.{call.method}` takes points", ref.span)
                return None
        lits = []
        if call.method == "points":
            if not args:
                self.warn("W205", "`.points()` with no points constrains nothing", call.span)
            seen = set()
            for p in args:
                if p.id in seen:
                    self.warn("W206", f"point `{p.name}` listed twice", call.span)
                    continue
                seen.add(p.id)
                lits.append(LInc(p, recv, span=call.extent or call.span))
        else:
            if len(args) != 2:
                self.err("E122", f"`.rad` takes (center, point on circle), got {len(args)} argument(s)", call.span)
                return None
            if args[0] is args[1]:
                self.err("E123", "`.rad(O, A)` needs two distinct points (a circle of radius 0 is degenerate)", call.span)
                return None
            lits = [LCenter(recv, args[0], span=call.extent or call.span),
                    LEq(("r", recv), ("d", args[1], args[0]), span=call.extent or call.span)]
        for l in lits:
            l.via = tuple(self.call_stack)
        return lits

    def invoke(self, md, call, recvs, args):
        if md.poisoned:
            return
        if len(args) != len(md.params):
            self.err("E122", f"`.{md.name}` takes {len(md.params)} argument(s), got {len(args)}", call.span,
                     [md.signature()])
            return
        for (k, pn), a in zip(md.params, args):
            if a.kind != k:
                self.err("E109", f"`.{md.name}`: `{a.name}` is a {a.kind} but parameter `{pn}` is a {k}", call.span,
                         [md.signature()])
                return
        if self.deps_stack:
            self.deps_stack[-1].add(md)
        if self.dry:
            label = f"{md.name}#dry"
        else:
            self.callcount[md.name] += 1
            label = f"{md.name}#{self.callcount[md.name]}"
        local = {pn: a for (k, pn), a in zip(md.params, args)}
        local.update(zip(md.rnames, recvs))
        sc = Scope(md.snapshot, local, label, methods=md.mtable)
        self.call_stack.append((md.name, call.extent or call.span))
        summarize = md.summary is not None and self.use_summaries and not self.dry
        if summarize:            
            outer, stage = self.sink, len(self.sink.records)
            self.sink = Sink()
        for st in md.body:
            self.exec_stmt(st, sc)
        if summarize:
            inner, self.sink = self.sink, outer
            lits = SUM.apply(md.summary, args, recvs, label)
            for l in lits:
                l.span = call.extent or call.span
                l.via = tuple(self.call_stack[:-1])       
            outer.clauses.append(Clause([lits], call.span))
            outer.shadows.append(Shadow(label, md.name, stage, list(args) + list(recvs),
                                        inner.objects, inner.clauses, call.span))
        self.call_stack.pop()

    
    def standalone(self, md):
        import types
        saved = (self.sink, self.call_stack, self.dry, self.callcount.copy(), self.deps_stack)
        self.sink, self.call_stack, self.dry, self.deps_stack = Sink(), [], 0, []
        try:
            sink = self.sink
            local, params, outs = {}, [], []
            for kind, n in md.params:
                o = self.new_obj(kind, n, md.span)
                local[n] = o
                params.append(o)
            for kind, n in zip(md.rkinds, md.rnames):
                o = self.new_obj(kind, n, md.span)
                local[n] = o
                outs.append(o)
            sink.objects.extend(params + outs)
            sink.records.append(Record(md.span, f"parameters and outputs of `.{md.name}`", "decl", 0, 0, 0, len(sink.objects)))
            sc = Scope(md.snapshot, local, f"{md.name}#chk", methods=md.mtable)
            for st in md.body:
                c0, o0 = len(sink.clauses), len(sink.objects)
                self.exec_stmt(st, sc)
                sink.records.append(Record(st.span, self.stmt_text(st), "decl" if isinstance(st, (A.Decl, A.TupleDecl)) else "constraint",
                                           c0, len(sink.clauses), o0, len(sink.objects)))
            return types.SimpleNamespace(objects=sink.objects, clauses=sink.clauses, records=sink.records,
                                         params=params, outs=outs, shadows=sink.shadows)
        finally:
            self.sink, self.call_stack, self.dry, cc, self.deps_stack = saved
            self.callcount.clear()
            self.callcount.update(cc)

    
    def define(self, m: A.MethodDef):
        bad = False
        if m.name in RESERVED_WORDS or m.name.startswith("_"):
            self.err("E104", f"`{m.name}` cannot be used as a method name", m.span)
            bad = True
        names = [(p.kind, p.name, p.span) for p in m.params + m.outs]
        seen = set()
        for _, n, sp in names:
            if not n.startswith("_") or n == "_":
                self.err("E107", f"method parameters must be scratch names like `_a`, not `{n}`", sp)
                bad = True
            elif n in seen:
                self.err("E102", f"parameter `{n}` appears twice", sp)
                bad = True
            seen.add(n)
        rkinds = tuple(p.kind for p in m.outs)
        key = (m.name, rkinds)
        dup = (len(rkinds) == 1 and (m.name, rkinds[0]) in BUILTIN) or key in self.methods
        if dup:
            self.err("E110", f"method `.{m.name}` for {', '.join(rkinds)} receivers is already defined", m.span,
                     ["built-in method" if key not in self.methods else f"defined at {self.methods[key].span}"])
        md = MethodDef(m.name, rkinds, [(p.kind, p.name) for p in m.params], tuple(p.name for p in m.outs),
                       m.body, dict(self.G), dict(self.methods), m.span, self.file)
        if bad:
            md.poisoned = True
        else:
            self.check_body(md, m)
            if not md.poisoned:
                md.summary = SUM.lookup(m)
        self.defined.append(md)
        if not dup:
            self.methods[key] = md

    def check_body(self, md, m):
        saved = (self.sink, self.call_stack)
        self.sink, self.call_stack = Sink(), []
        self.dry += 1
        self.deps_stack.append(set())
        n_err = len(self.d.errors)
        local = {n: self.new_obj(k, n, sp, True) for k, n, sp in
                 [(p.kind, p.name, p.span) for p in m.params + m.outs]}
        params = set(local)
        sc = Scope(md.snapshot, local, f"{md.name}#def", methods=md.mtable)
        for st in md.body:
            self.exec_stmt(st, sc)
        md.deps = self.deps_stack.pop()
        self.dry -= 1
        self.sink, self.call_stack = saved
        md.poisoned = len(self.d.errors) > n_err
        for n, o in local.items():
            if n in sc.used:
                continue
            if n in params:
                self.warn("W202", f"parameter `{n}` of `.{md.name}` is never used", o.span)
            else:
                self.warn("W201", f"scratch object `{n}` in `.{md.name}` is declared without any condition and never used", o.span,
                          ["a plain declaration adds nothing to the construction; give it a condition or remove it"])

    
    def find_module(self, name):
        for d in self.search:
            p = os.path.join(d, name + ".gmt")
            if os.path.isfile(p):
                return os.path.abspath(p)
        return None

    def load_module(self, name, span):
        path = self.find_module(name)
        if path is None:
            self.err("E125", f"cannot find module `{name}`", span,
                     ["searched: " + ", ".join(self.search), "add directories with -I or the GEOMT_PATH variable"])
            return None
        if path in self.loading:
            self.err("E111", f"cyclic import of module `{name}`", span)
            return None
        if path not in self.cache:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            self.sources[path] = text.splitlines()
            stmts = Parser(tokenize(text, path), self.d).program()
            sub = Elaborator(self.d, self.sources, self.search, path, True, self.cache, self.loading + (path,),
                             self.use_summaries)
            self.cache[path] = sub
            sub.run(stmts)
        return self.cache[path]

    def do_import(self, st):
        for it in st.items:
            mod = self.load_module(it.module.name, it.module.span)
            if mod is None:
                continue
            if it.names is None:
                chosen = list(mod.methods.values())
            else:
                chosen = []
                for r in it.names:
                    found = [m for (n, _), m in mod.methods.items() if n == r.name]
                    if not found:
                        have = sorted({n for (n, _) in mod.methods})
                        self.err("E124", f"module `{it.module.name}` has no method `{r.name}`", r.span,
                                 ["available: " + (", ".join(have) or "(none)")])
                    chosen += found
            deps, stack = set(), list(chosen)
            while stack:                                      
                for d in stack.pop().deps:
                    if d not in deps:
                        deps.add(d)
                        stack.append(d)
            deps -= set(chosen)
            for m in chosen:
                key = (m.name, m.rkinds)
                if (len(m.rkinds) == 1 and (m.name, m.rkinds[0]) in BUILTIN) or \
                        (key in self.methods and self.methods[key] is not m):
                    self.err("E110", f"cannot import `.{m.name}` ({m.rkind}): a method with that name and output kinds already exists",
                             st.span)
                else:
                    self.methods[key] = m
            names = sorted({f"{m.name}({m.rkind})" for m in chosen})
            dnames = sorted({f"{d.name}({d.rkind})" for d in deps})
            self.imports.append(ImportLog(it.module.name, mod.file, names, dnames, st.span))
            if dnames:
                self.d.info("I301", f"importing {', '.join(names)} from `{it.module.name}` also pulls in "
                                    f"dependencies: {', '.join(dnames)}", st.span,
                            ["dependencies stay private to the importer's namespace (hygienic)"])


def analyze(path, diags, search_paths=(), summaries=True):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    sources = {path: text.splitlines()}
    stmts = Parser(tokenize(text, path), diags).program()
    env = [p for p in os.environ.get("GEOMT_PATH", "").split(os.pathsep) if p]
    search = [os.path.dirname(os.path.abspath(path)), *search_paths, *env, STDLIB]
    el = Elaborator(diags, sources, search, path, summaries=summaries)
    el.run(stmts)
    return el.program(), sources

from __future__ import annotations
from . import ast as A
from .errors import ParseError, Diagnostics, Span

TYPEWORDS = {"point": "point", "points": "point", "line": "line", "lines": "line",
             "circle": "circle", "circles": "circle"}
KINDS = ("point", "line", "circle")
COMPARISONS = ("=", "!=", "<", ">", "<=", ">=")


class Parser:
    def __init__(self, toks, diags: Diagnostics):
        self.t, self.i, self.d = toks, 0, diags
        self.stmt_last = toks[0] if toks else None

    
    def peek(self, k=0):
        return self.t[min(self.i + k, len(self.t) - 1)]

    def next(self):
        tok = self.t[self.i]
        self.i = min(self.i + 1, len(self.t) - 1)
        return tok

    def is_sym(self, v, k=0):
        t = self.peek(k)
        return t.kind == "SYM" and t.value == v

    def accept(self, v):
        return self.next() if self.is_sym(v) else None

    def extent(self, start):
        last = self.t[max(self.i - 1, 0)].span
        if last.line < start.line:
            return None
        if last.line > start.line:
            return Span(start.file, start.line, start.col, last.end, last.line)
        if last.end <= start.col:
            return None
        return Span(start.file, start.line, start.col, last.end)

    @staticmethod
    def describe(tok):
        return {"EOF": "end of file", "NL": "end of line"}.get(tok.kind) or f"'{tok.value}'"

    def err(self, msg, tok=None, code="E002", notes=()):
        return ParseError(code, msg, (tok or self.peek()).span, notes)

    def expect(self, v, ctx=""):
        if self.is_sym(v):
            return self.next()
        raise self.err(f"expected '{v}'{ctx}, found {self.describe(self.peek())}")

    def name(self, what="a name"):
        t = self.peek()
        if t.kind != "NAME":
            raise self.err(f"expected {what}, found {self.describe(t)}")
        self.next()
        return A.Ref(t.value, t.span)

    def skip_nl(self):
        while self.peek().kind == "NL":
            self.next()

    def end_stmt(self):
        self.stmt_last = self.t[max(self.i - 1, 0)]
        t = self.peek()
        if t.kind == "NL":
            self.next(); return
        if t.kind == "EOF" or self.is_sym("}"):
            return
        notes = ["`;` only groups names after `->`; separate plain names with `,`, and put statements on separate lines "
                 "(also inside `{ }` blocks)"] if self.is_sym(";") else []
        raise self.err(f"unexpected {self.describe(t)} after statement", notes=notes)

    
    def skip_to_nl(self):
        while self.peek().kind not in ("NL", "EOF"):
            self.next()

    def skip_block(self):
        depth = 0
        while self.peek().kind != "EOF":
            if self.is_sym("{"):
                depth += 1
            elif self.is_sym("}"):
                depth -= 1
                if depth == 0:
                    self.next(); return
            self.next()

    def recover_top(self):
        self.skip_to_nl()
        save = self.i
        self.skip_nl()
        if self.is_sym("{"):          
            self.skip_block()
        else:
            self.i = save

    
    def program(self):
        out = []
        while True:
            self.skip_nl()
            if self.peek().kind == "EOF":
                return out
            try:
                out.append(self.statement(top=True))
            except ParseError as e:
                self.d.from_parse_error(e)
                self.recover_top()

    def statement(self, top):
        start = self.peek()
        node = self._statement(top)
        if isinstance(node, (A.Decl, A.TupleDecl, A.Constraint)):
            last, a = self.stmt_last.span, start.span
            node.extent = Span(a.file, a.line, a.col, last.end, last.line if last.line > a.line else 0)
        return node

    def _statement(self, top):
        t = self.peek()
        if t.kind == "NAME":
            if t.value in TYPEWORDS and self.is_sym(":", 1):
                return self.decl()
            if t.value == "method" and self.peek(1).kind == "NAME":
                if not top:
                    raise self.err("method definitions cannot be nested", t, "E003")
                return self.method_def()
            if t.value == "assert" and self.peek(1).kind == "NAME" and self.is_sym(":", 2):
                if not top:
                    raise self.err("assertions cannot be nested", t, "E003")
                return self.assert_def()
            if t.value == "import" and self.is_sym(":", 1):
                if not top:
                    raise self.err("imports are only allowed at the top level", t, "E003")
                return self.import_()
        if self.is_sym("(") and self.looks_like_tuple_decl():
            return self.tuple_decl()
        c = self.cond()
        self.end_stmt()
        return A.Constraint(c, t.span)

    def decl(self):
        kw = self.next()
        self.expect(":")
        items = [self.decl_item()]
        while self.accept(","):
            items.append(self.decl_item())
        self.end_stmt()
        return A.Decl(TYPEWORDS[kw.value], items, kw.span)

    def looks_like_tuple_decl(self):
        k = 1
        while True:
            t = self.peek(k)
            if not (t.kind == "NAME" and t.value in TYPEWORDS):
                return False
            k += 1
            if self.is_sym(",", k):
                k += 1
                continue
            return self.is_sym(")", k) and self.is_sym(":", k + 1) and k > 2

    def tuple_decl(self):
        lp = self.next()
        kinds = [TYPEWORDS[self.next().value]]
        while self.accept(","):
            kinds.append(TYPEWORDS[self.next().value])
        self.expect(")")
        self.expect(":")
        items = [self.tuple_item(len(kinds))]
        while self.accept(","):
            items.append(self.tuple_item(len(kinds)))
        self.end_stmt()
        return A.TupleDecl(kinds, items, lp.span)

    def name_tuple(self, n):
        self.expect("(", " to open the tuple of declared names")
        names = [self.name()]
        while self.accept(","):
            names.append(self.name())
        self.expect(")")
        if len(names) != n:
            raise self.err(f"expected {n} names in the tuple (one per declared kind), found {len(names)}")
        return names

    def tuple_item(self, n):
        t = self.peek()
        if not (self.is_sym(".") or (t.kind == "NAME" and self.is_sym(".", 1))):
            raise self.err("a tuple declaration takes a method call such as `.m(args) -> (g, X)`",
                           notes=["the call's receivers are the declared tuple; further conditions go in separate statements"])
        if t.kind == "NAME":
            raise self.err("in a tuple declaration the receivers are the declared names: write `.m(args) -> (g, X)`")
        call = self.call(None)
        if not self.is_sym("->"):
            raise self.err(f"expected '->' after the call, found {self.describe(self.peek())}",
                           notes=["a tuple declaration reads `(circle, point): .m(args) -> (g, X)`"])
        self.next()
        groups = [self.name_tuple(n)]
        while self.accept(";"):
            groups.append(self.name_tuple(n))
        return A.TupleItem(call, groups)

    def decl_item(self):
        t = self.peek()
        if t.kind == "NAME" and (self.peek(1).kind in ("NL", "EOF") or any(self.is_sym(s, 1) for s in (",", ";", "}"))):
            return A.DeclItem(None, [self.name()])
        spec = self.cond()
        if not self.is_sym("->"):
            raise self.err(f"expected '->' after the condition, found {self.describe(self.peek())}",
                           notes=["a constrained declaration reads `point: {l} -> C`"])
        self.next()
        names = [self.name()]
        while self.accept(";"):
            names.append(self.name())
        return A.DeclItem(spec, names)

    def param(self):
        t = self.peek()
        if t.kind != "NAME" or t.value not in KINDS:
            raise self.err(f"expected one of point/line/circle, found {self.describe(t)}")
        self.next()
        self.expect(".", " after the type")
        n = self.name("a scratch name like `_a`")
        return A.Param(t.value, n.name, n.span)

    def block(self, kw, what):
        self.skip_nl()
        self.expect("{", f" to open the {what} body")
        body = []
        while True:
            self.skip_nl()
            if self.accept("}"):
                return body
            if self.peek().kind == "EOF":
                raise self.err(f"unterminated {what} body: missing '}}'", kw)
            try:
                body.append(self.statement(top=False))
            except ParseError as e:
                self.d.from_parse_error(e)
                self.skip_to_nl()

    def assert_def(self):
        kw = self.next()
        name = self.name("an assertion name")
        self.expect(":")
        params = None
        if self.is_sym("("):
            self.next()
            params = []
            if not self.is_sym(")"):
                params.append(self.param())
                while self.accept(","):
                    params.append(self.param())
            self.expect(")")
        body = self.block(kw, "assertion")
        hyps = []
        save = self.i
        self.skip_nl()
        if self.accept("=>"):
            hyps, body = body, self.block(kw, "assertion")
        else:
            self.i = save
        self.end_stmt()
        return A.AssertDef(name.name, params, hyps, body, kw.span)

    def method_def(self):
        kw = self.next()
        mname = self.name("a method name")
        self.expect(":")
        self.expect("(")
        params = []
        if not self.is_sym(")"):
            params.append(self.param())
            while self.accept(","):
                params.append(self.param())
        self.expect(")")
        self.expect("->")
        if self.is_sym("("):
            lp = self.next()
            outs = [self.param()]
            while self.accept(","):
                outs.append(self.param())
            self.expect(")")
        else:
            outs = [self.param()]
        self.skip_nl()
        self.expect("{", " to open the method body")
        body = []
        while True:
            self.skip_nl()
            if self.accept("}"):
                break
            if self.peek().kind == "EOF":
                raise self.err("unterminated method body: missing '}'", kw)
            try:
                body.append(self.statement(top=False))
            except ParseError as e:
                self.d.from_parse_error(e)
                self.skip_to_nl()
        self.end_stmt()
        return A.MethodDef(mname.name, params, outs, body, kw.span)

    def import_(self):
        kw = self.next()
        self.expect(":")
        items = [self.import_item()]
        while self.accept(","):
            items.append(self.import_item())
        self.end_stmt()
        return A.Import(items, kw.span)

    def import_item(self):
        if self.accept("("):
            names = [self.name()]
            while self.accept(","):
                names.append(self.name())
            self.expect(")")
            self.expect("->", " (`(A, B) -> module`)")
            return A.ImportItem(names, self.name("a module name"))
        n = self.name("a module or method name")
        if self.accept("->"):
            return A.ImportItem([n], self.name("a module name"))
        return A.ImportItem(None, n)

    
    def cond(self):
        return self.or_()

    def or_(self):
        first = self.and_()
        items = [first]
        while self.accept("||"):
            items.append(self.and_())
        return first if len(items) == 1 else A.Or(items, first.span)

    def and_(self):
        first = self.not_()
        items = [first]
        while self.accept("&&"):
            items.append(self.not_())
        return first if len(items) == 1 else A.And(items, first.span)

    def not_(self):
        t = self.accept("!")
        return A.Not(self.not_(), t.span) if t else self.atom()

    def atom(self):
        t = self.peek()
        if self.is_sym("{"):
            self.next()
            names = [self.name()]
            while self.accept(","):
                names.append(self.name())
            self.expect("}")
            return A.Inc(names, t.span, self.extent(t.span))
        if self.is_sym("(") and self.looks_like_tuple_receiver():
            return self.tuple_call()
        if self.is_sym("("):
            save = self.i
            try:                                   
                return self.relation()
            except ParseError:
                self.i = save
            self.next()
            c = self.cond()
            self.expect(")")
            return c
        if self.is_sym("."):
            return self.call(None)
        if t.kind == "NAME" and self.is_sym(".", 1):
            return self.call(self.name())
        if t.kind in ("NUM", "NAME") or self.is_sym("-"):
            if t.kind == "NAME" and not self.is_sym("(", 1):
                raise self.err(f"expected a constraint, found the bare name `{t.value}`",
                               notes=["constraints look like `l.points(A,B)`, `dist(A,M) = dist(B,M)`, or `{l}`"])
            return self.relation()
        raise self.err(f"expected a constraint, found {self.describe(t)}")

    def looks_like_tuple_receiver(self):
        k = 1
        while True:
            if self.peek(k).kind != "NAME":
                return False
            k += 1
            if self.is_sym(",", k):
                k += 1
                continue
            return self.is_sym(")", k) and self.is_sym(".", k + 1) and k > 2

    def tuple_call(self):
        lp = self.next()
        recvs = [self.name()]
        while self.accept(","):
            recvs.append(self.name())
        self.expect(")")
        c = self.call(None)
        return A.Call(None, c.method, c.args, lp.span, recvs, self.extent(lp.span))

    def call(self, receiver):
        start = receiver.span if receiver else self.peek().span
        self.expect(".")
        m = self.name("a method name")
        self.expect("(", " after the method name")
        args = []
        if not self.is_sym(")"):
            args.append(self.arg())
            while self.accept(","):
                args.append(self.arg())
        self.expect(")")
        return A.Call(receiver, m.name, args, start, None, self.extent(start))

    def arg(self):
        t = self.accept("[")
        if not t:
            return self.name()
        items = [self.name()]
        while self.accept(","):
            items.append(self.name())
        self.expect("]")
        return A.Group(items, t.span)

    
    def relation(self):
        start = self.peek().span
        lhs = self.numexpr()
        t = self.peek()
        if not any(self.is_sym(o) for o in COMPARISONS):
            raise self.err(f"expected a comparison ('=', '!=', '<', '>', '<=', '>='), found {self.describe(t)}")
        self.next()
        rhs = self.numexpr()
        return A.Rel(t.value, lhs, rhs, t.span, self.extent(start))

    def numexpr(self):
        e = self.term()
        while self.is_sym("+") or self.is_sym("-"):
            op = self.next()
            e = A.BinOp(op.value, e, self.term(), op.span)
        return e

    def term(self):
        e = self.factor()
        while self.is_sym("*") or self.is_sym("/"):
            op = self.next()
            e = A.BinOp(op.value, e, self.factor(), op.span)
        return e

    def factor(self):
        t = self.accept("-")
        if t:
            return A.Neg(self.factor(), t.span)
        return self.primary()

    def primary(self):
        t = self.peek()
        if t.kind == "NUM":
            self.next()
            deg = bool(self.accept("°"))
            return A.NumLit(float(t.value), deg, t.span)
        if t.kind == "NAME" and self.is_sym("(", 1):
            self.next(); self.next()
            args = []
            if not self.is_sym(")"):
                args.append(self.name())
                while self.accept(","):
                    args.append(self.name())
            self.expect(")")
            return A.FuncCall(t.value, args, t.span)
        if self.is_sym("("):
            self.next()
            e = self.numexpr()
            self.expect(")")
            return e
        raise self.err(f"expected a number or a function call like dist(A,B), found {self.describe(t)}")

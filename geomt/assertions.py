from __future__ import annotations
import dataclasses, itertools, math, re, time
from dataclasses import dataclass, field
from types import SimpleNamespace

import numpy as np

from .ir import LInc, LCenter, LEq, LLt, LCol, LPerp, Record, show_lit
from . import realize as R
from .realize import Ctx, SIZE, Timeout, TOL, HIDDEN_GAP, lm, _item, _rows, _comp, _ev, _evg, _cosv, _unscale, \
    _must_differ, _line_embs, _scale_o

REL = 1e-7                  
WITNESS_TRIES = 14
MAX_COMBOS = 24             

T, F, U = True, False, None



def _walk_undefined(e, x, eps):
    t = e[0]
    if t == "a":
        a, v, b = e[1], e[2], e[3]
        return math.hypot(x[a] - x[v], x[a + 1] - x[v + 1]) < eps or math.hypot(x[b] - x[v], x[b + 1] - x[v + 1]) < eps
    if t == "neg":
        return _walk_undefined(e[1], x, eps)
    if t in "+-*/":
        return _walk_undefined(e[1], x, eps) or _walk_undefined(e[2], x, eps)
    return False


def lit_truth(l, off, x, L, S):
    tol = REL * max(1.0, S)
    if isinstance(l, LLt):
        ea, eb = _comp(l.a, off, L), _comp(l.b, off, L)
        if _walk_undefined(ea, x, tol) or _walk_undefined(eb, x, tol):
            return U
        d = _ev(eb, x) - _ev(ea, x)
        scale = REL * max(1.0, abs(_ev(ea, x)), abs(_ev(eb, x)))
        return bool(d > scale) if l.strict else bool(d >= -scale)
    it = _item(l, off, L)
    t = it[0]
    if t in (3, 4):
        if _walk_undefined(it[1], x, tol) or _walk_undefined(it[2], x, tol):
            return U
        va, vb = (_cosv(it[1], x)[0], _cosv(it[2], x)[0]) if t == 3 else (_ev(it[1], x), _ev(it[2], x))
        holds = bool(abs(va - vb) <= REL * max(1.0, abs(va), abs(vb)))
    else:
        r = max(abs(v) for v, _ in _rows(it, x))
        lim = {6: tol * max(1.0, S), 7: REL, 5: -1.0}.get(t, tol)
        holds = bool(r <= lim)
    return holds if l.pos else not holds


def _and(vals):
    out = T
    for v in vals:
        if v is F:
            return F
        if v is U:
            out = U
    return out


def _or(vals):
    out = F
    for v in vals:
        if v is T:
            return T
        if v is U:
            out = U
    return out



def _expr_objs(e, out):
    t = e[0]
    if t == "c":
        return
    if t in ("d", "a", "r"):
        out.extend(o for o in e[1:] if hasattr(o, "kind"))
    elif t == "neg":
        _expr_objs(e[1], out)
    else:
        _expr_objs(e[1], out)
        _expr_objs(e[2], out)


def lit_objs(l):
    if isinstance(l, LInc):
        return [l.p, l.c]
    if isinstance(l, LCenter):
        return [l.c, l.o]
    if isinstance(l, LCol):
        return [l.p, l.q, l.r]
    if isinstance(l, LPerp):
        return [l.l, l.m]
    out = []
    _expr_objs(l.a, out)
    _expr_objs(l.b, out)
    return out



class _Problem:
    def __init__(self, iface, wobjs, lits, L, seed):
        self.iface, self.wobjs, self.lits, self.L = iface, wobjs, lits, L
        objs = iface + wobjs
        self.ctx = Ctx(objs, [0] * len(objs), [(l, 0) for l in lits], seed, None, unit=L)
        self.s = self.ctx.system(0)
        self.s.pins = []                                   
        self.n0 = sum(SIZE[o.kind] for o in iface)
        self.ws = [R.SIZE[o.kind] for o in wobjs]

    def _separated(self, x, S):
        ctx, n0 = self.ctx, self.n0
        eps = REL * max(1.0, S)
        for kind, (A, B), w in (("point", ctx.pp, 2), ("line", ctx.lp, 2), ("circle", ctx.cp, 3)):
            if not len(A):
                continue
            m = ((A >= n0) | (B >= n0)) & (A + w <= len(x)) & (B + w <= len(x))
            if not m.any():
                continue
            a, b = A[m], B[m]
            if kind == "point":
                d = np.hypot(x[a] - x[b], x[a + 1] - x[b + 1])
            elif kind == "circle":
                d = np.sqrt((x[a] - x[b]) ** 2 + (x[a + 1] - x[b + 1]) ** 2 + (x[a + 2] - x[b + 2]) ** 2)
            else:
                X = x[None, :]
                d = np.linalg.norm(_line_embs(X, a)[0] - _line_embs(X, b)[0], axis=1)
            if (d < eps).any():
                return False
        return True

    def solve(self, sample_x, sample_off, S, deadline):
        s, n0, ctx = self.s, self.n0, self.ctx
        xi, k = np.zeros(n0), 0
        for o in self.iface:
            i, w = sample_off[o.id], SIZE[o.kind]
            xi[k:k + w] = sample_x[i:i + w]
            k += w
        undefined = False
        ev = lambda z, j: s.ev(z, j, 0.0, False, HIDDEN_GAP)
        free = np.arange(n0, s.n)
        for _ in range(WITNESS_TRIES):
            if deadline is not None and time.monotonic() > deadline:
                raise Timeout()
            xm = ctx.extend(xi, s.n, 0) if s.n > n0 else xi.copy()
            if s.n > n0:
                xm, _c = lm(ev, xm, free, 80)
            if s.eq_max(xm, False) > TOL * 10:
                continue
            if not self._separated(xm, S):
                continue
            v = _and(lit_truth(l, ctx.off, xm, self.L, S) for l in self.lits)
            if v is T:
                return T
            if v is U:
                undefined = True
        return U if undefined else F


@dataclass
class Context:
    desc: str                  
    objs: list                 
    off: dict                  
    samples: list              
    choices: object = None     
    free_ids: set = field(default_factory=set)    


@dataclass
class UnitResult:
    text: str
    line: int
    kind: str                  
    true: int = 0
    false: int = 0
    undef: int = 0


@dataclass
class AssertionResult:
    name: str
    span: object
    is_global: bool
    status: str = "undetermined"        
    reason: str = ""
    n: int = 0                          
    n_true: int = 0
    n_false: int = 0
    n_undef: int = 0
    units: list = field(default_factory=list)
    hyp: list = field(default_factory=list)
    cases: list = field(default_factory=list)     
    conditions: list = field(default_factory=list)
    fails_when: list = field(default_factory=list)
    sides: list = field(default_factory=list)     
    contexts: int = 0
    counterexample: str = ""            
    failing: list = field(default_factory=list)   
    free_refs: list = field(default_factory=list)  


class _Evaluator:
    def __init__(self, a, seed):
        self.a, self.seed = a, seed
        t = a.test
        self.clauses = list(t.clauses)
        self.wobjs = list(t.objects)
        self.wids = {o.id for o in self.wobjs}
        lits = [l for c in self.clauses for alt in c.alts for l in alt]
        absolute = any(isinstance(l, (LEq, LLt)) and l.absolute for l in lits)
        self.L = Ctx._unit([(l, 0) for l in lits]) if absolute else 1.0
        self.decl = sorted({i for (_, _, kind, c0, c1) in a.units if kind == "decl" for i in range(c0, c1)})
        self.has_w = bool(self.wobjs)
        self.cache = {}

    def _is_w(self, clause):
        return any(o.id in self.wids for alt in clause.alts for l in alt for o in lit_objs(l))

    def _problem(self, key, lits):
        if key not in self.cache:
            objs, seen = [], set()
            for l in lits:
                for o in lit_objs(l):
                    if o.id not in self.wids and o.id not in seen:
                        seen.add(o.id)
                        objs.append(o)
            ws = [o for o in self.wobjs if any(o.id == p.id for l in lits for p in lit_objs(l))]
            self.cache[key] = _Problem(objs, ws, lits, self.L, self.seed + len(self.cache))
        return self.cache[key]

    def holds(self, idx, xi, off, S, deadline):
        ground, wit = [], []
        for i in idx:
            (wit if self._is_w(self.clauses[i]) else ground).append(i)
        gv = _and(_or(_and(lit_truth(l, off, xi, self.L, S) for l in alt) for alt in self.clauses[i].alts)
                  for i in ground)
        if gv is F or not wit:
            return gv
        choices = [range(len(self.clauses[i].alts)) for i in wit]
        res = []
        for n, combo in enumerate(itertools.product(*choices)):
            if n >= MAX_COMBOS:
                break
            lits = [l for i, a in zip(wit, combo) for l in self.clauses[i].alts[a]]
            pr = self._problem((tuple(wit), combo), lits)
            v = pr.solve(xi, off, S, deadline)
            if v is T:
                res.append(T)
                break
            res.append(v)
        wv = _or(res)
        return _and([gv, wv])


def _internal(ctx_objs, off, x, L):
    if L == 1.0:
        return np.array(x, float)
    stub = SimpleNamespace(L0=1.0 / L, objs=ctx_objs, off=off)
    return _unscale(stub, x)


def evaluate(a, contexts, seed, deadline):
    ev = _Evaluator(a, seed)
    r = AssertionResult(a.name, a.span, a.is_global, hyp=list(a.hyp_text), contexts=len(contexts))
    r.units = [UnitResult(text, sp.line, kind) for (sp, text, kind, c0, c1) in a.units]
    case_rows = []                                       
    all_idx = list(range(len(ev.clauses)))
    for ctx in contexts:
        truth = []
        for x in ctx.samples:
            xi = _internal(ctx.objs, ctx.off, x, ev.L)
            S = _scale_o(ctx.objs, ctx.off, xi)
            try:
                whole = ev.holds(all_idx, xi, ctx.off, S, deadline)
                per = []
                for (sp, text, kind, c0, c1) in a.units:
                    if whole is T:
                        per.append(T)
                    elif not ev.has_w:
                        per.append(ev.holds(list(range(c0, c1)), xi, ctx.off, S, deadline))
                    else:
                        idx = sorted(set(ev.decl) | set(range(c0, c1)))
                        per.append(ev.holds(idx, xi, ctx.off, S, deadline))
            except Timeout:
                r.reason = "stopped at the time limit"
                return r
            truth.append(whole)
            for u, v in zip(r.units, per):
                if v is T:
                    u.true += 1
                elif v is F:
                    u.false += 1
                else:
                    u.undef += 1
            if whole is F and not r.counterexample:
                bad = [k for k, v in enumerate(per) if v is F] or list(range(len(a.units)))
                r.counterexample, r.failing, r.free_refs = _describe(ctx, x, xi, S, ev, a, bad)
        case_rows.append((ctx, truth))
        r.n += len(truth)
        r.n_true += sum(v is T for v in truth)
        r.n_false += sum(v is F for v in truth)
        r.n_undef += sum(v is U for v in truth)
    if r.n == 0:
        r.status, r.reason = "undetermined", r.reason or "no realization of the context to evaluate against"
    elif r.n_true and r.n_false:
        r.status = "partial"
        _case_table(r, case_rows)
        _sidedness(r, case_rows, a)
    elif r.n_false:
        r.status = "false"
        if r.n_undef:
            r.reason = f"undefined in {r.n_undef} of {r.n} sampled realizations"
    elif r.n_true and not r.n_undef:
        r.status = "forced"
    elif r.n_true:
        r.status = "undetermined"
        r.reason = f"true wherever it is defined, but undefined in {r.n_undef} of {r.n} sampled realizations"
    else:
        r.status, r.reason = "undetermined", "undefined in every sampled realization"
    return r


_STOP = r'\s(){}\[\],;:.=!&|<>+\-*/^#"°'          


def witness_form(text, name):
    return re.sub(rf"(?<![^{_STOP}]){re.escape(name)}(?![^{_STOP}])", "_" + name, text)


def _fmt_obj(o, x, i):
    if o.kind == "point":
        return f"{o.name}=({x[i]:.4g}, {x[i + 1]:.4g})"
    if o.kind == "line":
        return f"{o.name}: {math.cos(x[i]):.4g}x {math.sin(x[i]):+.4g}y = {x[i + 1]:.4g}"
    return f"{o.name}: circle, centre ({x[i]:.4g}, {x[i + 1]:.4g}), radius {math.exp(x[i + 2]):.4g}"


def _gap(l, off, xi, L):
    if not isinstance(l, (LInc, LCenter)) or not l.pos:
        return None
    return max(abs(v) for v, _ in _rows(_item(l, off, L), xi)) * L


def _describe(ctx, x, xi, S, ev, a, bad):
    named, first_stmt = [], {}
    for k in bad:
        sp, text, kind, c0, c1 = a.units[k]
        if kind != "test":
            continue
        for ci in range(c0, c1):
            for alt in ev.clauses[ci].alts:
                for l in alt:
                    for o in lit_objs(l):
                        if o.id in ev.wids or o.hidden or ctx.off.get(o.id) is None:
                            continue
                        if o.id not in first_stmt:
                            first_stmt[o.id] = text.strip()
                            named.append(o)
    objs = ", ".join(_fmt_obj(o, x, ctx.off[o.id]) for o in named
                     if ctx.off[o.id] + SIZE[o.kind] <= len(x))
    failing = []
    for k in bad:
        sp, text, kind, c0, c1 = a.units[k]
        if kind != "test":
            continue
        for ci in range(c0, c1):
            cl = ev.clauses[ci]
            if len(cl.alts) != 1 or ev._is_w(cl):
                continue
            for l in cl.alts[0]:
                if lit_truth(l, ctx.off, xi, ev.L, S) is F:
                    g = _gap(l, ctx.off, xi, ev.L)
                    failing.append(f"{show_lit(l)} fails" + (f" (off by {g:.4g})" if g is not None else ""))
    free = [(o.name, o.kind, first_stmt[o.id]) for o in named if o.id in ctx.free_ids]
    return objs, failing, free


def _case_table(r, case_rows):
    for ctx, truth in case_rows:
        ch = ctx.choices
        if ch is None or ch.n_types < 2 or not ch.groups or len(truth) != ch.n_samples:
            continue
        if not (any(v is T for v in truth) and any(v is F for v in truth)):
            continue
        var = ch.varying
        for i, v in enumerate(var):
            r.cases.append(f"L{i + 1} = order along {{{', '.join(v.names)}}}")
        head = ["#", "samples"] + [f"L{i + 1}" for i in range(len(var))] + ["assertion"]
        rows = []
        for i, (t, g) in enumerate(zip(ch.types, ch.groups)):
            k = sum(truth[j] is T for j in g)
            holds = "true" if k == len(g) else "false" if not any(truth[j] is T for j in g) else f"true in {k} of {len(g)}"
            rows.append([str(i + 1), str(t.count)] + t.cells + [holds])
        w = [max(len(h), *(len(rw[k]) for rw in rows)) for k, h in enumerate(head)]
        r.cases.append("  ".join(h.ljust(w[k]) for k, h in enumerate(head)))
        r.cases += ["  ".join(c.ljust(w[k]) for k, c in enumerate(rw)) for rw in rows]
        sup = [j for j, v in enumerate(truth) if v is T]
        conds, td = ch.explain(sup)
        if conds and td:
            r.conditions = conds
        conds, td = ch.explain([j for j, v in enumerate(truth) if v is F])
        if conds and td:
            r.fails_when = conds
        return


SIDE_MIN = 2                


def _sidedness(r, case_rows, a):
    for ctx, truth in case_rows:
        idx = [j for j, v in enumerate(truth) if v is not U]
        t = np.array([truth[j] is T for j in idx])
        if t.sum() < SIDE_MIN or (~t).sum() < SIDE_MIN or len(ctx.samples) != len(truth):
            continue
        pts = [o for o in ctx.objs if o.kind == "point" and not o.hidden]
        if len(pts) < 4:
            continue
        mention = {o.id for c in a.test.clauses for alt in c.alts for l in alt for o in lit_objs(l)}
        X = np.array([[[x[ctx.off[o.id]], x[ctx.off[o.id] + 1]] for o in pts] for x in (ctx.samples[j] for j in idx)])
        n = len(pts)
        ext = np.maximum(1e-9, np.abs(X - X.mean(axis=1, keepdims=True)).max(axis=(1, 2)))
        found = []
        for q, rr in itertools.combinations(range(n), 2):
            d = X[:, rr] - X[:, q]
            cr = d[:, None, 0] * (X[:, :, 1] - X[:, q, None, 1]) - d[:, None, 1] * (X[:, :, 0] - X[:, q, None, 0])
            sg = np.sign(cr) * (np.abs(cr) > 1e-7 * ext[:, None] ** 2)           
            for p_, s_ in itertools.combinations([k for k in range(n) if k not in (q, rr)], 2):
                prod = sg[:, p_] * sg[:, s_]
                if (prod == 0).any():
                    continue
                opp = prod < 0
                for same, atom in ((False, opp), (True, ~opp)):
                    if (atom == t).all():
                        ids = {pts[k].id for k in (p_, s_, q, rr)}
                        found.append((-len(ids & mention), pts[p_].name, pts[s_].name, pts[q].name, pts[rr].name, same))
        found.sort()
        seen = set()
        for _, pn, sn, qn, rn, same in found:
            key = (frozenset((pn, sn)), frozenset((qn, rn)))
            if key in seen:
                continue
            seen.add(key)
            r.sides.append(f"{pn} and {sn} lie on the {'same' if same else 'opposite'} side{'' if same else 's'} of line {qn}{rn}")
            if len(r.sides) >= 2:
                break
        return



def _shift_records(recs, do, dc, ds):
    return [dataclasses.replace(rc, o0=rc.o0 + do, o1=rc.o1 + do, c0=rc.c0 + dc, c1=rc.c1 + dc,
                                s0=rc.s0 + ds, s1=rc.s1 + ds) for rc in recs]


def _pseudo(program, a):
    hyp = a.hyp
    if a.is_global:
        objs = list(a.params) + list(hyp.objects)
        return SimpleNamespace(objects=objs, clauses=list(hyp.clauses),
                               records=_shift_records(hyp.records, len(a.params), 0, 0),
                               shadows=list(hyp.shadows))
    nr = len(program.records)
    shadows = list(program.shadows) + [dataclasses.replace(sh, stage=sh.stage + nr) for sh in hyp.shadows]
    return SimpleNamespace(objects=list(program.objects) + list(hyp.objects),
                           clauses=list(program.clauses) + list(hyp.clauses),
                           records=list(program.records) + _shift_records(hyp.records, len(program.objects),
                                                                          len(program.clauses), len(program.shadows)),
                           shadows=shadows)


def _from_result(desc, res):
    ctx = res.analysis[0]
    return Context(desc, ctx.objs, res.offsets, res.samples, res.choices, set(res.free_ids))


def contexts_for(program, a, branches, seed, attempts, samples, choices, deadline, discover=False):
    from .validate import stage_maps, branches_of
    plain = not a.hyp.clauses and not a.hyp.objects
    if not a.is_global and plain:
        ctxs = [_from_result(d, r) for d, r, _ in branches if r.status == "ok" and r.samples]
        return ctxs, ("" if ctxs else "the configuration has no realization")
    ps = _pseudo(program, a)
    if a.is_global and not ps.objects:
        return [Context("(no objects)", [], {}, [np.zeros(0)])], ""
    ostage, cstage = stage_maps(ps)
    brs, _ = branches_of(ps, cstage)
    out, bad = [], []
    for bi, (desc, lits) in enumerate(brs):
        res = R.solve_branch(ps.objects, ostage, lits, seed + 7000 + 1000 * bi, attempts, samples, choices,
                             deadline, ps.shadows, discover)
        if res.status == "ok" and res.samples:
            out.append(_from_result(desc, res))
        else:
            bad.append(res.status)
    if out:
        return out, ""
    why = "the hypotheses cannot hold in the configuration" if not a.is_global else "the hypotheses are inconsistent"
    return [], f"{why} ({bad[0] if bad else 'no branch'}); the assertion is vacuous"


def resolve_all(program, branches, seed, attempts, samples, choices, deadline, discover=False):
    out = []
    for a in program.assertions:
        try:
            ctxs, why = contexts_for(program, a, branches, seed, attempts, samples, choices, deadline, discover)
        except Timeout:
            r = AssertionResult(a.name, a.span, a.is_global, reason="stopped at the time limit", hyp=list(a.hyp_text))
            out.append(r)
            continue
        if not ctxs:
            r = AssertionResult(a.name, a.span, a.is_global, reason=why, hyp=list(a.hyp_text))
            r.units = [UnitResult(text, sp.line, kind) for (sp, text, kind, c0, c1) in a.units]
        else:
            r = evaluate(a, ctxs, seed, deadline)
        out.append(r)
    return out

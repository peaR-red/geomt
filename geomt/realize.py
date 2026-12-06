from __future__ import annotations
import itertools, math
from dataclasses import dataclass, field
import time
import numpy as np

from .ir import LInc, LCenter, LEq, LLt, LCol, LPerp, show_lit
from .facts import analyze_facts, compact_lines, keyer as fact_keyer

SIZE = {"point": 2, "line": 2, "circle": 3}
TOL = 1e-9
COINCIDE = 1e-7
WANT = 12
_E: dict = {}


class Timeout(Exception):
    pass


def _exp(s):
    return math.exp(max(-60.0, min(60.0, s)))


def _comb(ga, ca, gb, cb):
    out = {}
    for k, v in ga.items():
        out[k] = ca * v
    for k, v in gb.items():
        out[k] = out.get(k, 0.0) + cb * v
    return out


def _dist_g(x, a, b):
    dx, dy = x[a] - x[b], x[a + 1] - x[b + 1]
    h = math.hypot(dx, dy)
    if h < 1e-14 or a == b:
        return h, _E
    ux, uy = dx / h, dy / h
    return h, {a: ux, a + 1: uy, b: -ux, b + 1: -uy}


def _cos_g(x, p, v, q):
    ux, uy, wx, wy = x[p] - x[v], x[p + 1] - x[v + 1], x[q] - x[v], x[q + 1] - x[v + 1]
    nu, nw = math.hypot(ux, uy), math.hypot(wx, wy)
    den = nu * nw
    if den < 1e-14:
        return 1.0, _E
    c = max(-1.0, min(1.0, (ux * wx + uy * wy) / den))
    dux, duy = wx / den - c * ux / (nu * nu), wy / den - c * uy / (nu * nu)
    dwx, dwy = ux / den - c * wx / (nw * nw), uy / den - c * wy / (nw * nw)
    return c, {p: dux, p + 1: duy, q: dwx, q + 1: dwy, v: -(dux + dwx), v + 1: -(duy + dwy)}


def _evg(e, x):
    t = e[0]
    if t == "c":
        return e[1], _E
    if t == "d":
        return _dist_g(x, e[1], e[2])
    if t == "a":
        c, g = _cos_g(x, e[1], e[2], e[3])
        s = math.sqrt(max(1.0 - c * c, 1e-12))
        return math.acos(c), {k: -v / s for k, v in g.items()}
    if t == "r":
        v = _exp(x[e[1] + 2])
        return v, {e[1] + 2: v}
    if t == "neg":
        v, g = _evg(e[1], x)
        return -v, {k: -w for k, w in g.items()}
    va, ga = _evg(e[1], x)
    vb, gb = _evg(e[2], x)
    if t == "+":
        return va + vb, _comb(ga, 1.0, gb, 1.0)
    if t == "-":
        return va - vb, _comb(ga, 1.0, gb, -1.0)
    if t == "*":
        return va * vb, _comb(ga, vb, gb, va)
    den = vb if abs(vb) > 1e-12 else math.copysign(1e-12, vb if vb else 1.0)
    return va / den, _comb(ga, 1.0 / den, gb, -va / (den * den))


def _ev(e, x):
    return _evg(e, x)[0]


def _cosv(e, x):
    if e[0] == "c":
        return math.cos(e[1]), _E
    return _cos_g(x, e[1], e[2], e[3])


def _comp(e, off, L0):
    t = e[0]
    if t == "c":
        return ("c", e[1] / (L0 ** e[2]) if e[2] else e[1], e[2])
    if t == "d":
        return ("d", off[e[1].id], off[e[2].id])
    if t == "a":
        return ("a", off[e[1].id], off[e[2].id], off[e[3].id])
    if t == "r":
        return ("r", off[e[1].id])
    if t == "neg":
        return ("neg", _comp(e[1], off, L0))
    return (t, _comp(e[1], off, L0), _comp(e[2], off, L0))


def impossible(l):
    if not (isinstance(l, LEq) and l.cosform):
        return False
    return any(e[0] == "c" and not (-1e-12 <= e[1] <= math.pi + 1e-12) for e in (l.a, l.b))


def _item(l, off, L0):
    if isinstance(l, LInc):
        return (0 if l.c.kind == "line" else 1, off[l.p.id], off[l.c.id])
    if isinstance(l, LCenter):
        return (2, off[l.c.id], off[l.o.id])
    if isinstance(l, LCol):
        return (6, (off[l.p.id], off[l.q.id], off[l.r.id]), 0)
    if isinstance(l, LPerp):
        return (7, off[l.l.id], off[l.m.id])
    if impossible(l):
        return (5, 0, 0)
    return (3 if l.cosform else 4, _comp(l.a, off, L0), _comp(l.b, off, L0))


def _rows(it, x):
    t, a, b = it
    if t == 0:
        c, s = math.cos(x[b]), math.sin(x[b])
        return [(c * x[a] + s * x[a + 1] - x[b + 1], {a: c, a + 1: s, b: -s * x[a] + c * x[a + 1], b + 1: -1.0})]
    if t == 1:
        dx, dy = x[a] - x[b], x[a + 1] - x[b + 1]
        h = math.hypot(dx, dy)
        r = _exp(x[b + 2])
        if h < 1e-14:
            return [(h - r, {b + 2: -r})]
        ux, uy = dx / h, dy / h
        return [(h - r, {a: ux, a + 1: uy, b: -ux, b + 1: -uy, b + 2: -r})]
    if t == 2:
        return [(x[a] - x[b], {a: 1.0, b: -1.0}), (x[a + 1] - x[b + 1], {a + 1: 1.0, b + 1: -1.0})]
    if t == 5:
        return [(1.0, _E)]
    if t == 6:
        p, q, r = a
        ax, ay, bx, by = x[q] - x[p], x[q + 1] - x[p + 1], x[r] - x[p], x[r + 1] - x[p + 1]
        return [(ax * by - ay * bx, {p: x[q + 1] - x[r + 1], p + 1: x[r] - x[q], q: by, q + 1: -bx, r: -ay, r + 1: ax})]
    if t == 7:
        sn = math.sin(x[a] - x[b])
        return [(math.cos(x[a] - x[b]), {a: -sn, b: sn})]
    if t == 3:
        va, ga = _cosv(a, x)
        vb, gb = _cosv(b, x)
    else:
        va, ga = _evg(a, x)
        vb, gb = _evg(b, x)
    return [(va - vb, _comb(ga, 1.0, gb, -1.0))]


def gauge_pins(objs, off, absolute):
    def pick(kind):
        vis = [o for o in objs if o.kind == kind and not o.hidden]
        return vis or [o for o in objs if o.kind == kind]
    P, C, L = pick("point"), pick("circle"), pick("line")
    pins, anchor = [], None
    if P:
        i = off[P[0].id]
        pins += [(i, 0.0, False), (i + 1, 0.0, False)]
        anchor = "P"
    elif C:
        i = off[C[0].id]
        pins += [(i, 0.0, False), (i + 1, 0.0, False)]
        anchor = "C"
    elif L:
        pins.append((off[L[0].id] + 1, 0.0, False))
    if len(P) >= 2:
        pins.append((off[P[1].id] + 1, 0.0, False))
    elif L:
        pins.append((off[L[0].id], 0.0, False))
    elif anchor == "C" and len(C) >= 2:
        pins.append((off[C[1].id] + 1, 0.0, False))
    elif anchor == "P" and C:
        pins.append((off[C[0].id] + 1, 0.0, False))
    if not absolute:
        if len(P) >= 2:
            pins.append((off[P[1].id], 1.0, True))
        elif C:
            pins.append((off[C[0].id] + 2, 0.0, True))
    return pins


def _must_differ(o1, o2):
    if o1.hidden and o2.hidden:
        return o1.owner == o2.owner
    return not o1.hidden and not o2.hidden


def _line_emb(x, a):
    t, d = x[a], x[a + 1]
    return np.array([math.cos(2 * t), math.sin(2 * t), d * math.cos(t), d * math.sin(t)])


_AR: dict = {}


def _arange(o, k):
    a = _AR.get((o, k))
    if a is None:
        a = _AR[(o, k)] = np.arange(o, o + k)
        a.flags.writeable = False
    return a


def _line_embs(X, A):
    t, d = X[:, A], X[:, A + 1]
    return np.stack([np.cos(2 * t), np.sin(2 * t), d * np.cos(t), d * np.sin(t)], axis=-1)


@dataclass
class BranchResult:
    status: str = "inconsistent"
    nsol: int = 0
    dof: int | None = None
    dof_total: int | None = None
    max_residual: float = float("nan")
    issues: list = field(default_factory=list)
    blame: list = field(default_factory=list)
    facts: list = field(default_factory=list)
    fact_results: list = field(default_factory=list) 
    fact_lines: list = field(default_factory=list)
    realizations: list = field(default_factory=list)
    samples: list = field(default_factory=list)
    free_ids: set = field(default_factory=set)
    choices: object = None
    attempts: int = 0
    fail_stage: int | None = None
    scale: float = 1.0
    offsets: dict = field(default_factory=dict)
    analysis: object = None
    shadows: int = 0
    eliminated: int = 0
    lifted: int = 0
    disc_tries: int = 0
    discovered: int = 0
    implied: list = field(default_factory=list)
    pool: list = field(default_factory=list)
    special: list = field(default_factory=list)
    paths: object = None


def _offs(e, out):
    t = e[0]
    if t == "d":
        out += [e[1], e[2]]
    elif t == "a":
        out += [e[1], e[2], e[3]]
    elif t == "r":
        out.append(e[1])
    elif t == "neg":
        _offs(e[1], out)
    elif t in "+-*/":
        _offs(e[1], out); _offs(e[2], out)
    return out


def _unit_vec(th):
    return math.cos(th), math.sin(th)


def _curve_inter(c1, c2):
    if c1[0] == "circle" and c2[0] == "line":
        c1, c2 = c2, c1
    out = []
    if c1[0] == "line" and c2[0] == "line":
        a1, b1, d1 = c1[1]
        a2, b2, d2 = c2[1]
        det = a1 * b2 - a2 * b1
        if abs(det) > 1e-9:
            out.append(((d1 * b2 - d2 * b1) / det, (a1 * d2 - a2 * d1) / det))
    elif c1[0] == "line":
        a, b, d = c1[1]
        cx, cy, r = c2[1]
        h = a * cx + b * cy - d
        if abs(h) <= r:
            fx, fy, w = cx - h * a, cy - h * b, math.sqrt(max(r * r - h * h, 0.0))
            out += [(fx - w * b, fy + w * a), (fx + w * b, fy - w * a)]
    else:
        c1x, c1y, r1 = c1[1]
        c2x, c2y, r2 = c2[1]
        dd = math.hypot(c2x - c1x, c2y - c1y)
        if 1e-9 < dd <= r1 + r2 and dd >= abs(r1 - r2):
            a = (r1 * r1 - r2 * r2 + dd * dd) / (2 * dd)
            h = math.sqrt(max(r1 * r1 - a * a, 0.0))
            mx, my = c1x + a * (c2x - c1x) / dd, c1y + a * (c2y - c1y) / dd
            ux, uy = (c2x - c1x) / dd, (c2y - c1y) / dd
            out += [(mx - h * uy, my + h * ux), (mx + h * uy, my - h * ux)]
    return out


def _size(ctx, x):
    for visible_only in (True, False):
        P = np.array([[x[ctx.off[o.id]], x[ctx.off[o.id] + 1]] for o in ctx.objs
                      if o.kind == "point" and ctx.off[o.id] + 2 <= len(x) and not (visible_only and o.hidden)])
        if len(P) >= 2:
            d = P[:, None, :] - P[None, :, :]
            return float(np.sqrt((d ** 2).sum(-1)).max())
    rs = [_exp(x[ctx.off[o.id] + 2]) for o in ctx.objs if o.kind == "circle" and ctx.off[o.id] + 3 <= len(x)]
    return max(rs) if rs else 0.0


def _similar(ctx, x, f):
    y = np.array(x, float)
    lf = math.log(f)
    for o in ctx.objs:
        i = ctx.off[o.id]
        if i + SIZE[o.kind] > len(y):
            continue
        if o.kind == "point":
            y[i:i + 2] *= f
        elif o.kind == "line":
            y[i + 1] *= f
        else:
            y[i:i + 2] *= f
            y[i + 2] += lf
    return y


def _deg(e):
    t = e[0]
    if t == "c":
        return e[2]
    if t in ("d", "r"):
        return 1
    if t == "a":
        return 0
    if t == "neg":
        return _deg(e[1])
    da, db = _deg(e[1]), _deg(e[2])
    if da is None or db is None:
        return None
    if t in "+-":
        return da if da == db else None
    return da + db if t == "*" else da - db


def _has_var(e):
    if e[0] in ("d", "r", "a"):
        return True
    if e[0] == "c":
        return False
    return any(_has_var(q) for q in e[1:] if isinstance(q, tuple))


def _cval(e):
    t = e[0]
    if t == "c":
        return e[1], e[2]
    if t in ("d", "r", "a"):
        return None
    if t == "neg":
        v = _cval(e[1])
        return None if v is None else (-v[0], v[1])
    va, vb = _cval(e[1]), _cval(e[2])
    if va is None or vb is None:
        return None
    if t in "+-":
        return (va[0] + vb[0] if t == "+" else va[0] - vb[0], va[1]) if va[1] == vb[1] else None
    if t == "*":
        return va[0] * vb[0], va[1] + vb[1]
    return (va[0] / vb[0], va[1] - vb[1]) if vb[0] else None


def scale_free(lits):
    absl = [(i, l, st) for i, (l, st) in enumerate(lits) if getattr(l, "absolute", False)]
    if not absl:
        return lits, None
    parsed = {}
    for i, l, st in absl:
        if not (isinstance(l, LEq) and l.pos and not l.cosform):
            return lits, None
        for var, const in ((l.a, l.b), (l.b, l.a)):
            cv = _cval(const)
            if cv is not None and _has_var(var):
                break
        else:
            return lits, None
        if cv[1] != 1 or _deg(var) != 1:
            return lits, None
        parsed[i] = (st, var, cv[0])
    base = None
    for i in sorted(parsed, key=lambda i: parsed[i][0]):
        st, var, c = parsed[i]
        if var[0] in ("d", "r") and c > 0:
            base = i
            break
    if base is None:
        return lits, None
    _, var1, c1 = parsed[base]
    new, back = [], {}
    for i, (l, st) in enumerate(lits):
        if i == base:
            continue
        if i in parsed:
            _, var, c = parsed[i]
            nl = LEq(var, ("*", ("c", c / c1, 0), var1), True, False, False, span=l.span)
            back[id(nl)] = l
            new.append((nl, st))
        else:
            new.append((l, st))
    return new, (var1, c1, back)


class Ctx:
    def __init__(self, objs, ostage, lits, seed, deadline=None, unit=None):
        self.objs, self.ostage = list(objs), list(ostage)
        self.rng = np.random.default_rng(seed)
        self.deadline = deadline
        self.off, n = {}, 0
        for o in self.objs:
            self.off[o.id] = n
            n += SIZE[o.kind]
        self.n = n
        self.byid = {o.id: o for o in self.objs}
        
        self.nvars_upto = {}
        self.stage_of_obj_end = []
        acc = 0
        for o, s in zip(self.objs, self.ostage):
            acc += SIZE[o.kind]
            self.stage_of_obj_end.append((s, acc))
        absolute = any(isinstance(l, (LEq, LLt)) and l.absolute for l, _ in lits)
        self.absolute = absolute
        self.L0 = unit if unit is not None else (self._unit(lits) if absolute else 1.0)
        pos = [(l, s) for l, s in lits if l.pos]
        self.neg = [(l, s) for l, s in lits if not l.pos and not impossible(l)]
        self.pos = pos
        self.pos_items = [(_item(l, self.off, self.L0), s, l) for l, s in pos if not isinstance(l, LLt)]
        self.ineq_items = [((_comp(l.a, self.off, self.L0), _comp(l.b, self.off, self.L0)), l.strict, s, l)
                           for l, s in pos if isinstance(l, LLt)]
        self.neg_items = [(_item(l, self.off, self.L0), s, l) for l, s in self.neg]
        self.pins = gauge_pins(self.objs, self.off, absolute)
        
        self.angle_pairs = set()
        def walk_angles(e):
            if e[0] == "a":
                self.angle_pairs |= {frozenset((e[2], e[1])), frozenset((e[2], e[3]))}
            elif e[0] == "neg":
                walk_angles(e[1])
            elif e[0] in "+-*/":
                walk_angles(e[1]); walk_angles(e[2])
        for it, _, _ in self.pos_items + self.neg_items:
            if it[0] in (3, 4):
                walk_angles(it[1]); walk_angles(it[2])
        for (ea, eb), _, _, _ in self.ineq_items:
            walk_angles(ea); walk_angles(eb)
        
        def pairs(kind):
            os_ = [o for o in self.objs if o.kind == kind]
            out = [(self.off[p.id], self.off[q.id]) for p, q in itertools.combinations(os_, 2) if _must_differ(p, q)]
            if kind == "point":
                have = {frozenset(t) for t in out}
                out += [tuple(sorted(f)) for f in self.angle_pairs if f not in have and len(f) == 2]
            return (np.array([a for a, _ in out], int), np.array([b for _, b in out], int))
        self.pp, self.lp, self.cp = pairs("point"), pairs("line"), pairs("circle")
        self.cache = {}
        self.last_stage = max(list(ostage) + [st for _, st in lits], default=0)
        self.first_abs = min((st for l, st in lits if isinstance(l, (LEq, LLt)) and l.absolute), default=None)
        self._seed_tables()

    def _seed_tables(self):
        self.s_on, self.s_pts, self.s_cen, self.s_hint = {}, {}, {}, {}
        for l, st in self.pos:
            if isinstance(l, LInc):
                self.s_on.setdefault(l.p.id, []).append((l.c, st))
                self.s_pts.setdefault(l.c.id, []).append((l.p, st))
            elif isinstance(l, LCenter):
                self.s_cen.setdefault(l.c.id, []).append((l.o, st))
        byoff = {self.off[o.id]: o for o in self.objs}
        for it, st, _ in self.pos_items:
            if it[0] != 4:
                continue
            for mine, other in ((it[1], it[2]), (it[2], it[1])):
                if mine[0] == "d":
                    for a, b in ((mine[1], mine[2]), (mine[2], mine[1])):
                        self.s_hint.setdefault(a, []).append(("d", b, other, st))
                elif mine[0] == "r":
                    self.s_hint.setdefault(mine[1], []).append(("r", None, other, st))

    @staticmethod
    def _unit(lits):
        vals = []
        def walk(e):
            if e[0] == "c":
                if e[2] and e[1]:
                    vals.append(math.log(abs(e[1])) / e[2])
            elif e[0] in ("neg",):
                walk(e[1])
            elif e[0] in "+-*/":
                walk(e[1]); walk(e[2])
        for l, _ in lits:
            if isinstance(l, (LEq, LLt)) and l.absolute:
                walk(l.a); walk(l.b)
        return math.exp(float(np.median(vals))) if vals else 1.0

    def min_sep(self, x):
        n0, best = len(x), math.inf
        
        A, B = self.pp
        m = (A + 2 <= n0) & (B + 2 <= n0) if len(A) else np.zeros(0, bool)
        if m.any():
            best = min(best, float(np.hypot(x[A[m]] - x[B[m]], x[A[m] + 1] - x[B[m] + 1]).min()))
        A, B = self.cp
        m = (A + 3 <= n0) & (B + 3 <= n0) if len(A) else np.zeros(0, bool)
        if m.any():
            a, b = A[m], B[m]
            best = min(best, float(np.sqrt((x[a] - x[b]) ** 2 + (x[a + 1] - x[b + 1]) ** 2 + (x[a + 2] - x[b + 2]) ** 2).min()))
        A, B = self.lp
        m = (A + 2 <= n0) & (B + 2 <= n0) if len(A) else np.zeros(0, bool)
        if m.any():
            X = x[None, :]
            best = min(best, float(np.linalg.norm(_line_embs(X, A[m])[0] - _line_embs(X, B[m])[0], axis=1).min()))
        return best

    def check_time(self):
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise Timeout()

    def nvars(self, k):
        n = 0
        for s, acc in self.stage_of_obj_end:
            if s <= k:
                n = acc
        return n

    def system(self, k):
        if k not in self.cache:
            self.cache[k] = System(self, k)
        return self.cache[k]

    def extend(self, x_prev, nk, k=None):
        x = np.zeros(nk)
        n0 = len(x_prev)
        x[:n0] = x_prev
        placed = np.zeros(nk, bool)
        placed[:n0] = True
        rng = self.rng
        pts = [self.off[o.id] for o in self.objs if o.kind == "point" and self.off[o.id] + 2 <= n0]
        if pts:
            P = np.array([[x[a], x[a + 1]] for a in pts])
            cen, spread = P.mean(axis=0), max(0.5, float(np.abs(P - P.mean(axis=0)).max()) * 1.2)
        else:
            cen, spread = np.zeros(2), 1.5
        for o in self.objs:
            i = self.off[o.id]
            if i < n0 or i >= nk:
                continue
            if not (rng.random() < 0.25 and n0 > 0) and self._seed(o, x, placed, k, cen, spread):
                eps = 0.02 * spread
                if o.kind == "point":
                    x[i:i + 2] += rng.normal(0, eps, 2)
                elif o.kind == "line":
                    x[i] += rng.normal(0, 0.01)
                    x[i + 1] += rng.normal(0, eps)
                else:
                    x[i:i + 2] += rng.normal(0, eps, 2)
                    x[i + 2] += rng.normal(0, 0.02)
                placed[i:i + SIZE[o.kind]] = True
                continue
            if o.kind == "point":
                x[i:i + 2] = cen + rng.normal(0, spread, 2)
            elif o.kind == "line":
                th = rng.uniform(0, math.pi)
                q = cen + rng.normal(0, spread, 2)
                x[i], x[i + 1] = th, math.cos(th) * q[0] + math.sin(th) * q[1]
            else:
                x[i:i + 2] = cen + rng.normal(0, spread, 2)
                x[i + 2] = math.log(spread * rng.uniform(0.3, 1.6))
            placed[i:i + SIZE[o.kind]] = True
        return x

    def _curve(self, c, x):
        i = self.off[c.id]
        if c.kind == "line":
            return ("line", (math.cos(x[i]), math.sin(x[i]), x[i + 1]))
        return ("circle", (x[i], x[i + 1], _exp(x[i + 2])))

    def _hints(self, o, x, placed, k):
        out = []
        for kind, q, e, st in self.s_hint.get(self.off[o.id], []):
            if k is not None and st > k:
                continue
            refs = _offs(e, [])
            if q is not None and (q >= len(placed) or not placed[q]):
                continue
            if all(r < len(placed) and placed[r] for r in refs):
                v = _ev(e, x)
                if math.isfinite(v) and v > 1e-9:
                    out.append((q, v))
        return out

    def _pick(self, cand, x, placed, o):
        rng = self.rng
        if len(cand) > 1 and rng.random() < 0.8:
            P = [(x[self.off[q.id]], x[self.off[q.id] + 1]) for q in self.objs
                 if q.kind == "point" and q is not o and self.off[q.id] + 2 <= len(placed) and placed[self.off[q.id]]]
            far = [c for c in cand if all(abs(c[0] - p[0]) + abs(c[1] - p[1]) > 1e-7 * (1.0 + abs(p[0]) + abs(p[1]))
                                          for p in P)]
            if far:
                cand = far
        return cand[rng.integers(len(cand))]

    def _seed(self, o, x, placed, k, cen, spread):
        rng = self.rng
        ok = lambda ob, st: self.off[ob.id] < len(placed) and placed[self.off[ob.id]] and (k is None or st <= k)
        i = self.off[o.id]
        if o.kind == "point":
            curves = [c for c, st in self.s_on.get(o.id, []) if ok(c, st)]
            hints = self._hints(o, x, placed, k)
            if len(curves) >= 2:
                a, b = (rng.choice(len(curves), 2, replace=False) if len(curves) > 2 else (0, 1))
                cand = _curve_inter(self._curve(curves[a], x), self._curve(curves[b], x))
                if not cand:
                    return False
                x[i:i + 2] = self._pick(cand, x, placed, o)
                return True
            if len(curves) == 1:
                c = self._curve(curves[0], x)
                hc = [(q, v) for q, v in hints if q is not None]
                if hc:
                    q, v = hc[rng.integers(len(hc))]
                    cand = _curve_inter(c, ("circle", (x[q], x[q + 1], v)))
                    if cand:
                        x[i:i + 2] = self._pick(cand, x, placed, o)
                        return True
                return False
            hc = [(q, v) for q, v in hints if q is not None]
            if hc:
                q, v = hc[rng.integers(len(hc))]
                t = rng.uniform(0, 2 * math.pi)
                x[i:i + 2] = (x[q] + v * math.cos(t), x[q + 1] + v * math.sin(t))
                return True
            return False
        if o.kind == "line":
            ps = [p for p, st in self.s_pts.get(o.id, []) if ok(p, st)]
            if not ps:
                return False
            P = [(x[self.off[p.id]], x[self.off[p.id] + 1]) for p in ps]
            if len(P) >= 2:
                a, b = (0, 1) if (len(P) == 2 or rng.random() < 0.75) else rng.choice(len(P), 2, replace=False)
                dx, dy = P[b][0] - P[a][0], P[b][1] - P[a][1]
                if math.hypot(dx, dy) > 1e-9:
                    nx, ny = -dy, dx
                    th = math.atan2(ny, nx)
                    if th < 0:
                        th += math.pi
                    elif th >= math.pi:
                        th -= math.pi
                    x[i], x[i + 1] = th, math.cos(th) * P[a][0] + math.sin(th) * P[a][1]
                    return True
            th = rng.uniform(0, math.pi)
            x[i], x[i + 1] = th, math.cos(th) * P[0][0] + math.sin(th) * P[0][1]
            return True
        
        cs = [c for c, st in self.s_cen.get(o.id, []) if ok(c, st)]
        ps = [p for p, st in self.s_pts.get(o.id, []) if ok(p, st)]
        if cs:
            c = self.off[cs[0].id]
            x[i], x[i + 1] = x[c], x[c + 1]
            if ps:
                p = self.off[ps[rng.integers(len(ps))].id]
                r = math.hypot(x[p] - x[c], x[p + 1] - x[c + 1])
            else:
                hr = [v for q, v in self._hints(o, x, placed, k) if q is None]
                r = hr[0] if hr else spread * rng.uniform(0.3, 1.6)
            x[i + 2] = math.log(max(r, 1e-6))
            return True
        if len(ps) >= 3:
            A = [(x[self.off[p.id]], x[self.off[p.id] + 1]) for p in ps[:3]]
            (ax, ay), (bx, by), (cx, cy) = A
            dd = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
            if abs(dd) > 1e-9:
                ux = ((ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)) / dd
                uy = ((ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)) / dd
                x[i], x[i + 1] = ux, uy
                x[i + 2] = math.log(max(math.hypot(ax - ux, ay - uy), 1e-6))
                return True
        return False


def _side(e):
    if e[0] == "c":
        return (0, 0, 0, float(e[1]))
    if e[0] == "d":
        return (1, e[1], e[2], 0.0)
    if e[0] == "r":
        return (2, e[1], 0, 0.0)
    return None


class _Simple:
    def __init__(self, pairs, n):
        self.n, self.m = n, len(pairs)
        self.A = tuple(np.array([p[0][k] for p in pairs], float if k == 3 else int) for k in range(4))
        self.B = tuple(np.array([p[1][k] for p in pairs], float if k == 3 else int) for k in range(4))
        self.IA, self.IB = self._index(self.A), self._index(self.B)

    @staticmethod
    def _index(S):
        code, P, Q, V = S
        d = np.nonzero(code == 1)[0]
        r = np.nonzero(code == 2)[0]
        return d, P[d], P[d] + 1, Q[d], Q[d] + 1, r, P[r] + 2

    @staticmethod
    def _val(x, S, I, grad=False):
        v = S[3].copy()
        d, px, py, qx, qy, r, pr = I
        u = None
        if len(d):
            dx, dy = x[px] - x[qx], x[py] - x[qy]
            h = np.hypot(dx, dy)
            v[d] = h
            if grad:
                ok = h > 1e-14
                hs = np.where(ok, h, 1.0)
                u = (np.where(ok, dx / hs, 0.0), np.where(ok, dy / hs, 0.0))
        e = None
        if len(r):
            e = np.exp(np.clip(x[pr], -60.0, 60.0))
            v[r] = e
        return v, (u, e)

    @staticmethod
    def _acc(J, I, g, sign):
        d, px, py, qx, qy, r, pr = I
        u, e = g
        if u is not None:
            ux, uy = u[0] * sign, u[1] * sign
            J[d, px] += ux
            J[d, py] += uy
            J[d, qx] -= ux
            J[d, qy] -= uy
        if e is not None:
            J[r, pr] += sign * e

    def eq(self, x, jac):
        va, ga = self._val(x, self.A, self.IA, jac)
        vb, gb = self._val(x, self.B, self.IB, jac)
        r = va - vb
        if not jac:
            return r, None
        J = np.zeros((self.m, self.n))
        self._acc(J, self.IA, ga, 1.0)
        self._acc(J, self.IB, gb, -1.0)
        return r, J

    def hinge(self, x, mu, jac):
        va, ga = self._val(x, self.A, self.IA, jac)
        vb, gb = self._val(x, self.B, self.IB, jac)
        d = va - vb + mu * np.maximum(1.0, np.maximum(np.abs(va), np.abs(vb)))
        act = d > 0
        r = np.where(act, d, 0.0)
        if not jac:
            return r, None
        J = np.zeros((self.m, self.n))
        self._acc(J, self.IA, ga, 1.0)
        self._acc(J, self.IB, gb, -1.0)
        J[~act] = 0.0
        return r, J


class _Prog:
    def __init__(self, rows, n):
        self.n = n
        self.key, self.nodes = {}, []
        self.ra, self.rb = [], []
        for ea, eb, cos in rows:
            self.ra.append(self._node(ea, cos))
            self.rb.append(self._node(eb, cos))
        self.ra, self.rb = np.array(self.ra, int), np.array(self.rb, int)
        N = len(self.nodes)
        level = [0] * N
        for i, nd in enumerate(self.nodes):
            if nd[0] in "+-*/" or nd[0] == "neg":
                level[i] = 1 + max(level[c] for c in nd[1:])
        by = {}
        for i, nd in enumerate(self.nodes):
            by.setdefault((level[i], nd[0]), []).append(i)
        self.N = N
        self.groups = []
        for (lv, kind), ids in sorted(by.items(), key=lambda kv: kv[0][0]):
            ids = np.array(ids, int)
            nds = [self.nodes[i] for i in ids]
            cols = tuple(np.array([nd[k] for nd in nds], float if kind == "c" else int) for k in range(1, len(nds[0])))
            self.groups.append((kind, ids, cols))

    def _node(self, e, cos):
        t = e[0]
        if t == "c":
            key = ("c", math.cos(e[1]) if cos else float(e[1]))
        elif t == "a":
            key = ("ac" if cos else "a", e[1], e[2], e[3])
        elif t in ("d", "r"):
            key = (t,) + tuple(e[1:])
        elif t == "neg":
            key = ("neg", self._node(e[1], False))
        else:
            key = (t, self._node(e[1], False), self._node(e[2], False))
        i = self.key.get(key)
        if i is None:
            i = self.key[key] = len(self.nodes)
            self.nodes.append(key)
        return i

    def _eval(self, x, jac):
        V = np.zeros(self.N)
        G = np.zeros((self.N, self.n)) if jac else None
        for kind, ids, cols in self.groups:
            if kind == "c":
                V[ids] = cols[0]
            elif kind == "d":
                a, b = cols
                dx, dy = x[a] - x[b], x[a + 1] - x[b + 1]
                h = np.hypot(dx, dy)
                V[ids] = h
                if jac:
                    ok = h > 1e-14
                    hs = np.where(ok, h, 1.0)
                    ux, uy = np.where(ok, dx / hs, 0.0), np.where(ok, dy / hs, 0.0)
                    G[ids, a], G[ids, a + 1], G[ids, b], G[ids, b + 1] = ux, uy, -ux, -uy
            elif kind == "r":
                c, = cols
                e = np.exp(np.clip(x[c + 2], -60.0, 60.0))
                V[ids] = e
                if jac:
                    G[ids, c + 2] = e
            elif kind in ("a", "ac"):
                p, v, q = cols
                ux, uy, wx, wy = x[p] - x[v], x[p + 1] - x[v + 1], x[q] - x[v], x[q + 1] - x[v + 1]
                nu, nw = np.hypot(ux, uy), np.hypot(wx, wy)
                den = nu * nw
                ok = den >= 1e-14
                ds = np.where(ok, den, 1.0)
                c = np.where(ok, np.clip((ux * wx + uy * wy) / ds, -1.0, 1.0), 1.0)
                if kind == "ac":
                    V[ids] = c
                else:
                    V[ids] = np.arccos(c)
                if jac:
                    nu2, nw2 = np.where(ok, nu * nu, 1.0), np.where(ok, nw * nw, 1.0)
                    dux, duy = wx / ds - c * ux / nu2, wy / ds - c * uy / nu2
                    dwx, dwy = ux / ds - c * wx / nw2, uy / ds - c * wy / nw2
                    parts = [dux, duy, dwx, dwy, -(dux + dwx), -(duy + dwy)]
                    if kind == "a":
                        sq = np.sqrt(np.maximum(1.0 - c * c, 1e-12))
                        parts = [-pt / sq for pt in parts]
                    parts = [np.where(ok, pt, 0.0) for pt in parts]
                    for col, pt in zip((p, p + 1, q, q + 1, v, v + 1), parts):
                        G[ids, col] = pt
            elif kind == "neg":
                a, = cols
                V[ids] = -V[a]
                if jac:
                    G[ids] = -G[a]
            else:
                a, b = cols
                va, vb = V[a], V[b]
                if kind == "+":
                    V[ids] = va + vb
                    if jac:
                        G[ids] = G[a] + G[b]
                elif kind == "-":
                    V[ids] = va - vb
                    if jac:
                        G[ids] = G[a] - G[b]
                elif kind == "*":
                    V[ids] = va * vb
                    if jac:
                        G[ids] = vb[:, None] * G[a] + va[:, None] * G[b]
                else:
                    den = np.where(np.abs(vb) > 1e-12, vb, np.copysign(1e-12, np.where(vb != 0, vb, 1.0)))
                    V[ids] = va / den
                    if jac:
                        G[ids] = (1.0 / den)[:, None] * G[a] + (-va / (den * den))[:, None] * G[b]
        return V, G

    def eq(self, x, jac):
        V, G = self._eval(x, jac)
        r = V[self.ra] - V[self.rb]
        return (r, G[self.ra] - G[self.rb]) if jac else (r, None)

    def hinge(self, x, mu, jac):
        V, G = self._eval(x, jac)
        va, vb = V[self.ra], V[self.rb]
        d = va - vb + mu * np.maximum(1.0, np.maximum(np.abs(va), np.abs(vb)))
        act = d > 0
        r = np.where(act, d, 0.0)
        if not jac:
            return r, None
        J = G[self.ra] - G[self.rb]
        J[~act] = 0.0
        return r, J


class System:
    def __init__(self, ctx: Ctx, k):
        self.ctx, self.k = ctx, k
        self._pin_cache = {}
        n = self.n = ctx.nvars(k)
        self.items = [(it, l) for it, s, l in ctx.pos_items if s <= k]
        self.negs = [(it, l) for it, s, l in ctx.neg_items if s <= k]
        self.pins = [(i, v, sc) for i, v, sc in ctx.pins if i < n]
        self.ineq = [(ea, eb, strict, l) for (ea, eb), strict, st, l in ctx.ineq_items if st <= k]
        arr = lambda t: (np.array([it[1] for it, _ in self.items if it[0] == t], int),
                         np.array([it[2] for it, _ in self.items if it[0] == t], int))
        self.g0, self.g1, self.g2 = arr(0), arr(1), arr(2)
        self.n5 = sum(1 for it, _ in self.items if it[0] == 5)
        i6 = [it[1] for it, _ in self.items if it[0] == 6]
        self.g6 = tuple(np.array([t[k] for t in i6], int) for k in range(3))
        self.g7 = arr(7)
        sc4 = [it for it, _ in self.items if it[0] in (3, 4)]
        simple = [(it, (_side(it[1]), _side(it[2]))) for it in sc4 if it[0] == 4]
        fast = [pr for it, pr in simple if pr[0] is not None and pr[1] is not None]
        self.simple_eq = _Simple(fast, n) if fast else None
        fast_ids = {id(it) for it, pr in simple if pr[0] is not None and pr[1] is not None}
        self.sc = [it for it in sc4 if id(it) not in fast_ids]
        sine = [(ea, eb, strict, l) for ea, eb, strict, l in self.ineq]
        fi = [((_side(ea), _side(eb)), (ea, eb, strict, l)) for ea, eb, strict, l in sine]
        self.simple_ineq = _Simple([p for p, _ in fi if p[0] is not None and p[1] is not None], n) \
            if any(p[0] is not None and p[1] is not None for p, _ in fi) else None
        self.slow_ineq = [q for p, q in fi if p[0] is None or p[1] is None]
        
        self.prog_eq = _Prog([(it[1], it[2], it[0] == 3) for it in self.sc], n) if len(self.sc) >= PROG_MIN else None
        self.prog_in = _Prog([(ea, eb, False) for ea, eb, _, _ in self.slow_ineq], n) \
            if len(self.slow_ineq) >= PROG_MIN else None

        def cut(pr, w):
            A, B = pr
            m = (A + w <= n) & (B + w <= n) if len(A) else np.zeros(0, bool)
            return A[m], B[m]
        self.PP, self.LP, self.CP = cut(ctx.pp, 2), cut(ctx.lp, 2), cut(ctx.cp, 3)
        hid = {ctx.off[o.id] for o in ctx.objs if o.hidden}
        def only_hidden(pr):
            A, B = pr
            keep = np.array([int(a) in hid and int(b) in hid for a, b in zip(A, B)], bool)
            return (A[keep], B[keep])
        self.PPh, self.LPh, self.CPh = only_hidden(self.PP), only_hidden(self.LP), only_hidden(self.CP)
        self._m_eq = (len(self.g0[0]) + len(self.g1[0]) + 2 * len(self.g2[0]) + len(self.g6[0]) + len(self.g7[0])
                      + self.n5 + (self.simple_eq.m if self.simple_eq is not None else 0) + len(self.sc))

    
    def _eq(self, x, jac):
        n = self.n
        rs = []
        J = np.zeros((self._m_eq, n)) if jac else None
        o = 0
        P, C = self.g0
        if len(P):
            c, s_ = np.cos(x[C]), np.sin(x[C])
            rs.append(c * x[P] + s_ * x[P + 1] - x[C + 1])
            if jac:
                ar = _arange(o, len(P))
                J[ar, P], J[ar, P + 1], J[ar, C], J[ar, C + 1] = c, s_, -s_ * x[P] + c * x[P + 1], -1.0
            o += len(P)
        P, C = self.g1
        if len(P):
            dx, dy = x[P] - x[C], x[P + 1] - x[C + 1]
            h = np.hypot(dx, dy)
            e = np.exp(np.clip(x[C + 2], -60.0, 60.0))
            rs.append(h - e)
            if jac:
                hs = np.where(h > 1e-14, h, 1.0)
                ux, uy = np.where(h > 1e-14, dx / hs, 0.0), np.where(h > 1e-14, dy / hs, 0.0)
                ar = _arange(o, len(P))
                J[ar, P], J[ar, P + 1], J[ar, C], J[ar, C + 1], J[ar, C + 2] = ux, uy, -ux, -uy, -e
            o += len(P)
        A, B = self.g2
        if len(A):
            for d in (0, 1):
                rs.append(x[A + d] - x[B + d])
                if jac:
                    ar = _arange(o, len(A))
                    J[ar, A + d], J[ar, B + d] = 1.0, -1.0
                o += len(A)
        P, Q, R = self.g6
        if len(P):
            ax, ay, bx, by = x[Q] - x[P], x[Q + 1] - x[P + 1], x[R] - x[P], x[R + 1] - x[P + 1]
            rs.append(ax * by - ay * bx)
            if jac:
                ar = _arange(o, len(P))
                J[ar, P], J[ar, P + 1], J[ar, Q], J[ar, Q + 1], J[ar, R], J[ar, R + 1] = \
                    x[Q + 1] - x[R + 1], x[R] - x[Q], by, -bx, -ay, ax
            o += len(P)
        A, B = self.g7
        if len(A):
            d = x[A] - x[B]
            rs.append(np.cos(d))
            if jac:
                ar = _arange(o, len(A))
                J[ar, A], J[ar, B] = -np.sin(d), np.sin(d)
            o += len(A)
        if self.n5:
            rs.append(np.ones(self.n5))
            o += self.n5
        if self.simple_eq is not None:
            r_, J_ = self.simple_eq.eq(x, jac)
            rs.append(r_)
            if jac:
                J[o:o + len(r_)] = J_
            o += len(r_)
        if self.prog_eq is not None:
            r_, J_ = self.prog_eq.eq(x, jac)
            rs.append(r_)
            if jac:
                J[o:o + len(r_)] = J_
        elif self.sc:
            R = []
            for i, it in enumerate(self.sc):
                (r, g), = _rows(it, x)
                R.append(r)
                if jac:
                    for kk, vv in g.items():
                        J[o + i, kk] = vv
            rs.append(np.array(R))
        r = np.concatenate(rs) if rs else np.zeros(0)
        return r, J

    
    def ev(self, x, jac=False, delta=0.0, scale_pin=True, dh=0.0):
        n = self.n
        r, J = self._eq(x, jac)
        pc = self._pin_cache.get(scale_pin)
        if pc is None:
            pr = [(i, v) for i, v, sc in self.pins if scale_pin or not sc]
            if pr:
                idx = np.array([i for i, _ in pr]); val = np.array([v for _, v in pr])
                Jp = np.zeros((len(pr), n)); Jp[np.arange(len(pr)), idx] = 1.0
                pc = (idx, val, Jp)
            else:
                pc = ()
            self._pin_cache[scale_pin] = pc
        rs, Js = [r], [J]
        if pc:
            idx, val, Jp = pc
            rs.append(x[idx] - val)
            if jac:
                Js.append(Jp)
        if self.ineq:
            ri, Ji = self._ineq(x, delta, jac)
            rs.append(ri)
            if jac:
                Js.append(Ji)
        if delta > 0 or dh > 0:
            hr, hj = self._hinges(x, delta if delta > 0 else dh, jac, hidden_only=delta <= 0)
            rs.append(hr)
            if jac:
                Js.append(hj)
            for it, l in (self.negs if delta > 0 else ()):
                rows = _rows(it, x)
                m = math.sqrt(sum(rr * rr for rr, _ in rows))
                if m < delta:
                    rs.append(np.array([delta - m]))
                    if jac:
                        g = np.zeros((1, n))
                        for rr, gr in rows:
                            for kk, vv in gr.items():
                                g[0, kk] -= (rr / m if m > 1e-14 else 1.0) * vv
                        Js.append(g)
        r = np.concatenate(rs)
        return (r, np.vstack(Js)) if jac else (r, None)

    def _ineq(self, x, mu, jac):
        rs, Js = [], []
        if self.simple_ineq is not None:
            r_, J_ = self.simple_ineq.hinge(x, mu, jac)
            rs.append(r_)
            if jac:
                Js.append(J_)
        if self.prog_in is not None:
            r_, J_ = self.prog_in.hinge(x, mu, jac)
            rs.append(r_)
            if jac:
                Js.append(J_)
        elif self.slow_ineq:
            R, G = [], []
            for ea, eb, _, _ in self.slow_ineq:
                va, ga = _evg(ea, x)
                vb, gb = _evg(eb, x)
                d = va - vb + mu * max(1.0, abs(va), abs(vb))
                R.append(d if d > 0 else 0.0)
                if jac:
                    G.append(_comb(ga, 1.0, gb, -1.0) if d > 0 else _E)
            rs.append(np.array(R))
            if jac:
                J = np.zeros((len(R), self.n))
                for i, g in enumerate(G):
                    for kk, vv in g.items():
                        J[i, kk] = vv
                Js.append(J)
        return np.concatenate(rs), (np.vstack(Js) if jac else None)

    def eqpin_jac(self, x):
        J = self._eq(x, True)[1]
        pr = [i for i, _, _ in self.pins]
        if pr:
            Jp = np.zeros((len(pr), self.n)); Jp[np.arange(len(pr)), pr] = 1.0
            J = np.vstack([J, Jp])
        return J

    def _hinges(self, x, delta, jac, hidden_only=False):
        n = self.n
        blocks = []

        def prep(kind, A, B, D):
            d = np.linalg.norm(D, axis=1)
            act = np.nonzero(d < delta)[0]
            if len(act):
                blocks.append((kind, A, B, D, d, act))

        A, B = self.PPh if hidden_only else self.PP
        if len(A):
            prep(0, A, B, np.stack([x[A] - x[B], x[A + 1] - x[B + 1]], 1))
        A, B = self.CPh if hidden_only else self.CP
        if len(A):
            prep(1, A, B, np.stack([x[A] - x[B], x[A + 1] - x[B + 1], x[A + 2] - x[B + 2]], 1))
        A, B = self.LPh if hidden_only else self.LP
        if len(A):
            X = x[: n][None, :]
            prep(2, A, B, _line_embs(X, A)[0] - _line_embs(X, B)[0])
        if not blocks:
            return np.zeros(0), np.zeros((0, n))
        m = sum(len(b[5]) for b in blocks)
        r = np.empty(m)
        J = np.zeros((m, n)) if jac else None
        o = 0
        for kind, A, B, D, d, act in blocks:
            k = len(act)
            r[o:o + k] = delta - d[act]
            if jac:
                big = d[act, None] > 1e-12
                u = np.where(big, D[act] / np.where(big, d[act, None], 1.0), np.eye(D.shape[1])[0])
                ar = _arange(o, k)
                if kind == 2:
                    for idx, sgn in ((A[act], -1.0), (B[act], 1.0)):
                        t, dd = x[idx], x[idx + 1]
                        dth = np.stack([-2 * np.sin(2 * t), 2 * np.cos(2 * t), -dd * np.sin(t), dd * np.cos(t)], 1)
                        ddd = np.stack([np.zeros_like(t), np.zeros_like(t), np.cos(t), np.sin(t)], 1)
                        J[ar, idx] = sgn * (u * dth).sum(1)
                        J[ar, idx + 1] = sgn * (u * ddd).sum(1)
                else:
                    for jj in range(2 if kind == 0 else 3):
                        J[ar, A[act] + jj], J[ar, B[act] + jj] = -u[:, jj], u[:, jj]
            o += k
        return r, J

    def eq_jac(self, x):
        return self._eq(x, True)[1]

    def eq_max(self, x, scale_pin=True):
        r, _ = self.ev(x, False, 0.0, scale_pin)
        return float(np.max(np.abs(r))) if len(r) else 0.0


def lm(ev, x0, free, iters=100, stall_limit=6, blow=None):
    x = np.array(x0, float)
    r, _ = ev(x, False)
    c = float(r @ r)
    lam, stall, hist = 1e-3, 0, [c]
    carry = None
    for _ in range(iters):
        if c < 1e-28 or len(r) == 0:
            break
        r, J = carry if carry is not None else ev(x, True)
        carry = None
        Jf = J[:, free]
        g, H = Jf.T @ r, Jf.T @ Jf
        dg = np.maximum(np.diag(H), 1e-9)
        ok = False
        nd = len(dg)
        for _k in range(12):
            try:
                Hd = H.copy()
                Hd.reshape(-1)[::nd + 1] += lam * dg
                dx = np.linalg.solve(Hd, -g)
            except np.linalg.LinAlgError:
                lam *= 10
                continue
            xn = x.copy()
            xn[free] += dx
            
            rn, Jn = ev(xn, True) if _k == 0 else ev(xn, False)
            cn = float(rn @ rn)
            if np.isfinite(cn) and cn < c:
                gain = (c - cn) / c
                x, c, ok = xn, cn, True
                if Jn is not None:
                    carry = (rn, Jn)
                lam = max(lam / 3, 1e-12)
                break
            lam *= 4
        if not ok:
            break
        stall = stall + 1 if gain < 1e-6 and c > 1e-24 else 0
        if stall >= stall_limit:
            break
        if blow is not None and c > 1e-24 and float(np.max(np.abs(x))) > blow:
            break
        hist.append(c)
        if len(hist) > 25 and c > 0.6 * hist[-26] and c > 1e-16 and stall_limit <= 6:
            break
    return x, c


TIERS = [(0.05, True), (0.05, True), (0.01, True), (0.002, True), (0.0, True), (0.0, False)]


def _scale(ctx, x):
    P = np.array([[x[ctx.off[o.id]], x[ctx.off[o.id] + 1]] for o in ctx.objs if o.kind == "point" and ctx.off[o.id] + 2 <= len(x)])
    if len(P) < 2:
        return 1.0
    d = P[:, None, :] - P[None, :, :]
    return max(1.0, float(np.sqrt((d ** 2).sum(-1)).max()))


def _closest(sys_, x):
    best = math.inf
    A, B = sys_.PP
    if len(A):
        best = min(best, float(np.hypot(x[A] - x[B], x[A + 1] - x[B + 1]).min()))
    A, B = sys_.CP
    if len(A):
        best = min(best, float(np.sqrt((x[A] - x[B]) ** 2 + (x[A + 1] - x[B + 1]) ** 2 + (x[A + 2] - x[B + 2]) ** 2).min()))
    A, B = sys_.LP
    if len(A):
        X = x[: sys_.n]
        best = min(best, float(np.linalg.norm(_line_embs(X[None, :], A)[0] - _line_embs(X[None, :], B)[0], axis=1).min()))
    return best


ANGLE_EPS = 1e-5


def _issues(ctx, sys_, x, eps_rel=COINCIDE):
    eps = eps_rel * _scale(ctx, x[: sys_.n])
    out, undef = [], []
    ob = {ctx.off[o.id]: o for o in ctx.objs}

    def put(a, b, msg, ang=False):
        oa, obb = ob[a], ob[b]
        (undef if ang or (oa.hidden and obb.hidden) else out).append(msg)

    A, B = sys_.PP
    if len(A):
        d = np.hypot(x[A] - x[B], x[A + 1] - x[B + 1])
        eps_ang = max(eps, ANGLE_EPS * _scale(ctx, x[: sys_.n]))
        for k in np.nonzero(d < eps_ang)[0]:
            ang = frozenset((int(A[k]), int(B[k]))) in ctx.angle_pairs
            if ang or d[k] < eps:
                put(A[k], B[k], f"points {ob[A[k]].name} and {ob[B[k]].name} coincide", ang)
    A, B = sys_.LP
    if len(A):
        X = x[: sys_.n]
        d = np.linalg.norm(_line_embs(X[None, :], A)[0] - _line_embs(X[None, :], B)[0], axis=1)
        for k in np.nonzero(d < eps)[0]:
            put(A[k], B[k], f"lines {ob[A[k]].name} and {ob[B[k]].name} coincide")
    A, B = sys_.CP
    if len(A):
        d = np.sqrt((x[A] - x[B]) ** 2 + (x[A + 1] - x[B + 1]) ** 2 + (x[A + 2] - x[B + 2]) ** 2)
        for k in np.nonzero(d < eps)[0]:
            put(A[k], B[k], f"circles {ob[A[k]].name} and {ob[B[k]].name} coincide")
    for it, l in sys_.negs:
        rows = _rows(it, x)
        if all(abs(r) < max(eps, 1e-9) for r, _ in rows):
            out.append(f"the construction forces `{show_lit(_flip(l))}`, contradicting the stated `{show_lit(l)}`")
    for ea, eb, strict, l in sys_.ineq:
        if strict:
            va, vb = _ev(ea, x), _ev(eb, x)
            if va - vb > -1e-6 * max(1.0, abs(va), abs(vb)):
                out.append(f"the strict inequality `{show_lit(l)}` is forced to become an equality")
    return out, undef


def _flip(l):
    import dataclasses
    return dataclasses.replace(l, pos=not l.pos)


def _same_cfg(ctx, x, y):
    n = min(len(x), len(y))
    objs = [o for o in ctx.objs if ctx.off[o.id] + SIZE[o.kind] <= n]
    return (_same_visible(objs, ctx.off, x, y, include_hidden=True)
            or _same_visible(objs, ctx.off, x, _mirror(objs, ctx.off, y), include_hidden=True))


def _same_fig(ctx, x, y):
    n = min(len(x), len(y))
    objs = [o for o in ctx.objs if ctx.off[o.id] + SIZE[o.kind] <= n]
    return (_same_visible(objs, ctx.off, x, y) or _same_visible(objs, ctx.off, x, _mirror(objs, ctx.off, y)))


NORM_SIZE = 3.0


def _normalize(ctx, x, target=NORM_SIZE):
    z = _size(ctx, x)
    if not (z > 1e-12 and math.isfinite(z)) or abs(math.log(z / target)) < 1e-12:
        return x
    return _similar(ctx, x, target / z)


def _prescale(ctx, s, x, spin):
    def cost(lf):
        r, _ = s.ev(_similar(ctx, x, math.exp(lf)), False, 0.0, spin)
        c = float(r @ r)
        return c if math.isfinite(c) else math.inf
    grid = np.linspace(-9.0, 9.0, 73)
    cs = [cost(g) for g in grid]
    j = int(np.argmin(cs))
    if not math.isfinite(cs[j]):
        return x
    lo, hi = grid[max(j - 1, 0)], grid[min(j + 1, len(grid) - 1)]
    g = (math.sqrt(5) - 1) / 2
    a, b = lo, hi
    c1, c2 = b - g * (b - a), a + g * (b - a)
    f1, f2 = cost(c1), cost(c2)
    for _ in range(40):
        if f1 < f2:
            b, c2, f2 = c2, c1, f1
            c1 = b - g * (b - a); f1 = cost(c1)
        else:
            a, c1, f1 = c1, c2, f2
            c2 = a + g * (b - a); f2 = cost(c2)
    best = 0.5 * (a + b)
    return _similar(ctx, x, math.exp(best)) if cost(best) < cs[j] else _similar(ctx, x, math.exp(grid[j]))


def _jitter(ctx, x, sig):
    y = np.array(x, float)
    z = max(_size(ctx, y), 1e-3)
    rng = ctx.rng
    for o in ctx.objs:
        i = ctx.off[o.id]
        if i + SIZE[o.kind] > len(y):
            continue
        if o.kind == "point":
            y[i:i + 2] += rng.normal(0, sig * z, 2)
        elif o.kind == "line":
            y[i] += rng.normal(0, sig)
            y[i + 1] += rng.normal(0, sig * z)
        else:
            y[i:i + 2] += rng.normal(0, sig * z, 2)
            y[i + 2] += rng.normal(0, sig)
    return y


def _try(ctx, k, x_prev, tier, jit=0.0):
    s = ctx.system(k)
    nk = s.n
    delta, spin = tier
    if jit > 0 and len(x_prev):
        x_prev = _jitter(ctx, x_prev, jit)
    x = ctx.extend(x_prev, nk, k)
    n0 = len(x_prev)
    if ctx.absolute and ctx.first_abs is not None and k >= ctx.first_abs:
        x = _prescale(ctx, s, x, spin)
    if n0 and delta > 0:
        delta = min(delta, 0.1 * ctx.min_sep(x_prev))
    dh = 0.02 if delta <= 0 else 0.0
    ev = lambda z, j, d=delta, sp=spin: s.ev(z, j, d, sp, dh)
    allv = np.arange(nk)
    done = False
    blow = BLOW * max(1.0, float(np.max(np.abs(x)))) if len(x) else None
    if 0 < n0 < nk:
        x, c = lm(ev, x, np.arange(n0, nk), 60, blow=blow)
        if c < 1e-24:
            done = True
    polish = delta > 0 or dh > 0
    if not done:
        x, c = lm(ev, x, allv, 120, blow=blow)
    ev0 = lambda z, j, sp=spin: s.ev(z, j, 0.0, sp, HIDDEN_GAP)   
    if polish:
        x, c = lm(ev0, x, allv, 60)
    m = s.eq_max(x, spin)
    if m > 1e-6 and 0 < n0 < nk and not ctx.absolute:
        x2 = _repair_parts(ctx, s, k, x, x_prev, n0, ev, blow)
        if x2 is not None:
            x, c = lm(ev, x2, allv, 40, blow=blow)
            if polish:
                x, c = lm(ev0, x, allv, 60)
            m = s.eq_max(x, spin)
    if 1e-6 <= m < 1e-3:
        x2 = _newton(s, x, spin, 40)
        if s.eq_max(x2, spin) < m and (not s.ineq or float(np.max(s._ineq(x2, 0.0, False)[0], initial=0.0)) <= 1e-9):
            x = x2
    if ctx.absolute and (ctx.first_abs is None or k < ctx.first_abs):
        x = _normalize(ctx, x)
    return x, s.eq_max(x, spin), spin


REPAIR_TRIES = 10


def _parts(ctx, J, n0, nk):
    m = nk - n0
    parent = list(range(m))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[b] = a

    for o in ctx.objs:
        i = ctx.off[o.id]
        if n0 <= i < nk:
            for j in range(1, SIZE[o.kind]):
                union(i - n0, i - n0 + j)
    nz = np.abs(J[:, n0:nk]) > 0
    for row in nz:
        idx = np.flatnonzero(row)
        for j in idx[1:]:
            union(int(idx[0]), int(j))
    groups = {}
    for j in range(m):
        groups.setdefault(find(j), []).append(j)
    out = []
    for g in groups.values():
        rows = np.flatnonzero(nz[:, g].any(axis=1))
        if len(rows):
            out.append((np.array(g) + n0, rows))
    return out


def _repair_parts(ctx, s, k, x, x_prev, n0, ev, blow):
    nk = s.n
    r, J = ev(x, True)
    parts = _parts(ctx, J, n0, nk)
    if len(parts) < 2:
        return None
    def cost_of(z, cols):
        rz, Jz = ev(z, True)
        rows = np.flatnonzero((np.abs(Jz[:, cols]) > 0).any(axis=1))
        return float(rz[rows] @ rz[rows])

    best, improved = np.array(x, float), False
    for cols, _rows in parts:
        cost = cost_of(best, cols)
        if cost < 1e-16:
            continue
        for _ in range(REPAIR_TRIES):
            fresh = ctx.extend(x_prev, nk, k)
            trial = best.copy()
            trial[cols] = fresh[cols]
            trial, _c = lm(ev, trial, cols, 60, blow=blow)
            ct = cost_of(trial, cols)
            if ct < cost:
                best, cost, improved = trial, ct, True
            if cost < 1e-20:
                break
    return best if improved else None


FOLLOW_STEPS = 40


def _follow(ctx, k, x_prev, tier):
    s = ctx.system(k)
    delta, spin = tier
    x = np.array(x_prev, float)
    if ctx.absolute and ctx.first_abs is not None and k >= ctx.first_abs:
        x = _prescale(ctx, s, x, spin)
    delta = min(delta, 0.1 * ctx.min_sep(x_prev)) if delta > 0 else delta
    dh = 0.02 if delta <= 0 else 0.0
    r0, _ = s._eq(x, False)
    ne = len(r0)
    blow = BLOW * max(1.0, float(np.max(np.abs(x))))
    allv = np.arange(s.n)
    t, dt, steps = 0.0, 0.25, 0
    while t < 1.0 and steps < FOLLOW_STEPS:
        ctx.check_time()
        steps += 1
        t2 = min(1.0, t + dt)
        sh = (1.0 - t2) * r0

        def ev(z, j, sh=sh):
            r, J = s.ev(z, j, delta, spin, dh)
            r = r.copy()
            r[:ne] -= sh
            return r, J
        xn, c = lm(ev, x, allv, 30, blow=blow)
        if c < 1e-22 or (t2 >= 1.0 and c < 1e-20):
            x, t = xn, t2
            dt = min(0.5, dt * 1.6)
        else:
            dt *= 0.4
            if dt < 1e-3:
                break
    ev0 = lambda z, j, sp=spin: s.ev(z, j, 0.0, sp, HIDDEN_GAP)
    if t >= 1.0 and (delta > 0 or dh > 0):
        x, _ = lm(ev0, x, allv, 60)
    return x, s.eq_max(x, spin), spin


STRETCH = 150.0
HIDDEN_GAP = 0.02
PROG_MIN = 12
RESTARTS = 2
BLOW = 40.0


def _stretched(ctx, x):
    n = len(x)
    pts = [(x[ctx.off[o.id]], x[ctx.off[o.id] + 1]) for o in ctx.objs if o.kind == "point" and ctx.off[o.id] + 2 <= n]
    if len(pts) < 2:
        return False
    P = np.array(pts)
    ext = float(np.abs(P - P.mean(axis=0)).max())
    sep = ctx.min_sep(x)
    return math.isfinite(sep) and ext > STRETCH * max(sep, 1e-12)


IMPLIED_TOL = 1e-8


@dataclass
class Implied:
    stage: int
    lits: list
    n: int
    residual: float
    kind: str = "eq"
    probed: int = 0
    full: bool = True


def _lit_objs(l):
    if isinstance(l, LInc):
        return [l.p, l.c]
    if isinstance(l, LCenter):
        return [l.c, l.o]
    if isinstance(l, LCol):
        return [l.p, l.q, l.r]
    if isinstance(l, LPerp):
        return [l.l, l.m]
    out = []

    def walk(e):
        if e[0] == "d":
            out.extend((e[1], e[2]))
        elif e[0] == "a":
            out.extend((e[1], e[2], e[3]))
        elif e[0] == "r":
            out.append(e[1])
        elif e[0] == "neg":
            walk(e[1])
        elif e[0] in "+-*/":
            walk(e[1]); walk(e[2])
    walk(l.a); walk(l.b)
    return out


def _trivial(l):
    def same(e):
        if e[0] == "d":
            return e[1] is e[2]
        if e[0] in ("neg",):
            return same(e[1])
        if e[0] in "+-*/":
            return same(e[1]) and same(e[2])
        return e[0] == "c"
    return isinstance(l, LEq) and same(l.a) and same(l.b)


def _canon(e):
    t = e[0]
    if t == "d":
        return ("d",) + tuple(sorted((e[1].id, e[2].id)))
    if t == "a":
        return ("a", e[2].id) + tuple(sorted((e[1].id, e[3].id)))
    if t == "r":
        return ("r", e[1].id)
    if t == "neg":
        return ("neg", _canon(e[1]))
    if t in "+-*/" and len(e) == 3 and isinstance(e[1], tuple):
        return (t, _canon(e[1]), _canon(e[2]))
    return e


def _tautology(l):
    return isinstance(l, (LEq, LLt)) and _canon(l.a) == _canon(l.b)


IMPLIED_PROBE_BUDGET = 16
IMPLIED_PROBE_MEMBERS = 3


def _probe_reverse(ctx, k, pool, lit, seed):
    rev = LLt(lit.b, lit.a, strict=not lit.strict, absolute=lit.absolute, angle=lit.angle)
    lits = [(rev if l is lit else l, st) for l, st in ctx.pos] + list(ctx.neg)
    c2 = Ctx(ctx.objs, ctx.ostage, lits, seed, ctx.deadline, unit=ctx.L0)
    ea, eb = _comp(lit.a, ctx.off, ctx.L0), _comp(lit.b, ctx.off, ctx.L0)
    near = sorted(pool, key=lambda x: (_ev(eb, x) - _ev(ea, x)) / max(abs(_ev(ea, x)), abs(_ev(eb, x)), 1e-9))
    new, _, _, tries = _stage_solve(c2, k, near[:IMPLIED_PROBE_MEMBERS], IMPLIED_PROBE_BUDGET, 1)
    return bool(new), tries


def _implied(ctx, k, pool, back, seed=0):
    if not pool:
        return []
    born = {o.id: s for o, s in zip(ctx.objs, ctx.ostage)}
    groups = {}
    for it, st, l in ctx.pos_items:
        if st != k or it[0] == 5:
            continue
        orig = back.get(id(l), l)
        groups.setdefault(orig.src if getattr(orig, "src", None) is not None else id(orig), []).append((it, orig))
    out = []
    for g in groups.values():
        objs = [o for it, l in g for o in _lit_objs(l)]
        if not objs or any(born[o.id] >= k for o in objs):
            continue
        if all(_trivial(l) or _tautology(l) for it, l in g):
            continue
        worst = 0.0
        for x in pool:
            for it, _ in g:
                worst = max(worst, max(abs(r) for r, _ in _rows(it, x)))
            if worst > IMPLIED_TOL:
                break
        if worst <= IMPLIED_TOL:
            out.append(Implied(k, [l for _, l in g], len(pool), worst))
    
    if ctx.first_abs is None or k != ctx.first_abs:
        for (ea, eb), strict, st, l in ctx.ineq_items:
            if st != k or any(len(x) < ctx.nvars(k) for x in pool):
                continue
            orig = back.get(id(l), l)
            objs = _lit_objs(orig)
            if not objs or any(born[o.id] >= k for o in objs) or _tautology(orig):
                continue
            margins = []
            for x in pool:
                va, vb = _ev(ea, x), _ev(eb, x)
                margins.append((vb - va) / max(abs(va), abs(vb), 1e-9))
            m = min(margins)
            if m > (1e-6 if strict else -1e-9):
                found, tries = _probe_reverse(ctx, k, pool, l, seed + 313 * (k + 1))
                if not found:
                    out.append(Implied(k, [orig], len(pool), float(m), "ineq", tries))
    return out


def _stage_solve(ctx, k, pool, budget, want=WANT):
    new, issues, best, tries = _stage_core(ctx, k, pool, budget, want)
    if 0 < len(new) < want:
        new, extra = _regrow(ctx, k, new, want)
        tries += extra
    return new, issues, best, tries


REGROW_TRIES = 4


def _regrow(ctx, k, new, want):
    s = ctx.system(k)
    out = list(new)
    same = _same_cfg if k >= ctx.last_stage else _same_fig
    tries = fails = 0
    cap = REGROW_TRIES * (want - len(out))
    while len(out) < want and tries < cap and fails < 3 * len(new) + 6:
        ctx.check_time()
        seed = new[tries % len(new)]
        jit = (0.15, 0.05, 0.4, 0.8)[(tries // len(new)) % 4]
        tries += 1
        x, m, sp = _try(ctx, k, seed, (0.0, True), jit)
        if m < 1e-6:
            iss, und = _verify(ctx, s, x, sp)
            if not iss and not und and not _stretched(ctx, x) and not any(same(ctx, x, y) for y in out):
                out.append(x)
                fails = 0
                continue
        fails += 1
    return out, tries


def _fill(ctx, new, poor, want, same):
    out = []
    for x in poor:
        if len(new) + len(out) >= want:
            break
        if not any(same(ctx, x, y) for y in new) and not any(same(ctx, x, y) for y in out):
            out.append(x)
    return out


def _stage_core(ctx, k, pool, budget, want=WANT):
    s = ctx.system(k)
    new, issues, best = [], [], (math.inf, None)
    members = pool if pool else [np.zeros(0)]
    if len(members) > 1 and all(len(m) == s.n for m in members):
        
        def gap(m):
            z = _prescale(ctx, s, m, True) if ctx.absolute and ctx.first_abs is not None and k >= ctx.first_abs else m
            r, _ = s.ev(z, False, 0.0, True)
            return float(r @ r) if len(r) else 0.0
        members = sorted(members, key=gap)
    M = len(members)
    quota = max(1, -(-want // M))
    per = max(8, budget // M)
    tries = dups = idle_members = 0
    poor = []

    same = _same_cfg if k >= ctx.last_stage else _same_fig
    margin_ok = False
    for j, xm in enumerate(members):
        got = consec = r = drun = 0
        while got < quota and r < per:
            ctx.check_time()
            tier = TIERS[(r + j) % len(TIERS)]
            r0, r = r, r + 1
            if tier[0] == 0.0 and (margin_ok or got):
                continue
            
            jit = 0.0 if (len(xm) < s.n or r0 < 2) else (0.05, 0.15, 0.4)[(r0 - 2) % 3]
            if len(xm) == s.n and r0 == 1:
                x, m, sp = _follow(ctx, k, xm, tier)
            else:
                x, m, sp = _try(ctx, k, xm, tier, jit)
            tries += 1
            if m < 1e-6:
                iss, und = _verify(ctx, s, x, sp)
                if und:
                    consec += 1
                elif iss:
                    issues = issues or iss
                    consec += 1
                elif any(same(ctx, x, y) for y in new):
                    dups += 1
                    consec += 1
                    drun += 1
                    if dups >= 8 and not got and idle_members >= 2:
                        return new + _fill(ctx, new, poor, want, same), issues, best, tries
                    if got and drun >= 2:
                        break
                elif _stretched(ctx, x) and (len(poor) < want):
                    if not any(same(ctx, x, y) for y in poor):
                        poor.append(x)
                    consec += 1
                else:
                    new.append(x)
                    got += 1
                    consec = 0
                    drun = dups = 0
                    margin_ok = margin_ok or tier[0] > 0
                    if len(new) >= want:
                        return new, issues, best, tries
            else:
                consec += 1
                if m < best[0]:
                    best = (m, x)
            if got and consec >= 4:
                break
        if not got:
            idle_members += 1
            if idle_members >= 6 and not new and not issues and not poor:
                break
    if len(new) < want:
        new = new + _fill(ctx, new, poor, want, same)
    return new, issues, best, tries


def _newton(s, x, spin, iters=80):
    x = x.copy()
    r, _ = s.ev(x, False, 0.0, spin)
    c = float(r @ r)
    for _ in range(iters):
        if c < 1e-32:
            break
        r, J = s.ev(x, True, 0.0, spin)
        dx = np.linalg.lstsq(J, -r, rcond=1e-12)[0]
        t, ok = 1.0, False
        while t > 1e-6:
            xn = x + t * dx
            rn, _ = s.ev(xn, False, 0.0, spin)
            cn = float(rn @ rn)
            if np.isfinite(cn) and cn < c:
                x, c, ok = xn, cn, True
                break
            t *= 0.5
        if not ok:
            break
    return x


PROBE_ITERS = 600


def _multiroot_probe(ctx, k, x):
    s = ctx.system(k)
    if len(x) != s.n:
        return []
    for spin in (True, False):
        x2 = _newton(s, x, spin, PROBE_ITERS)
        if s.eq_max(x2, spin) < TOL and (not s.ineq or float(np.max(s._ineq(x2, 0.0, False)[0], initial=0.0)) <= 1e-9):
            iss, und = _issues(ctx, s, x2)
            if iss and not und:
                return iss
    return []


def _certified(ctx, s, x, spin):
    r, J = s.ev(x, True, 0.0, spin)
    if not len(r):
        return True
    dx = np.linalg.lstsq(J, -r, rcond=1e-12)[0]
    return float(np.linalg.norm(dx)) <= 1e-9 * _scale(ctx, x)


def _verify(ctx, s, x, spin):
    if s.eq_max(x, spin) >= 1e-6:
        return [], ["not converged"]
    cert = _certified(ctx, s, x, spin)
    if not cert:
        x2 = _newton(s, x, spin)
        if s.eq_max(x2, spin) < TOL:
            x[:] = x2
            cert = _certified(ctx, s, x, spin)
    if s.eq_max(x, spin) >= TOL:
        return [], ["not converged"]
    iss, und = _issues(ctx, s, x)
    if und or iss:
        return iss, und
    if not cert:
        return [], ["uncertified"]
    if _closest(s, x) < 1e-3 * _scale(ctx, x):
        x2 = _newton(s, x, spin)
        if s.eq_max(x2, spin) < TOL:
            iss, und = _issues(ctx, s, x2)
            if und or iss:
                return iss, und
            x[:] = x2
    return [], []


LIFT_TRIES = 12


class _Lift:
    def __init__(self, ctx, sh, seed):
        seen, self.iface = set(), []
        for o in sh.iface:
            if o.id not in seen:
                seen.add(o.id)
                self.iface.append(o)
        objs = self.iface + list(sh.objs)
        lits = [(l, 0) for c in sh.clauses for l in c.alts[0]]
        self.ctx = Ctx(objs, [0] * len(objs), lits, seed, None, unit=ctx.L0)
        self.s = self.ctx.system(0)
        self.s.pins = []
        self.n0 = sum(SIZE[o.kind] for o in self.iface)
        self.label = sh.label

    def solve(self, ctx, x, deadline):
        s, n0 = self.s, self.n0
        xi, k = np.zeros(n0), 0
        for o in self.iface:
            i, w = ctx.off[o.id], SIZE[o.kind]
            xi[k:k + w] = x[i:i + w]
            k += w
        ev = lambda z, j: s.ev(z, j, 0.0, False, HIDDEN_GAP)
        free = np.arange(n0, s.n)
        for _ in range(LIFT_TRIES):
            if deadline is not None and time.monotonic() > deadline:
                raise Timeout()
            xm = self.ctx.extend(xi, s.n, 0)
            xm, c = lm(ev, xm, free, 80)
            if s.eq_max(xm, False) < TOL:
                iss, und = _issues(self.ctx, s, xm)
                if not iss and not und:
                    return xm[n0:]
        return None


def _lift_pool(ctx, lits, pool, shadows, seed, deadline):
    last = ctx.last_stage
    objs = list(ctx.objs) + [h for sh in shadows for h in sh.objs]
    ostage = list(ctx.ostage) + [last] * (len(objs) - len(ctx.objs))
    full_lits = [(l, st) for l, st in lits if l.src is None] + \
                [(l, sh.stage) for sh in shadows for c in sh.clauses for l in c.alts[0]]
    full = Ctx(objs, ostage, full_lits, seed + 17, deadline, unit=ctx.L0)
    plans = [_Lift(ctx, sh, seed + 101 * i) for i, sh in enumerate(shadows)]
    sf = full.system(last)
    pins, sf.pins = sf.pins, []
    out = []
    for x in pool:
        parts = []
        for pl in plans:
            h = pl.solve(ctx, x, deadline)
            if h is None:
                break
            parts.append(h)
        else:
            xf = np.concatenate([x] + parts)
            if sf.eq_max(xf, False) < 1e-8:
                out.append(xf)
    sf.pins = pins
    return (full, out) if out else None


def _global(ctx, k, budget, want=WANT):
    return _stage_solve(ctx, k, [], budget, want)


def solve_branch(objs, ostage, lits, seed=0, attempts=48, want=WANT, choices=True, deadline=None, shadows=None,
                 discover=False):
    res = _solve_branch(objs, ostage, lits, seed, attempts, want, choices, deadline, True, shadows, discover)
    if res.status == "degenerate" and scale_free(lits)[1] is not None:
        res = _solve_branch(objs, ostage, lits, seed, attempts, want, choices, deadline, False, shadows, discover)
    
    for k in range(1, RESTARTS + 1):
        if not (res.status == "inconsistent" and res.fail_stage is not None and 1e-9 < res.max_residual < 1e-3):
            break
        again = _solve_branch(objs, ostage, lits, seed + 7919 * k, attempts, want, choices, deadline, True, shadows,
                              discover)
        again.attempts += res.attempts
        if again.status != "inconsistent":
            return again
        res = again
    return res


def _solve_branch(objs, ostage, lits, seed, attempts, want, choices, deadline, eliminate_scale, shadows=None,
                  discover=False, generic=True):
    lits0 = lits
    lits, sf = scale_free(lits0) if eliminate_scale else (lits0, None)
    back = sf[2] if sf else {}
    ctx = Ctx(objs, ostage, lits, seed, deadline)
    res = BranchResult(scale=ctx.L0, offsets=dict(ctx.off))
    pos = [l for l, _ in lits0 if l.pos]
    stages = sorted(set(ostage) | {st for _, st in lits})
    pool, total = [], 0
    stage_pools = {}
    try:
        for k in stages:
            res.implied += _implied(ctx, k, pool, back, seed)
            new, issues, best, tries = _stage_solve(ctx, k, pool, attempts, want) if pool else _global(ctx, k, attempts, want)
            total += tries
            if not new and pool:
                new, issues2, best2, tries = _global(ctx, k, max(8, attempts // 2), want)
                total += tries
                issues = issues or issues2
                if best2[1] is not None and best2[0] < best[0]:
                    best = best2
            if not new:
                if not issues and best[1] is not None and 1e-9 < best[0] < 1e-3:
                    issues = _multiroot_probe(ctx, k, best[1])
                res.attempts, res.fail_stage = total, k
                if issues:
                    res.status, res.issues, res.max_residual = "degenerate", issues, 0.0
                else:
                    res.status = "inconsistent"
                    res.max_residual = best[0] if best[1] is not None else float("nan")
                    if best[1] is not None:
                        scored = []
                        for it, st, l in ctx.pos_items:
                            if st <= k:
                                scored.append((max(abs(r) for r, _ in _rows(it, best[1])), st == k, l))
                        sk = ctx.system(k)
                        for (ea, eb, _, l), (_, _, st, _) in zip(sk.ineq, [q for q in ctx.ineq_items if q[2] <= k]):
                            scored.append((max(0.0, _ev(ea, best[1]) - _ev(eb, best[1])), st == k, l))
                        scored.sort(key=lambda t: (-int(bool(t[0] > 1e-6 and t[1])), -float(t[0])))
                        res.blame = [(back.get(id(l), l), v) for v, _, l in scored[:5] if v > 1e-6]
                return res
            pool = new
            stage_pools[k] = new
    except Timeout:
        res.status, res.attempts = "timeout", total
        return res
    res.attempts = total
    if discover and stages and pool:
        from .discover import discover as _discover
        try:
            extra, dtries = _discover(ctx, stages, stage_pools, pool, ctx.rng, attempts, budget=max(60, total // 2))
        except Timeout:
            extra, dtries = [], 0
        res.disc_tries, res.discovered = dtries, len(extra)
        pool = pool + extra
    if shadows:
        pos = [l for l in pos if l.src is None] + [l for sh in shadows for c in sh.clauses for l in c.alts[0] if l.pos]
        full = _lift_pool(ctx, lits, pool, shadows, seed, deadline)
        res.shadows, res.eliminated = len(shadows), sum(len(sh.objs) for sh in shadows)
        if full is None:
            res.status = "lift_failed"
            return res
        ctx, pool = full
        res.offsets, res.lifted = dict(ctx.off), len(pool)
    res.status = "ok"
    last = stages[-1] if stages else 0
    s = ctx.system(last)
    x0 = pool[0] if pool else np.zeros(0)
    res.max_residual = s.eq_max(x0) if len(x0) else 0.0
    res.dof, res.dof_total = _dof(ctx, s, x0)
    res.analysis = (ctx, s, x0)
    res.free_ids = _free_objects(ctx, s, x0)
    if discover and choices and len(pool) >= 2:
        from .discover import OrderDiscovery
        od = OrderDiscovery(ctx, s, pool, res.free_ids)
        try:
            more = od.run()
        except Timeout:
            more = []
        res.disc_tries += od.runs
        res.discovered += len(more)
        pool = pool + more
    if sf:
        c1e = _comp(sf[0], ctx.off, 1.0)

        def to_sol(x):
            f = _ev(c1e, x)
            return _similar(ctx, x, sf[1] / f) if f > 1e-12 else np.array(x, float)
    else:
        to_sol = lambda x: _unscale(ctx, x)
    sols = [to_sol(x) for x in pool]
    keyer = fsets = None
    if generic and len(pool) >= 2:
        from .generic import genericize
        keyer = fact_keyer(ctx.objs, ctx.off, pos)
        fsets = [keyer(x) for x in sols]
        pool = list(pool)
        res.special = genericize(ctx, s, pool, sols, fsets, to_sol, keyer)
    res.samples = sols
    res.pool = list(pool)
    vis = []
    for x in sols:
        if not any(_same_visible(ctx.objs, ctx.off, x, y) for y in vis):
            vis.append(x)
    res.nsol, res.realizations = len(vis), vis
    if fsets is None:
        fsets = []
        res.fact_results = analyze_facts(ctx.objs, ctx.off, sols, pos, per_sample=fsets)
    else:
        res.fact_results = analyze_facts(ctx.objs, ctx.off, sols, pos, keys=fsets)
    res.facts = [fr.render(ctx.byid) for fr in res.fact_results]
    res.fact_lines = compact_lines(res.fact_results, ctx.byid)
    if choices and len(sols) >= 2:
        from .choices import analyze_choices
        res.choices = analyze_choices(ctx.objs, ctx.off, sols, pos, res.free_ids,
                                      separable=(sep := _Separator(ctx, s, pool)), determined=sep.determined,
                                      fact_sets=fsets)
    return res


def _unscale(ctx, x):
    y = np.array(x, float)
    L = ctx.L0
    if L == 1.0:
        return y
    for o in ctx.objs:
        i = ctx.off[o.id]
        if i + SIZE[o.kind] > len(y):
            continue
        if o.kind == "line":
            y[i + 1] *= L
        else:
            y[i:i + 2] *= L
            if o.kind == "circle":
                y[i + 2] += math.log(L)
    return y


def _rank(M, rel=1e-7):
    if M.size == 0:
        return 0
    sv = np.linalg.svd(M, compute_uv=False)
    return int((sv > rel * max(sv[0], 1e-12)).sum()) if sv[0] > 1e-12 else 0


def _null_gauge(ctx, s, x):
    n = s.n
    J = s.eq_jac(x)
    if J.size:
        _, sv, Vt = np.linalg.svd(J, full_matrices=True)
        rank = int((sv > 1e-7 * sv[0]).sum()) if sv.size and sv[0] > 1e-12 else 0
        N = Vt[rank:].T
    else:
        N = np.eye(n)
    gens = np.zeros((n, 4))
    for o in ctx.objs:
        i = ctx.off[o.id]
        if i + SIZE[o.kind] > n:
            continue
        if o.kind == "point" or o.kind == "circle":
            gens[i, 0], gens[i + 1, 1] = 1.0, 1.0
            gens[i, 2], gens[i + 1, 2] = -x[i + 1], x[i]
            gens[i, 3], gens[i + 1, 3] = x[i], x[i + 1]
            if o.kind == "circle":
                gens[i + 2, 3] = 1.0
        else:
            t = x[i]
            gens[i + 1, 0], gens[i + 1, 1] = math.cos(t), math.sin(t)
            gens[i, 2] = 1.0
            gens[i + 1, 3] = x[i + 1]
    return N, (gens[:, :3] if ctx.absolute else gens)


def _dof(ctx, s, x):
    n = s.n
    if n == 0:
        return 0, 0
    N, G = _null_gauge(ctx, s, x)
    vis = [ctx.off[o.id] + j for o in ctx.objs if not o.hidden and ctx.off[o.id] + SIZE[o.kind] <= n for j in range(SIZE[o.kind])]
    rg = _rank(G)
    total = max(0, N.shape[1] - rg)
    if not vis:
        return 0, total
    dof = _rank(N[vis, :]) - _rank(G[vis, :])
    return max(0, dof), total


def method_profile(ctx, s, x, in_ids, out_ids):
    n = s.n
    N, G = _null_gauge(ctx, s, x)
    cols = lambda ids: [ctx.off[i] + j for i in ids for j in range(SIZE[ctx.byid[i].kind])]
    def conds(ids):
        c = cols(ids)
        return len(c) - _rank(N[c, :]) if c else 0
    cin = conds(in_ids)
    involved = [i for i in in_ids if cin - conds([j for j in in_ids if j != i]) > 0] if cin else []
    ci, co = cols(in_ids), cols(list(in_ids) + list(out_ids))
    free = (_rank(N[co, :]) - _rank(G[co, :])) - ((_rank(N[ci, :]) - _rank(G[ci, :])) if ci else 0)
    return cin, involved, max(0, free)


def _scale_o(objs, off, x):
    pts = [off[o.id] for o in objs if o.kind == "point"]
    if len(pts) < 2:
        return 1.0
    P = np.array([[x[a], x[a + 1]] for a in pts])
    d = P[:, None, :] - P[None, :, :]
    return max(1.0, float(np.sqrt((d ** 2).sum(-1)).max()))


def _same_visible(objs, off, x, y, tol=1e-6, include_hidden=False):
    vis = [o for o in objs if include_hidden or not o.hidden]
    eps = tol * _scale_o(vis, off, x)
    for o in vis:
        i = off[o.id]
        if o.kind == "point":
            if math.hypot(x[i] - y[i], x[i + 1] - y[i + 1]) > eps:
                return False
        elif o.kind == "circle":
            if math.hypot(x[i] - y[i], x[i + 1] - y[i + 1]) > eps:
                return False
            if abs(_exp(x[i + 2]) - _exp(y[i + 2])) > eps:
                return False
        else:
            
            nx, ny = math.cos(x[i]), math.sin(x[i])
            mx, my = math.cos(y[i]), math.sin(y[i])
            dx, dy = x[i + 1], y[i + 1]
            if nx * mx + ny * my < 0:
                mx, my, dy = -mx, -my, -dy
            if math.hypot(nx - mx, ny - my) > tol or abs(dx - dy) > eps:
                return False
    return True


def _mirror(objs, off, x):
    y = np.array(x, float)
    for o in objs:
        i = off[o.id]
        if o.kind == "line":
            y[i] = -x[i]
        else:
            y[i + 1] = -x[i + 1]
    return y


def _free_objects(ctx, s, x, tol=1e-6):
    if not len(x):
        return set()
    J = s.eqpin_jac(x)
    if not J.size:
        return {o.id for o in ctx.objs}
    thr = tol * max(1.0, float(np.linalg.norm(J, 2)))
    free = set()
    for o in ctx.objs:
        i = ctx.off[o.id]
        if i + SIZE[o.kind] > s.n:
            continue
        sv = np.linalg.svd(J[:, i:i + SIZE[o.kind]], compute_uv=False)
        if int((sv > thr).sum()) < SIZE[o.kind]:
            free.add(o.id)
    return free


class _Separator:
    BUDGET = 400
    STARTS = 1
    ITERS = 60
    SAMPLES = 3

    def __init__(self, ctx, s, pool, spin=True):
        self.ctx, self.s, self.pool, self.spin = ctx, s, pool, spin
        self.cache, self.runs, self._det = {}, 0, None

    def determined(self, o):
        if self._det is None:
            ctx, s = self.ctx, self.s
            vis = np.zeros(s.n, bool)
            for ob in ctx.objs:
                if not ob.hidden and ctx.off.get(ob.id) is not None:
                    vis[ctx.off[ob.id]: ctx.off[ob.id] + SIZE[ob.kind]] = True
            bad = np.zeros(s.n, bool)
            for x in self.pool[: self.SAMPLES]:
                _, J = s.ev(np.array(x, float), True, 0.0, self.spin, 0.0)
                _, sv, Vt = np.linalg.svd(J)
                tol = 1e-7 * max(sv[0], 1e-12) if len(sv) else 0.0
                rank = int((sv > tol).sum())
                N = Vt[rank:].T
                if N.shape[1] and vis.any():
                    _, sv2, Vt2 = np.linalg.svd(N[vis], full_matrices=True)
                    r2 = int((sv2 > 1e-7).sum())
                    T0 = N @ Vt2[r2:].T
                    bad |= np.abs(T0).max(axis=1) > 1e-6 if T0.shape[1] else False
                elif N.shape[1]:
                    bad |= np.abs(N).max(axis=1) > 1e-6
            self._det = bad
        i = self.ctx.off.get(o.id)
        return i is None or not self._det[i: i + SIZE[o.kind]].any()

    def __call__(self, p, q):
        if _must_differ(p, q):
            return True
        key = (min(p.id, q.id), max(p.id, q.id))
        if key not in self.cache:
            self.cache[key] = not self._coincide(p, q)
        return self.cache[key]

    def _coincide(self, p, q):
        ctx, s = self.ctx, self.s
        ip, iq = ctx.off[p.id], ctx.off[q.id]
        if max(ip, iq) + 2 > s.n or not len(self.pool):
            return True
        d = [math.hypot(x[ip] - x[iq], x[ip + 1] - x[iq + 1]) / max(_size(ctx, x), 1e-12) for x in self.pool]
        n = s.n
        Jp = np.zeros((2, n))
        Jp[0, ip], Jp[0, iq], Jp[1, ip + 1], Jp[1, iq + 1] = 1.0, -1.0, 1.0, -1.0

        def ev(z, j):
            r, J = s.ev(z, j, 0.0, self.spin, HIDDEN_GAP)
            r = np.concatenate([r, [z[ip] - z[iq], z[ip + 1] - z[iq + 1]]])
            return (r, np.vstack([J, Jp])) if j else (r, None)
        for k in np.argsort(d)[: self.STARTS]:
            if self.runs >= self.BUDGET:
                return True
            self.runs += 1
            x, c = lm(ev, np.array(self.pool[k], float), np.arange(n), self.ITERS)
            if c < 1e-20 and s.eq_max(x, self.spin) < 1e-9:
                iss, und = _issues(ctx, s, x)
                if not iss and not und:
                    return True
        return False

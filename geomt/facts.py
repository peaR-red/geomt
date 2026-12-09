from __future__ import annotations

import functools
import itertools
import math
from collections import Counter, defaultdict
from dataclasses import dataclass

import numpy as np

from .ir import LInc, LEq, LCenter

FACT_EPS = 1e-7
ANGLE_EPS = 1e-7
ORDER_EPS = 1e-7


@dataclass(frozen=True)
class Fact:
    kind: str
    args: tuple

    @property
    def key(self):
        return (self.kind, self.args)

    def text(self, byid):
        if self.kind == "inc":
            p, c = byid[self.args[0]], byid[self.args[1]]
            return f"{p.name} lies on {c.kind} {c.name}"
        if self.kind == "col":
            a, b, c = (byid[i].name for i in self.args)
            return f"{a}, {b}, {c} are collinear"
        if self.kind == "between":
            a, b, c = (byid[i].name for i in self.args)
            return f"{b} lies between {a} and {c}"
        if self.kind == "eqdist":
            (a, b), (c, d) = self.args
            return f"dist({byid[a].name},{byid[b].name}) = dist({byid[c].name},{byid[d].name})"
        if self.kind == "eqangle":
            (a, b, c), (d, e, f) = self.args
            return (f"angle({byid[a].name},{byid[b].name},{byid[c].name}) = "
                    f"angle({byid[d].name},{byid[e].name},{byid[f].name})")
        raise ValueError(f"unknown fact kind: {self.kind}")


@dataclass(frozen=True)
class FactResult:
    fact: Fact
    support: int
    total: int
    classification: str
    where: frozenset = frozenset()

    def render(self, byid):
        return f"{self.classification}: {self.fact.text(byid)}" + (
            f" [{self.support}/{self.total} realizations]" if self.classification == "partial" else "")


def _scale(objs, off, x):
    pts = [off[o.id] for o in objs if o.kind == "point"]
    if len(pts) < 2:
        return 1.0
    return max(1.0, max(math.hypot(x[a] - x[b], x[a + 1] - x[b + 1])
                        for a, b in itertools.combinations(pts, 2)))


def _line_value(o, off, x):
    i = off[o.id]
    return x[i], x[i + 1]


def _point_value(o, off, x):
    i = off[o.id]
    return x[i], x[i + 1]


def _distance(a, b, off, x):
    ax, ay = _point_value(a, off, x)
    bx, by = _point_value(b, off, x)
    return math.hypot(ax - bx, ay - by)


def _angle(a, v, c, off, x):
    ax, ay = _point_value(a, off, x)
    vx, vy = _point_value(v, off, x)
    cx, cy = _point_value(c, off, x)
    ux, uy = ax - vx, ay - vy
    wx, wy = cx - vx, cy - vy
    den = math.hypot(ux, uy) * math.hypot(wx, wy)
    if den < 1e-14:
        return float("nan")
    q = max(-1.0, min(1.0, (ux * wx + uy * wy) / den))
    return math.acos(q)


def _incidence(p, c, off, x):
    a, b = off[p.id], off[c.id]
    if c.kind == "line":
        return abs(math.cos(x[b]) * x[a] + math.sin(x[b]) * x[a + 1] - x[b + 1])
    return abs(math.hypot(x[a] - x[b], x[a + 1] - x[b + 1]) - math.exp(min(max(x[b + 2], -40.0), 40.0)))


def _collinear(a, b, c, off, x):
    ax, ay = _point_value(a, off, x)
    bx, by = _point_value(b, off, x)
    cx, cy = _point_value(c, off, x)
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _between(a, b, c, off, x, tol):
    if abs(_collinear(a, b, c, off, x)) > tol * tol:
        return False
    ax, ay = _point_value(a, off, x)
    bx, by = _point_value(b, off, x)
    cx, cy = _point_value(c, off, x)
    ux, uy = ax - bx, ay - by
    vx, vy = cx - bx, cy - by
    
    return ux * vx + uy * vy < -(tol * tol)


def _seg_key(a, b):
    return (a.id, b.id) if a.id < b.id else (b.id, a.id)


def _angle_key(a, v, c):
    
    return ((a.id, v.id, c.id) if a.id < c.id else (c.id, v.id, a.id))


def _scalar_key(e):
    t = e[0]
    if t == "d":
        return ("d", tuple(sorted((e[1].id, e[2].id))))
    if t == "a":
        return ("a", _angle_key(e[1], e[2], e[3]))
    if t == "r":
        return ("r", e[1].id)
    if t == "c":
        return ("c", e[1])
    return None


def _declared_closure(pos):
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        parent[find(a)] = find(b)

    centers = defaultdict(list)
    for l in pos:
        if isinstance(l, LCenter) and l.pos:
            centers[l.c.id].append(l.o)
    for l in pos:
        if isinstance(l, LInc) and l.pos and l.c.kind == "circle":
            for o in centers.get(l.c.id, ()):
                if o.id != l.p.id:
                    union(("d", tuple(sorted((o.id, l.p.id)))), ("r", l.c.id))
    for l in pos:
        if not isinstance(l, LEq) or not l.pos:
            continue
        ka, kb = _scalar_key(l.a), _scalar_key(l.b)
        if ka is None or kb is None:
            continue
        tag = "a" if "a" in (ka[0], kb[0]) else "d"
        ka = ("c", tag, ka[1]) if ka[0] == "c" else ka
        kb = ("c", tag, kb[1]) if kb[0] == "c" else kb
        union(ka, kb)

    classes = defaultdict(list)
    for k in list(parent):
        classes[find(k)].append(k)
    eqdist, eqangle, inc = set(), set(), set()
    for members in classes.values():
        ds = sorted(k[1] for k in members if k[0] == "d")
        for a, b in itertools.combinations(ds, 2):
            eqdist.add((a, b))
        an = sorted(k[1] for k in members if k[0] == "a")
        for a, b in itertools.combinations(an, 2):
            eqangle.add((a, b))
        for k in members:
            if k[0] == "r":
                for o in centers.get(k[1], ()):
                    for m in members:
                        if m[0] == "d" and o.id in m[1]:
                            other = m[1][0] if m[1][1] == o.id else m[1][1]
                            if other != o.id:
                                inc.add((other, k[1]))
    return inc, eqdist, eqangle


def _declared_incidence(pos):
    inc = {(l.p.id, l.c.id) for l in pos if isinstance(l, LInc) and l.pos}
    return inc | _declared_closure(pos)[0]


def _declared_scalar_equalities(pos):
    _, eqdist, eqangle = _declared_closure(pos)
    return eqdist, eqangle


def _declared_lines(pos):
    out = defaultdict(set)
    for l in pos:
        if isinstance(l, LInc) and l.pos and l.c.kind == "line" and not l.c.hidden and not l.p.hidden:
            out[l.c.id].add(l.p.id)
    return out


def _group_equal(values, tol):
    finite = [(k, v) for k, v in values if math.isfinite(v)]
    finite.sort(key=lambda kv: kv[1])
    groups = []
    for k, v in finite:
        if not groups or abs(v - groups[-1][0][0]) > tol:
            groups.append([(v, k)])
        else:
            groups[-1].append((v, k))
    return [[k for _, k in g] for g in groups if len(g) >= 2]


def _sample_facts_py(objs, off, x, declared_inc, declared_eqdist, declared_eqangle, declared_lines):
    vis = [o for o in objs if not o.hidden]
    pts = [o for o in vis if o.kind == "point"]
    curves = [o for o in vis if o.kind in ("line", "circle")]
    scale = _scale(vis, off, x)
    tol = FACT_EPS * scale
    col_tol = FACT_EPS * scale
    angle_tol = ANGLE_EPS
    order_tol = ORDER_EPS * scale
    out = set()

    
    for p in pts:
        for c in curves:
            key = (p.id, c.id)
            if key in declared_inc:
                continue
            if _incidence(p, c, off, x) < tol:
                out.add(Fact("inc", key))

    
    for a, b, c in itertools.combinations(pts, 3):
        if abs(_collinear(a, b, c, off, x)) < col_tol * scale:
            ids = tuple(sorted((a.id, b.id, c.id)))
            
            
            if not any({a.id, b.id, c.id} <= pids for pids in declared_lines.values()):
                out.add(Fact("col", ids))
            
            for middle, left, right in ((a, b, c), (b, a, c), (c, a, b)):
                if _between(left, middle, right, off, x, order_tol):
                    ends = (left.id, right.id) if left.id < right.id else (right.id, left.id)
                    out.add(Fact("between", (ends[0], middle.id, ends[1])))

    
    segs = list(itertools.combinations(pts, 2))
    values = [(_seg_key(a, b), _distance(a, b, off, x)) for a, b in segs]
    for group in _group_equal(values, tol):
        for sa, sb in itertools.combinations(group, 2):
            key = tuple(sorted((sa, sb)))
            if key not in declared_eqdist:
                out.add(Fact("eqdist", key))

    
    angles = []
    for v in pts:
        others = [p for p in pts if p.id != v.id]
        for a, c in itertools.combinations(others, 2):
            value = _angle(a, v, c, off, x)
            if math.isfinite(value):
                angles.append((_angle_key(a, v, c), value))
    for group in _group_equal(angles, angle_tol):
        for aa, ab in itertools.combinations(group, 2):
            key = tuple(sorted((aa, ab)))
            if key not in declared_eqangle:
                out.add(Fact("eqangle", key))

    return out


_PAIRS = {}
_TRIPLES = {}
TABLE_CACHE_MAX = 140


def _pairs(n):
    t = _PAIRS.get(n)
    if t is None:
        t = np.triu_indices(n, 1)
        if n <= TABLE_CACHE_MAX:
            _PAIRS[n] = t
    return t


def _triples(n):
    t = _TRIPLES.get(n)
    if t is None:
        t = np.fromiter(itertools.chain.from_iterable(itertools.combinations(range(n), 3)), np.intp).reshape(-1, 3).T.copy()
        if n <= TABLE_CACHE_MAX:
            _TRIPLES[n] = t
    return t


def _groups_fast(vals, tol):
    vals = np.asarray(vals, float)
    idx = np.nonzero(np.isfinite(vals))[0]
    if len(idx) < 2:
        return []
    order = idx[np.argsort(vals[idx], kind="stable")]
    sv = vals[order]
    near = np.diff(sv) <= tol
    cand = np.zeros(len(sv), bool)
    cand[:-1] |= near
    cand[1:] |= near
    groups = []
    for p in np.nonzero(cand)[0]:
        v = sv[p]
        if not groups or abs(v - groups[-1][0][0]) > tol:
            groups.append([(v, int(order[p]))])
        else:
            groups[-1].append((v, int(order[p])))
    return [[k for _, k in g] for g in groups if len(g) >= 2]


def _sample_facts(objs, off, x, declared_inc, declared_eqdist, declared_eqangle, declared_lines):
    return {Fact(*k) for k in _sample_keys(objs, off, x, declared_inc, declared_eqdist, declared_eqangle,
                                           declared_lines)}


def _pair_keys(kind, keys, declared):
    keys = sorted(keys)
    pairs = zip(itertools.repeat(kind), itertools.combinations(keys, 2))
    return pairs if not declared else (f for f in pairs if f[1] not in declared)


def _sample_keys(objs, off, x, declared_inc, declared_eqdist, declared_eqangle, declared_lines):
    x = np.asarray(x, float)
    vis = [o for o in objs if not o.hidden]
    pts = [o for o in vis if o.kind == "point"]
    curves = [o for o in vis if o.kind in ("line", "circle")]
    n = len(pts)
    ioff = np.fromiter((off[o.id] for o in pts), np.intp, n)
    PX, PY = x[ioff], x[ioff + 1]
    ids = [o.id for o in pts]
    if n >= 2:
        scale = max(1.0, float(np.hypot(PX[:, None] - PX[None, :], PY[:, None] - PY[None, :]).max()))
    else:
        scale = 1.0
    tol = FACT_EPS * scale
    col_tol = FACT_EPS * scale
    angle_tol = ANGLE_EPS
    order_tol = ORDER_EPS * scale
    out = set()

    for c in curves:
        b = off[c.id]
        if c.kind == "line":
            v = np.abs(math.cos(x[b]) * PX + math.sin(x[b]) * PY - x[b + 1])
        else:
            v = np.abs(np.hypot(PX - x[b], PY - x[b + 1]) - math.exp(min(max(x[b + 2], -40.0), 40.0)))
        for t in np.nonzero(v < tol)[0]:
            key = (ids[t], c.id)
            if key not in declared_inc:
                out.add(("inc", key))

    if n >= 3:
        i, j, k = _triples(n)
        cr = (PX[j] - PX[i]) * (PY[k] - PY[i]) - (PY[j] - PY[i]) * (PX[k] - PX[i])
        for t in np.nonzero(np.abs(cr) < col_tol * scale)[0]:
            a, b, c = pts[i[t]], pts[j[t]], pts[k[t]]
            cid = tuple(sorted((a.id, b.id, c.id)))
            if not any({a.id, b.id, c.id} <= pids for pids in declared_lines.values()):
                out.add(("col", cid))
            for middle, left, right in ((a, b, c), (b, a, c), (c, a, b)):
                if _between(left, middle, right, off, x, order_tol):
                    ends = (left.id, right.id) if left.id < right.id else (right.id, left.id)
                    out.add(("between", (ends[0], middle.id, ends[1])))

    if n >= 2:
        a_, b_ = _pairs(n)
        d = np.hypot(PX[a_] - PX[b_], PY[a_] - PY[b_])
        for grp in _groups_fast(d, tol):
            keys = [(ids[a_[g]], ids[b_[g]]) if ids[a_[g]] < ids[b_[g]] else (ids[b_[g]], ids[a_[g]]) for g in grp]
            out.update(_pair_keys("eqdist", keys, declared_eqdist))

    if n >= 3:
        vals, A, V, C = [], [], [], []
        for vi in range(n):
            oth = np.concatenate([np.arange(vi), np.arange(vi + 1, n)])
            p, q = _pairs(n - 1)
            a, c = oth[p], oth[q]
            ux, uy, wx, wy = PX[a] - PX[vi], PY[a] - PY[vi], PX[c] - PX[vi], PY[c] - PY[vi]
            den = np.hypot(ux, uy) * np.hypot(wx, wy)
            ok = den >= 1e-14
            qv = np.clip((ux * wx + uy * wy) / np.where(ok, den, 1.0), -1.0, 1.0)
            vals.append(np.where(ok, np.arccos(qv), np.nan))
            A.append(a); C.append(c); V.append(np.full(len(a), vi))
        vals, A, V, C = (np.concatenate(z) for z in (vals, A, V, C))
        for grp in _groups_fast(vals, angle_tol):
            keys = [_angle_key(pts[A[g]], pts[V[g]], pts[C[g]]) for g in grp]
            out.update(_pair_keys("eqangle", keys, declared_eqangle))
    return out


def keyer(objs, off, pos):
    di = _declared_incidence(pos)
    de, da = _declared_scalar_equalities(pos)
    dl = _declared_lines(pos)
    return lambda x: _sample_keys(objs, off, x, di, de, da, dl)


def analyze_facts(objs, off, realizations, pos, per_sample=None, keys=None):
    if not realizations:
        return []

    byid = {o.id: o for o in objs}
    declared_inc = _declared_incidence(pos)
    declared_eqdist, declared_eqangle = _declared_scalar_equalities(pos)
    declared_lines = _declared_lines(pos)

    sets = []
    for j, x in enumerate(realizations):
        ks = keys[j] if keys is not None else _sample_keys(objs, off, x, declared_inc, declared_eqdist,
                                                            declared_eqangle, declared_lines)
        sets.append(ks)
        if per_sample is not None:
            per_sample.append(ks)

    total = len(realizations)
    results = []
    exact_kinds = {"inc", "col", "eqdist", "eqangle"}
    everywhere = frozenset(range(total))
    common = set.intersection(*sets) if sets else set()
    for key in common:
        results.append(FactResult(Fact(*key), total, total, "forced", everywhere))
    if total >= 2:
        rest = set().union(*sets) - common
        for key in rest:
            if key[0] in exact_kinds:
                where = frozenset(j for j, ks in enumerate(sets) if key in ks)
                if len(where) >= 2:
                    results.append(FactResult(Fact(*key), len(where), total, "partial", where))

    kind_order = {"inc": 0, "col": 1, "eqdist": 2, "eqangle": 3, "between": 4}
    results.sort(key=lambda r: (0 if r.classification == "forced" else 1,
                                kind_order.get(r.fact.kind, 99), r.fact.text(byid)))
    return results


def sample_fact_sets(objs, off, realizations, pos):
    di = _declared_incidence(pos)
    de, da = _declared_scalar_equalities(pos)
    dl = _declared_lines(pos)
    return [_sample_keys(objs, off, x, di, de, da, dl) for x in realizations]


KIND_ORDER = {"inc": 0, "col": 1, "order": 1, "eqdist": 2, "eqangle": 3, "between": 4}


class _UF:
    def __init__(self):
        self.p = {}

    def find(self, a):
        self.p.setdefault(a, a)
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        self.p[self.find(a)] = self.find(b)


def _linear_order(ids, betw):
    if len(ids) < 3:
        return None
    mid = {i: 0 for i in ids}
    for a, b, c in itertools.combinations(sorted(ids), 3):
        hit = [m for m, e1, e2 in ((a, b, c), (b, a, c), (c, a, b)) if (min(e1, e2), m, max(e1, e2)) in betw]
        if len(hit) != 1:
            return None
        mid[hit[0]] += 1
    ends = sorted(i for i in ids if mid[i] == 0)
    if len(ends) != 2:
        return None
    e1, e2 = ends
    rest = [i for i in ids if i not in ends]
    rest.sort(key=functools.cmp_to_key(lambda x, y: -1 if (min(e1, y), x, max(e1, y)) in betw else 1))
    return [e1] + rest + [e2]


def merge_facts(items, byid, order=False):
    by_tok = defaultdict(list)
    for f, tok in items:
        by_tok[tok].append(f)
    out = []
    nm = lambda i: byid[i].name
    for tok, fs in by_tok.items():
        uf_d, uf_a, inc, cols, rest = _UF(), _UF(), defaultdict(list), [], []
        edges_d, edges_a = [], []
        for f in fs:
            if f.kind == "eqdist":
                (a, b) = f.args
                uf_d.union(a, b)
                edges_d.append(f)
            elif f.kind == "eqangle":
                (a, b) = f.args
                uf_a.union(a, b)
                edges_a.append(f)
            elif f.kind == "inc":
                inc[f.args[1]].append(f)
            elif f.kind == "col":
                cols.append(f)
            else:
                rest.append(f)
        for uf, edges, kind, show in ((uf_d, edges_d, "eqdist", lambda e: f"dist({nm(e[0])},{nm(e[1])})"),
                                      (uf_a, edges_a, "eqangle",
                                       lambda e: f"angle({nm(e[0])},{nm(e[1])},{nm(e[2])})")):
            comp = defaultdict(list)
            for f in edges:
                comp[uf.find(f.args[0])].append(f)
            for fl in comp.values():
                members = sorted({m for f in fl for m in f.args}, key=show)
                out.append((" = ".join(show(m) for m in members), fl, tok, kind))
        for cid, fl in inc.items():
            c = byid[cid]
            pts = sorted((nm(f.args[0]) for f in fl))
            txt = (f"{pts[0]} lies on {c.kind} {c.name}" if len(pts) == 1
                   else f"{', '.join(pts)} lie on {c.kind} {c.name}")
            out.append((txt, fl, tok, "inc"))
        sets = []
        for f in cols:
            t = set(f.args)
            merged = [u for u in sets if len(u[0] & t) >= 2]
            for u in merged:
                sets.remove(u)
                t |= u[0]
            sets.append((t, [g for u in merged for g in u[1]] + [f]))
        betw = {f.args for f in rest if f.kind == "between"} if order else set()
        for t, fl in sets:
            seq = _linear_order(sorted(t), betw) if order else None
            if seq is not None:
                used = [f for f in rest if f.kind == "between" and set(f.args) <= t]
                rest = [f for f in rest if f not in used]
                out.append((f"{', '.join(nm(i) for i in seq)} are collinear, in this order", fl + used, tok, "order"))
                continue
            names = sorted(nm(i) for i in t)
            out.append((f"{', '.join(names)} are collinear", fl, tok, "col"))
        for f in rest:
            out.append((f.text(byid), [f], tok, f.kind))
    out.sort(key=lambda r: (KIND_ORDER.get(r[3], 99), r[0]))
    return [(t, fl, tok) for t, fl, tok, _ in out]


def compact_lines(results, byid):
    items = [(r.fact, (r.classification, r.where if r.classification == "partial" else frozenset())) for r in results]
    byfact = {r.fact: r for r in results}
    lines = []
    for cls in ("forced", "partial"):
        for text, fl, tok in merge_facts([i for i in items if i[1][0] == cls], byid, order=True):
            if cls == "forced":
                lines.append(f"forced: {text}")
            else:
                r = byfact[fl[0]]
                lines.append(f"partial: {text} [{r.support}/{r.total} realizations]")
    return lines

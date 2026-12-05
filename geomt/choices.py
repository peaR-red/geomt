from __future__ import annotations
import itertools, math
from collections import Counter
from dataclasses import dataclass, field

import numpy as np

from . import facts as F

MAX_SETS = 40
EXACT_KINDS = ("inc", "col", "eqdist", "eqangle")


@dataclass
class LineOrder:
    names: list                 
    patterns: list              
    forced: bool                
    kind: str = "line"


@dataclass
class Explained:
    text: str                   
    support: int
    total: int
    type_determined: bool       
    conditions: list | None     


@dataclass
class TypeRow:
    cells: list                 
    count: int                  
    holds: list                 
    mholds: list = field(default_factory=list)      


@dataclass
class Choices:
    n_samples: int
    n_types: int                
    lines: list = field(default_factory=list)
    explained: list = field(default_factory=list)
    merged: list = field(default_factory=list)     
    types: list = field(default_factory=list)
    groups: list = field(default_factory=list)     
    atoms: list = field(default_factory=list)      

    def explain(self, support):
        sup = frozenset(support)
        conds = next(([a[1]] for a in self.atoms if a[2] == sup), None)
        if conds is None:
            conds = next(([a[1], b[1]] for a, b in itertools.combinations(self.atoms, 2)
                          if a[0] != b[0] and a[2] & b[2] == sup), None)
        td = all(len(sup & frozenset(g)) in (0, len(g)) for g in self.groups)
        return conds, td

    @property
    def varying(self):
        return [l for l in self.lines if not l.forced]


def _xy(off, x, o):
    i = off[o.id]
    return x[i], x[i + 1]


def _extent(pts, off, x):
    if len(pts) < 2:
        return 1.0
    xs = [_xy(off, x, p) for p in pts]
    return max(1.0, max(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in itertools.combinations(xs, 2)))


def _collinear_all(p, q, r, off, samples, scales):
    for x, sc in zip(samples, scales):
        (px, py), (qx, qy), (rx, ry) = _xy(off, x, p), _xy(off, x, q), _xy(off, x, r)
        d = math.hypot(qx - px, qy - py)
        if d < 1e-7 * sc or abs((qx - px) * (ry - py) - (qy - py) * (rx - px)) > 1e-6 * sc * d:
            return False
    return True


def _order(ids, byid, off, x, sc):
    pts = [byid[i] for i in ids]
    a, b = max(itertools.combinations(pts, 2),
               key=lambda pq: math.hypot(*(u - v for u, v in zip(_xy(off, x, pq[0]), _xy(off, x, pq[1])))))
    (ax, ay), (bx, by) = _xy(off, x, a), _xy(off, x, b)
    n = math.hypot(bx - ax, by - ay)
    if n < 1e-9:
        return None
    t = sorted(((((_xy(off, x, p)[0] - ax) * (bx - ax) + (_xy(off, x, p)[1] - ay) * (by - ay)) / n), p.id) for p in pts)
    if any(t[k + 1][0] - t[k][0] < 1e-7 * sc for k in range(len(t) - 1)):
        return None
    order = [i for _, i in t]
    return tuple(order if order[0] < order[-1] else order[::-1])


def _swaps(S, orders, i, j):
    seen = set()
    for o in orders:
        seen.add(o.index(i) < o.index(j))
        if len(seen) == 2:
            return True
    return False


def _prune_unseparable(S, orders, byid, separable):
    drop = set()
    for h in S:
        if not byid[h].hidden:
            continue
        for q in S:
            if q != h and q not in drop and _swaps(S, orders, h, q) and not separable(byid[h], byid[q]):
                drop.add(h)
                break
    return frozenset(S) - drop


@dataclass
class LineSet:
    ids: tuple                  
    orders: list                

    def alternatives(self, order):
        out = set()
        for k in range(len(order) - 1):
            o = list(order)
            o[k], o[k + 1] = o[k + 1], o[k]
            out.add(tuple(o) if o[0] < o[-1] else tuple(o[::-1]))
        out.discard(tuple(order))
        return sorted(out)


def find_lines(objs, off, samples, free_ids, separable=None, determined=None):
    byid = {o.id: o for o in objs}
    pts = [o for o in objs if o.kind == "point" and (not o.hidden or (o.id not in free_ids and (determined is None or determined(o))))]
    allpts = [o for o in objs if o.kind == "point"]
    scales = [_extent(allpts, off, x) for x in samples]

    sets = set()
    for p, q in itertools.combinations(pts, 2):
        S = [p.id, q.id] + [r.id for r in pts if r is not p and r is not q
                            and _collinear_all(p, q, r, off, samples, scales)]
        if len(S) >= 3 and _collinear_all(p, q, p, off, samples, scales) is False:
            continue                                         
        if len(S) >= 3:
            sets.add(frozenset(S))
    sets = [s for s in sets if not any(s < t for t in sets)]
    sets.sort(key=lambda s: (-len(s), sorted(s)))

    out, done = [], set()
    for S in sets[:MAX_SETS]:
        orders = [_order(S, byid, off, x, sc) for x, sc in zip(samples, scales)]
        if any(o is None for o in orders):
            continue
        if separable is not None and len(set(orders)) > 1:
            S2 = _prune_unseparable(S, orders, byid, separable)
            if S2 != frozenset(S):
                if len(S2) < 3:
                    continue
                S = S2
                orders = [_order(S, byid, off, x, sc) for x, sc in zip(samples, scales)]
                if any(o is None for o in orders):
                    continue
        if frozenset(S) in done:
            continue
        done.add(frozenset(S))
        out.append(LineSet(tuple(sorted(S)), orders))
    return out, byid, (lambda ids, x: _order(ids, byid, off, x, _extent(allpts, off, x)))


MAX_CYCLE_POINTS = 100
CYC_CHUNK = 4000


def _circ_of(P, a, b, c):
    ax, ay, bx, by, cx, cy = P[a, 0], P[a, 1], P[b, 0], P[b, 1], P[c, 0], P[c, 1]
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    a2, b2, c2 = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
    with np.errstate(divide="ignore", invalid="ignore"):
        ux = (a2 * (by - cy) + b2 * (cy - ay) + c2 * (ay - by)) / d
        uy = (a2 * (cx - bx) + b2 * (ax - cx) + c2 * (bx - ax)) / d
    return ux, uy, np.hypot(ax - ux, ay - uy), d


def _concyclic_sets(pts, off, samples, scales):
    n = len(pts)
    if n < 4 or n > MAX_CYCLE_POINTS or not samples:
        return []
    Ps = [np.array([[x[off[o.id]], x[off[o.id] + 1]] for o in pts]) for x in samples]
    T = np.fromiter(itertools.chain.from_iterable(itertools.combinations(range(n), 3)), np.intp).reshape(-1, 3)
    found = set()
    for lo in range(0, len(T), CYC_CHUNK):
        t = T[lo:lo + CYC_CHUNK]
        rows, mask = np.arange(len(t)), None
        for P, sc in zip(Ps, scales):
            tt = t[rows]
            ux, uy, R, d = _circ_of(P, tt[:, 0], tt[:, 1], tt[:, 2])
            ok = np.isfinite(R) & (np.abs(d) > 1e-9 * sc * sc)
            D = np.hypot(P[None, :, 0] - ux[:, None], P[None, :, 1] - uy[:, None])
            with np.errstate(invalid="ignore"):
                m = ok[:, None] & (np.abs(D - R[:, None]) <= 1e-6 * sc)
            mask = m if mask is None else (mask & m)
            keep = np.nonzero(mask.sum(1) >= 4)[0]
            rows, mask = rows[keep], mask[keep]
            if not len(rows):
                break
        for r in range(len(rows)):
            found.add(frozenset(np.nonzero(mask[r])[0].tolist()))
    sets = [frozenset(pts[i].id for i in s) for s in found]
    sets = [s for s in sets if not any(s < t for t in sets)]
    sets.sort(key=lambda s: (-len(s), sorted(s)))
    return sets


def _cyc_order(ids, byid, off, x, sc):
    pts = [byid[i] for i in ids]
    P = np.array([[x[off[o.id]], x[off[o.id] + 1]] for o in pts])
    d2 = ((P[:, None, :] - P[None, :, :]) ** 2).sum(-1)
    i, j = np.unravel_index(int(np.argmax(d2)), d2.shape)
    ab = P[j] - P[i]
    area = np.abs(ab[0] * (P[:, 1] - P[i, 1]) - ab[1] * (P[:, 0] - P[i, 0]))
    k = int(np.argmax(area))
    ux, uy, R, d = _circ_of(P, np.array([i]), np.array([j]), np.array([k]))
    if not np.isfinite(R[0]) or abs(d[0]) < 1e-12 * sc * sc:
        return None
    th = np.arctan2(P[:, 1] - uy[0], P[:, 0] - ux[0])
    o = np.argsort(th)
    gaps = np.diff(np.concatenate([th[o], [th[o][0] + 2 * math.pi]]))
    if float(gaps.min()) * R[0] < 1e-7 * sc:
        return None
    seq = [pts[t].id for t in o]
    m = seq.index(min(seq))
    seq = seq[m:] + seq[:m]
    if len(seq) > 2 and seq[1] > seq[-1]:
        seq = [seq[0]] + seq[1:][::-1]
    return tuple(seq)


def _prune_hidden_cyclic(S, byid, separable):
    drop = {h for h in S if byid[h].hidden and any(q != h and not separable(byid[h], byid[q]) for q in S)}
    return frozenset(S) - drop


@dataclass
class CycleSet:
    ids: tuple
    orders: list

    def alternatives(self, order):
        out, n = set(), len(order)
        for k in range(n):
            o = list(order)
            o[k], o[(k + 1) % n] = o[(k + 1) % n], o[k]
            m = o.index(min(o))
            o = o[m:] + o[:m]
            if o[1] > o[-1]:
                o = [o[0]] + o[1:][::-1]
            out.add(tuple(o))
        out.discard(tuple(order))
        return sorted(out)


def find_cycles(objs, off, samples, free_ids, separable=None, determined=None):
    byid = {o.id: o for o in objs}
    pts = [o for o in objs if o.kind == "point" and (not o.hidden or (o.id not in free_ids and (determined is None or determined(o))))]
    allpts = [o for o in objs if o.kind == "point"]
    scales = [_extent(allpts, off, x) for x in samples]
    out, done = [], set()
    for S in _concyclic_sets(pts, off, samples, scales)[:MAX_SETS]:
        orders = [_cyc_order(sorted(S), byid, off, x, sc) for x, sc in zip(samples, scales)]
        if any(o is None for o in orders):
            continue
        if separable is not None and len(set(orders)) > 1:
            S2 = _prune_hidden_cyclic(S, byid, separable)
            if S2 != frozenset(S):
                if len(S2) < 4:
                    continue
                S = S2
                orders = [_cyc_order(sorted(S), byid, off, x, sc) for x, sc in zip(samples, scales)]
                if any(o is None for o in orders):
                    continue
        if frozenset(S) in done:
            continue
        done.add(frozenset(S))
        out.append(CycleSet(tuple(sorted(S)), orders))
    return out, byid


def analyze_choices(objs, off, samples, pos, free_ids, separable=None, determined=None, fact_sets=None):
    m = len(samples)
    if m < 2:
        return None
    lines_found, byid, _ = find_lines(objs, off, samples, free_ids, separable, determined)
    cycles_found = find_cycles(objs, off, samples, free_ids, separable, determined)[0]
    name = lambda i: byid[i].name

    lines, varying_cells, atoms = [], [], []       
    per_line = []                                  
    for ls, kind in [(l, "line") for l in lines_found] + [(c, "circle") for c in cycles_found]:
        S, orders = ls.ids, ls.orders
        three = len(S) == 3
        pat = (lambda o: o[1]) if three else (lambda o: o)
        sentence, cell = {}, {}
        for o in orders:
            if three:
                a, b = [i for i in o if i != o[1]]
                sentence[pat(o)] = f"{name(o[1])} lies between {name(a)} and {name(b)}"
                cell[pat(o)] = f"{name(o[1])} in the middle"
            else:
                if kind == "circle":
                    cell[pat(o)] = " ".join(name(i) for i in o)
                    sentence[pat(o)] = "cyclic order " + ", ".join(name(i) for i in o)
                else:
                    sentence[pat(o)] = cell[pat(o)] = " < ".join(name(i) for i in o) if not three else ""
                    sentence[pat(o)] = "order " + sentence[pat(o)]
        cnt = Counter(pat(o) for o in orders)
        lines.append(LineOrder([name(i) for i in sorted(S)], [(sentence[k], c) for k, c in cnt.most_common()],
                               len(cnt) == 1, kind))
        if len(cnt) > 1:
            per_line.append([pat(o) for o in orders])
            varying_cells.append(cell)
            for k in cnt:
                atoms.append((len(per_line) - 1, sentence[k],
                              frozenset(j for j, o in enumerate(orders) if pat(o) == k)))
    sigs = [tuple(col[j] for col in per_line) for j in range(m)]
    groups = {}
    for j, sg in enumerate(sigs):
        groups.setdefault(sg, []).append(j)

    
    explained, merged, rows, row_groups = [], [], [], []
    if per_line:
        if fact_sets is None or len(fact_sets) != m:
            fact_sets = F.sample_fact_sets(objs, off, samples, pos)
        keys = Counter(k for fs in fact_sets for k in fs)
        partial = []
        for key, c in sorted(keys.items(), key=lambda kv: F.Fact(*kv[0]).text(byid)):
            fact = F.Fact(*key)
            if 2 <= c < m and fact.kind in EXACT_KINDS:
                partial.append((key, fact, frozenset(j for j, fs in enumerate(fact_sets) if key in fs)))
        for key, fact, sup in partial:
            conds = next(([a[1]] for a in atoms if a[2] == sup), None)
            if conds is None:
                conds = next(([a[1], b[1]] for a, b in itertools.combinations(atoms, 2)
                              if a[0] != b[0] and a[2] & b[2] == sup), None)
            td = all(len(sup & frozenset(g)) in (0, len(g)) for g in groups.values())
            explained.append(Explained(fact.text(byid), len(sup), m, td, conds))
        msup = []
        for text, fl, sup in F.merge_facts([(fact, sup) for _, fact, sup in partial], byid):
            conds = next(([a[1]] for a in atoms if a[2] == sup), None)
            if conds is None:
                conds = next(([a[1], b[1]] for a, b in itertools.combinations(atoms, 2)
                              if a[0] != b[0] and a[2] & b[2] == sup), None)
            td = all(len(sup & frozenset(g)) in (0, len(g)) for g in groups.values())
            merged.append(Explained(text, len(sup), m, td, conds))
            msup.append(sup)
        for sg, g in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            holds = []
            for _, _, sup in partial:
                k = len(sup & frozenset(g))
                holds.append("yes" if k == len(g) else "no" if k == 0 else "some")
            mholds = []
            for sup in msup:
                k = len(sup & frozenset(g))
                mholds.append("yes" if k == len(g) else "no" if k == 0 else "some")
            rows.append(TypeRow([varying_cells[v][p] for v, p in enumerate(sg)], len(g), holds, mholds))
            row_groups.append(list(g))
    return Choices(m, len(groups), lines, explained, merged, rows, row_groups, atoms)

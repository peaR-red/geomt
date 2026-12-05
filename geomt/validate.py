from __future__ import annotations
import itertools, math, time

import numpy as np
from dataclasses import dataclass, field

from .elaborate import Program, analyze
from .errors import Diagnostics
from .ir import show_lit, LEq
from .realize import solve_branch

MAX_BRANCHES = 32
CORE_CHECKS = 36
CORE_SECONDS = 20.0


@dataclass
class Validation:
    path: str
    program: Program
    diags: Diagnostics
    sources: dict
    branches: list = field(default_factory=list)
    realized: bool = False
    method_checks: list = field(default_factory=list)  
    summaries: bool = True
    assertions: list = field(default_factory=list)
    implied: list = field(default_factory=list)

    @property
    def valid(self):
        return not self.diags.errors

    @property
    def verdict(self):
        if self.diags.errors:
            return "INVALID"
        return "VALID (with warnings)" if self.diags.warnings else "VALID"


def _all(n):
    return "the only sampled realization" if n == 1 else f"all {n} sampled realizations"


def _where(sources, span):
    if span is None:
        return ""
    lines = sources.get(span.file, [])
    txt = lines[span.line - 1].strip() if 0 < span.line <= len(lines) else ""
    return f"line {span.line}: `{txt}`"


def _sort_diags(diags, main):
    key = lambda d: (d.span is None, d.span.file != main if d.span else False,
                     d.span.file if d.span else "", d.span.line if d.span else 0, d.span.col if d.span else 0)
    diags.items.sort(key=key)


def validate(path, search_paths=(), seed=0, attempts=48, samples=12, choices=True, time_limit=300.0,
             summaries=True, discover=True, paths=False) -> Validation:
    deadline = time.monotonic() + time_limit if time_limit else None
    val = _validate(path, search_paths, seed, attempts, samples, choices, deadline, summaries, discover=discover)
    if paths:
        from .paths import analyze_paths
        for _, res, _ in val.branches:
            if res.status == "ok":
                res.paths = analyze_paths(res)
    _sort_diags(val.diags, path)
    return val


def stage_maps(program):
    ostage = [0] * len(program.objects)
    cstage = [0] * len(program.clauses)
    for ri, r in enumerate(program.records):
        for oi in range(r.o0, r.o1):
            ostage[oi] = ri
        for ci in range(r.c0, r.c1):
            cstage[ci] = ri
    return ostage, cstage


def branches_of(program, cstage):
    single = [(l, cstage[i]) for i, c in enumerate(program.clauses) if len(c.alts) == 1 for l in c.alts[0]]
    multi = [(i, c) for i, c in enumerate(program.clauses) if len(c.alts) > 1]
    total = 1
    for _, c in multi:
        total *= len(c.alts)
    combos = list(itertools.islice(itertools.product(*[range(len(c.alts)) for _, c in multi]), MAX_BRANCHES))
    out = []
    for combo in combos:
        lits = single + [(l, cstage[i]) for (i, c), a in zip(multi, combo) for l in c.alts[a]]
        desc = "(no disjunctions)" if not multi else ", ".join(
            f"line {c.span.line if c.span else '?'} alternative {a + 1}/{len(c.alts)}" for (i, c), a in zip(multi, combo))
        out.append((desc, lits))
    return out, (total if total > MAX_BRANCHES else None)


def minimal_core(program, ostage, lits, k, seed, deadline=None):
    objs = [o for o, s in zip(program.objects, ostage) if s <= k]
    os_ = [s for s in ostage if s <= k]
    pool = sorted({s for _, s in lits if s < k})
    spent, t0 = [0], time.monotonic()

    def bad(subset):
        spent[0] += 1
        sub = [(l, s) for l, s in lits if s == k or s in subset]
        r = solve_branch(objs, os_, sub, seed + 77, 12, 2, False, deadline)
        return r.status in ("inconsistent", "degenerate")

    def out_of_budget():
        return spent[0] >= CORE_CHECKS or time.monotonic() - t0 > CORE_SECONDS

    if out_of_budget():
        return pool, False
    if bad(set()):
        return [], True
    core, n = list(pool), 2
    while len(core) >= 2 and not out_of_budget():
        chunk = max(1, math.ceil(len(core) / n))
        reduced = False
        for i in range(0, len(core), chunk):
            cand = core[:i] + core[i + chunk:]
            if out_of_budget():
                break
            if bad(set(cand)):
                core, n, reduced = cand, max(n - 1, 2), True
                break
        if not reduced:
            if n >= len(core):
                break
            n = min(len(core), n * 2)
    if len(core) == 1 and not out_of_budget():
        if bad(set()):
            core = []
    return core, not out_of_budget() or len(core) <= 1


def _span_text(sources, sp):
    lines = sources.get(sp.file, [])
    if not (0 < sp.line <= len(lines)):
        return ""
    txt = lines[sp.line - 1]
    if sp.multiline:
        return txt[sp.col - 1:].rstrip() + " ..."
    return (txt[sp.col - 1:sp.end - 1] if sp.end > sp.col else txt.strip()).strip()


def _lit_where(sources, l):
    sp = getattr(l, "span", None)
    if sp is None:
        return ""
    if not (0 < sp.line <= len(sources.get(sp.file, []))):
        return f"{sp.file.split('/')[-1]}:{sp.line}"
    out = f"{sp.file.split('/')[-1]}:{sp.line}:{sp.col}: `{_span_text(sources, sp)}`"
    via = getattr(l, "via", ())
    if via:
        call = via[0][1]
        out += (f" (in `.{via[-1][0]}`, called at {call.file.split('/')[-1]}:{call.line}:{call.col}: "
                f"`{_span_text(sources, call)}`)")
    return out


def _blame_span(program, info, res, rec, k):
    own = {id(l) for l, s in info["lits"] if s == k}
    nxt = program.records[k + 1].span if k + 1 < len(program.records) else None
    for l, _ in res.blame:
        sp = getattr(l, "span", None)
        if id(l) in own and sp is not None and rec is not None and sp.file == rec.span.file \
                and sp.line >= rec.span.line and (nxt is None or nxt.file != sp.file or sp.line < nxt.line) \
                and (sp.end > sp.col or sp.multiline):
            return sp
    return None


def _stmt_text(program, sources, ri):
    r = program.records[ri]
    return f"line {r.span.line}: `{r.text}`"


def _validate(path, search_paths, seed, attempts, samples, choices, deadline, summaries=True,
              fallback=False, discover=True) -> Validation:
    diags = Diagnostics()
    if fallback:
        diags.info("I330", "this run uses no method summaries: the eliminated witnesses of a method call could not be "
                   "reconstructed, so the construction was realized with every scratch object searched (as in v0.1.4)", None)
    program, sources = analyze(path, diags, search_paths, summaries)
    val = Validation(path, program, diags, sources)
    val.summaries = summaries
    if diags.errors:
        diags.info("I302", "realization skipped because of the errors above", None)
        return val

    ostage, cstage = stage_maps(program)
    branches, truncated = branches_of(program, cstage)
    if truncated:
        diags.warning("W304", f"{truncated} disjunctive branches; only the first {MAX_BRANCHES} are checked")

    for bi, (desc, lits) in enumerate(branches):
        res = solve_branch(program.objects, ostage, lits, seed + 1000 * bi, attempts, samples, choices, deadline,
                           program.shadows, discover)
        val.branches.append((desc, res, {"lits": lits}))
    if summaries and any(b[1].status == "lift_failed" for b in val.branches):
        return _validate(path, search_paths, seed, attempts, samples, choices, deadline, False, True, discover)
    val.realized = True

    from .methodcheck import check_methods
    val.method_checks = check_methods(program, diags, seed, attempts, deadline)
    if diags.errors:
        return val

    for desc, res, _ in val.branches:
        ch = res.choices
        if res.status == "ok" and ch and ch.explained and ch.n_types > 1:
            exp = ch.merged or ch.explained
            prefix = "" if len(val.branches) == 1 else f"branch [{desc}]: "
            notes = [f"{e.text}: {e.support} of {e.total} sampled realizations"
                     + (" (decided by the configuration type)" if e.type_determined else "") for e in exp[:4]]
            notes.append("points forced onto a line can occur in different orders; GeoMT lines have no direction"
                         + ("; points forced onto a circle can occur in different cyclic orders"
                            if any(l.kind == "circle" and not l.forced for l in ch.lines) else ""))
            notes.append("to select one case, state it: `X.between(P,Q)` or `X.beyond(P,Q)` from the `basic` module, "
                         "or an inequality such as `dist(P,X) < dist(P,Q)`; the report has the full case table")
            diags.info("I310", prefix + f"the construction has {ch.n_types} configuration types and "
                       f"{len(exp)} relation(s) that hold only in some of them", None, notes)

    for desc, res, _ in val.branches:
        _scratch_coincidence(diags, res, "" if len(val.branches) == 1 else f"branch [{desc}]: ")
    _implied_statements(val)

    ok = [b for b in val.branches if b[1].status == "ok"]
    for bi, (desc, res, info) in [(i, b) for i, b in enumerate(val.branches) if b[1].status != "ok"]:
        sev = diags.error if not ok else diags.warning
        prefix = "" if len(val.branches) == 1 else f"branch [{desc}]: "
        if res.status == "timeout":
            diags.error("E305", prefix + "realization stopped at the time limit; this branch is undecided", None,
                        ["raise it with --time-limit, or reduce --attempts"])
            continue
        k = res.fail_stage
        rec = program.records[k] if k is not None and k < len(program.records) else None
        span = rec.span if rec else None
        notes = []
        if rec is not None:
            core, complete = minimal_core(program, ostage, info["lits"], k, seed + 1000 * bi,
                                          deadline)
            if core:
                notes.append("cannot hold together with " + ("these earlier statements" if complete
                                                              else "(a subset of) these earlier statements") + ":")
                notes += [f"  {_stmt_text(program, sources, c)}" for c in core]
            else:
                notes.append("this statement is unsatisfiable on its own"
                             if any(s == k for _, s in info["lits"]) else
                             "no earlier statement is involved")
            first = [r for r in range(k) if any(s == r for _, s in info["lits"])]
            if core and len(core) < len(first):
                notes.append(f"(the other {len(first) - len(core)} earlier constraint statement(s) are not needed for the conflict)")
        if res.status == "degenerate":
            sev("E302", prefix + "the constraints force a degeneracy: " + res.issues[0], span,
                [*res.issues[1:6], *notes,
                 "every non-degenerate attempt failed; objects are assumed distinct unless the construction forces otherwise"])
        else:
            blame = []
            for l, r in res.blame:
                at = _lit_where(sources, l)
                blame.append(f"{show_lit(l)}   (residual {r:.2g})" + (f"   <- {at}" if at else "")
                             + (f"   [method call {l.src}]" if getattr(l, "src", None) else ""))
            sub = _blame_span(program, info, res, rec, k) if rec is not None else None
            if sub is not None:
                span = sub
            sev("E301", prefix + f"no configuration satisfying all constraints was found "
                f"({res.attempts} solver runs; best residual {res.max_residual:.2g} while keeping objects distinct)",
                span,
                notes + (["most violated at the best attempt:"] + ["  " + b for b in blame] if blame else []) +
                ["this is numerical evidence, not a proof: the constraints are almost certainly inconsistent"])
    if program.assertions and not diags.errors:
        _assertions(val, seed, attempts, samples, choices, deadline, discover)
    return val


def _implied_statements(val):
    ok = [b for b in val.branches if b[1].status == "ok"]
    if not ok:
        return
    key = lambda im: (im.stage, tuple(id(l) for l in im.lits))
    common = {key(im): im for im in ok[0][1].implied}
    for b in ok[1:]:
        have = {key(im) for im in b[1].implied}
        common = {k: im for k, im in common.items() if k in have}
    p = val.program
    atom = lambda l: l.span if getattr(l, "span", None) is not None else id(l)
    total = {}                                         
    for l, st in ok[0][2]["lits"]:
        if l.pos:
            total[(st, atom(l))] = total.get((st, atom(l)), 0) + 1
    atoms = {}
    for im in sorted(common.values(), key=lambda im: im.stage):
        atoms.setdefault((im.stage, atom(im.lits[0])), []).append(im)
    val.implied = []
    for (st, ak), ims in atoms.items():
        lits = [l for im in ims for l in im.lits]
        merged = type(ims[0])(st, lits, min(im.n for im in ims), max(im.residual for im in ims),
                              "ineq" if any(im.kind == "ineq" for im in ims) else "eq",
                              max(im.probed for im in ims), len(lits) >= total.get((st, ak), len(lits)))
        val.implied.append(merged)
    for im in val.implied:
        l0 = im.lits[0]
        via = getattr(l0, "via", ())
        if via:
            sp = via[0][1]
            what = _span_text(val.sources, sp) or p.records[im.stage].text
        else:
            sp = l0.span or p.records[im.stage].span
            if getattr(l0, "src", None) is not None:
                what = p.records[im.stage].text
            else:
                what = (_span_text(val.sources, l0.span) if l0.span is not None else "") or show_lit(l0)
        sure = (f"it holds in {_all(im.n)} of them (worst residual {im.residual:.1e})"
                if im.kind == "eq" else f"it holds in {_all(im.n)} of them")
        if im.full:
            head = f"`{what}` is implied by the statements above it: {sure}"
            notes = ["it constrains nothing new: the statements above it already force it, so it is a theorem of the "
                     "construction so far (or a redundant premise)"]
        else:
            head = (f"part of `{what}` is implied by the statements above it: " + "; ".join(show_lit(l) for l in im.lits)
                    + f" (in {_all(im.n)} of them"
                    + (f"; worst residual {im.residual:.1e})" if im.kind == "eq" else ")"))
            notes = ["the rest of the statement is new information; only the listed parts add nothing"]
        if isinstance(l0, LEq) and l0.absolute and im.full:
            notes.append("the number is not a free premise: the earlier statements determine it")
        if im.kind == "ineq":
            notes.append(f"an inequality is an open condition: the samples satisfy it, and {im.probed} solver run(s) "
                         "that tried to find a realization violating it found none; evidence, not a proof")
        if im.n == 1:
            notes.append("the statements above it leave a single sampled realization here (a rigid figure, or other "
                         "discrete choices were not sampled): if they admit another configuration this statement "
                         "may be selecting one")
        notes.append("numerical evidence over sampled realizations, not a proof; `assert` states a consequence on purpose")
        val.diags.info("I340", head, sp, notes)


def _free_hints(r):
    from .assertions import witness_form
    out = []
    for name, kind, stmt in r.free_refs:
        out.append(f"`{name}` is a free {kind} of the file: nothing determines it (it keeps continuous freedom of its own), "
                   f"so `{stmt}` speaks about an arbitrary {kind} `{name}`, not about \"some {kind}\"")
        out.append(f"to say that such a {kind} exists, declare it inside the assertion as a witness (`{kind}: _{name}` on one line, "
                   f"`{witness_form(stmt, name)}` on the next); to talk about one particular {kind}, construct it in the file "
                   f"and the assertion tests the statement on that")
    return out


def _scratch_coincidence(diags, res, prefix):
    if res.status != "ok" or not res.analysis or not res.samples:
        return
    ctx = res.analysis[0]
    n = len(res.samples[0])
    vis = [o for o in ctx.objs if o.kind == "point" and not o.hidden and ctx.off[o.id] + 2 <= n]
    hid = [o for o in ctx.objs if o.kind == "point" and o.hidden and ctx.off[o.id] + 2 <= n]
    if not vis or not hid:
        return
    X = np.array(res.samples)
    V = np.stack([X[:, ctx.off[o.id]:ctx.off[o.id] + 2] for o in vis], 1)
    ext = np.maximum(1e-9, np.abs(V - V.mean(axis=1, keepdims=True)).max(axis=(1, 2)))
    seen = set()
    for h in hid:
        H = X[:, ctx.off[h.id]:ctx.off[h.id] + 2]
        close = np.abs(V - H[:, None, :]).max(axis=2) < 1e-7 * ext[:, None]
        for j in np.nonzero(close.any(axis=0))[0]:
            key = (h.owner or h.name.split("._")[0], vis[j].name)
            if key in seen:
                continue
            seen.add(key)
            c = int(close[:, j].sum())
            diags.warning("W403", prefix + f"the scratch point `{h.name}` coincides with `{vis[j].name}` in {c} of "
                          f"{len(X)} sampled realizations", None,
                          ["a hidden point of a method body may coincide with a declared point (by policy), but the "
                           "objects built from it are then usually not determined: e.g. a line through it and that point",
                           "if the body means `the other intersection` / `a different point`, say so in the body: "
                           "`point: {_f,_g} && dist(_,_a) > 0 -> _d`",
                           "numerical evidence over the samples, not a proof"])
            if len(seen) >= 6:
                return


def _assertions(val, seed, attempts, samples, choices, deadline, discover):
    from .assertions import resolve_all
    val.assertions = resolve_all(val.program, val.branches, seed, attempts, samples, choices, deadline, discover)
    a_by = {a.name: a for a in val.program.assertions}
    for r in val.assertions:
        kind = "global assertion" if r.is_global else "local assertion"
        ev = (f"{r.n_true} of {r.n} sampled realizations" if r.n else "no realization")
        notes = []
        if r.hyp:
            notes.append("under the hypotheses: " + "; ".join(h.strip() for h in r.hyp))
        if r.status == "forced":
            val.diags.info("I401", f"{kind} `{r.name}` is forced: it holds in {_all(r.n)}", r.span,
                           notes + (["numerical evidence over the samples, not a proof"]))
        elif r.status == "partial":
            notes.append(f"true in {r.n_true} and false in {r.n_false} of {r.n} sampled realizations"
                         + (f"; undefined in {r.n_undef}" if r.n_undef else ""))
            if r.conditions:
                notes.append("it holds exactly when: " + " and ".join(r.conditions))
            if r.fails_when:
                notes.append("it fails exactly when: " + " and ".join(r.fails_when))
            for sd in r.sides:
                notes.append("in the samples it holds exactly when: " + sd
                             + " (the construction does not force this; state it, e.g. with `.between`, to select the case)")
            notes.append("the report has the case table" if r.cases else
                         "it depends on the free parameters of the figure or on a choice that is not an order of "
                         "points on a line; add hypotheses to select the case you mean")
            notes += _free_hints(r)
            val.diags.warning("W401", f"{kind} `{r.name}` holds only in some configurations", r.span, notes)
        elif r.status == "false":
            bad = [u for u in r.units if u.kind == "test" and u.false]
            notes += [f"line {u.line}: `{u.text.strip()}` fails in {u.false} of {r.n} sampled realizations" for u in bad]
            if r.failing:
                notes.append("in the first failing realization: " + "; ".join(r.failing))
            if r.counterexample:
                notes.append("objects named by the failing statement(s) there: " + r.counterexample)
            notes += _free_hints(r)
            val.diags.error("E401", f"{kind} `{r.name}` is false: it fails in {_all(r.n)}",
                            r.span, notes)
        else:
            val.diags.warning("W402", f"{kind} `{r.name}` could not be resolved: " + (r.reason or "no verdict"),
                              r.span, notes)

from __future__ import annotations
import datetime
from collections import Counter

from . import __version__
from .ir import show_clause
from .validate import _free_hints


def render_diag(d, sources):
    out = [f"{d.severity}[{d.code}]: {d.message}"]
    if d.span:
        sp = d.span
        out.append(f"  --> {sp}")
        lines = sources.get(sp.file, [])
        if 0 < sp.line <= len(lines):
            txt, gut = lines[sp.line - 1], str(sp.line)
            out.append(f"{gut:>5} | {txt}")
            width = max(1, (sp.end - sp.col) if sp.end > sp.col else 1)
            if sp.multiline:
                width = max(1, len(txt.rstrip()) - sp.col + 1)
            out.append(f"{'':>5} | {' ' * (sp.col - 1)}{'^' * width}")
    out += [f"      = note: {n}" for n in d.notes]
    return "\n".join(out)


def _h(title, ch="-"):
    return f"\n{title}\n{ch * len(title)}"


def _audit_lines(mc):
    if mc.status == "skipped":
        return [f"    self-check:   skipped ({'; '.join(mc.detail) or 'no reason recorded'})"]
    head = {"ok": "realized on its own (generic, non-degenerate)",
            "unsatisfiable": "UNSATISFIABLE: the body can never hold (E303)",
            "degenerate": "DEGENERATE: only satisfiable with coinciding objects (E304)",
            "undecided": "undecided (time limit)"}[mc.status]
    out = [f"    self-check:   {head}; {mc.branches_ok}/{mc.branches} branch(es), {mc.attempts} solver run(s)"]
    if mc.status == "ok":
        if mc.conditions:
            out.append(f"    arguments:    the body constrains them: {mc.conditions} independent condition(s) on "
                       f"({', '.join(mc.involved)}); callers must supply arguments satisfying them")
        else:
            out.append("    arguments:    unconstrained (any generic arguments work)")
        outs = ", ".join(mc.outs)
        out.append(f"    outputs:      {outs}: " + ("fully determined by the arguments" if mc.out_free == 0 else
                                                     f"{mc.out_free} degree(s) of freedom remain for the caller to choose"))
    out += [f"    {d}" for d in mc.detail]
    return out




DETAIL = {"brief": (15, 5, 5), "normal": (60, 15, 10), "full": (None, None, None)}


def _cap(items, n, flag="--report-detail full"):
    if n is None or len(items) <= n:
        return list(items), None
    return list(items[:n]), f"... {len(items) - n} more ({flag} prints them all)"


def build_report(val, detail="normal", limit=None) -> str:
    nf, nl, ni = DETAIL[detail]
    if limit is not None:
        nf = nl = ni = limit
    p, L = val.program, []
    L += ["GeoMT validation report", "=" * 23,
          f"File:      {val.path}",
          f"Generated: {datetime.datetime.now():%Y-%m-%d %H:%M:%S}   (GeoMT {__version__})",
          f"Verdict:   {val.verdict}"]

    vis = [o for o in p.objects if not o.hidden]
    hid = [o for o in p.objects if o.hidden]
    kc, kh = Counter(o.kind for o in vis), Counter(o.kind for o in hid)
    nlit = sum(len(a) for c in p.clauses for a in c.alts[:1])
    L.append(_h("1. Summary"))
    L += [f"Objects:      {kc['point']} point(s), {kc['line']} line(s), {kc['circle']} circle(s) declared; "
          f"{len(hid)} hidden (from method expansions: {kh['point']}p/{kh['line']}l/{kh['circle']}c)",
          f"Constraints:  {len(p.clauses)} clause(s), {nlit} literal(s) in the first alternatives",
          f"Methods:      {len(p.defined)} defined in this file, {len(p.imports)} import statement(s)",
          f"Diagnostics:  {len(val.diags.errors)} error(s), {len(val.diags.warnings)} warning(s)"]
    imp = getattr(val, "implied", [])
    if imp:
        full = sum(1 for im in imp if getattr(im, "full", True))
        L.append(f"Implied:      {full} statement(s) already follow from the earlier ones"
                 + (f", {len(imp) - full} in part" if len(imp) > full else "") + " (I340)")
    if p.assertions:
        c = Counter(r.status for r in getattr(val, "assertions", []))
        L.append(f"Assertions:   {len(p.assertions)} declared: " + (", ".join(f"{c[k]} {k}" for k in
                 ("forced", "partial", "false", "undetermined") if c[k]) or "not evaluated"))
    if val.realized:
        okb = sum(1 for b in val.branches if b[1].status == "ok")
        L.append(f"Realization:  {okb} of {len(val.branches)} branch(es) have a generic, non-degenerate realization")
    else:
        L.append("Realization:  not attempted (static errors)")

    L.append(_h("2. Diagnostics"))
    L += [render_diag(d, val.sources) + "\n" for d in val.diags.items] or ["(none)"]

    L.append(_h("3. Imports"))
    if not p.imports:
        L.append("(none)")
    for im in p.imports:
        L.append(f"line {im.span.line}: from module `{im.module}` ({im.path})")
        L.append(f"    imported:     {', '.join(im.names) or '(nothing)'}")
        L.append(f"    dependencies: {', '.join(im.deps) or '(none)'}  [private to the module; not added to your namespace]")

    L.append(_h("4. Method definitions"))
    checks = {id(m): mc for m, mc in zip(p.defined, getattr(val, "method_checks", []))}
    if not p.defined:
        L.append("(none)")
    for m in p.defined:
        deps = ", ".join(sorted(f"{d.name}({d.rkind})" for d in m.deps)) or "none"
        L.append(f"line {m.span.line}: {m.signature()}   [{'REJECTED' if m.poisoned else 'ok'}]")
        L.append(f"    statements: {len(m.body)}; depends on methods: {deps}; "
                 f"visible globals at definition: {', '.join(sorted(m.snapshot)) or 'none'}")
        mc = checks.get(id(m))
        if mc is not None:
            L += _audit_lines(mc)

    L.append(_h("5. Objects"))
    L.append(f"{'name':<22}{'kind':<8}{'declared at':<26}notes")
    for o in p.objects:
        loc = f"{o.span.file.split('/')[-1]}:{o.span.line}" if o.span else "?"
        L.append(f"{o.name:<22}{o.kind:<8}{loc:<26}{'hidden, created by ' + o.owner if o.hidden else ''}")

    implied = {id(l) for im in getattr(val, "implied", []) for l in im.lits}
    L.append(_h("6. Relations (source statement -> lowered constraints)"))
    if not p.records:
        L.append("(none)")
    for r in p.records:
        L.append(f"line {r.span.line:<4}{r.text}")
        hidden = [o.name for o in p.objects[r.o0:r.o1] if o.hidden]
        if hidden:
            L.append(f"    creates hidden objects: {', '.join(hidden)}")
        for c in p.clauses[r.c0:r.c1]:
            L.append(f"    => {show_clause(c)}" + ("   [implied by the statements above]"
                                                  if len(c.alts) == 1 and c.alts[0] and all(id(l) in implied for l in c.alts[0]) else ""))

    L.append(_h("7. Realization"))
    if not val.realized:
        L.append("(skipped)")
    for desc, r, _ in val.branches:
        L.append(f"branch {desc}: {r.status.upper()}")
        if r.status == "ok":
            L.append(f"    distinct visible realizations found: {r.nsol}; max residual {r.max_residual:.1e}")
            L.append(f"    degrees of freedom of the declared figure (modulo similarity): {r.dof}"
                     + ("  [rigid: fully determined up to similarity]" if r.dof == 0 else "")
                     + (f"   ({r.dof_total - r.dof} more in hidden method witnesses)" if r.dof_total != r.dof else ""))
            forced = sum(fr.classification == "forced" for fr in r.fact_results)
            partial = sum(fr.classification == "partial" for fr in r.fact_results)
            L.append(f"    realization-derived facts: {forced} forced, {partial} partial"
                     + (f"  (as {len(r.fact_lines)} statement(s): equal quantities are chained)"
                        if len(r.fact_lines) != len(r.facts) else ""))
            L.append("    consequences observed in every realization but not declared; partial exact relations indicate sampled discrete ambiguity:")
            shown, more = _cap(r.fact_lines or r.facts, nf)
            L += [f"      - {f}" for f in shown] or ["      (none)"]
            if more:
                L.append("      " + more)
            if getattr(r, "disc_tries", 0):
                L.append(f"    discovery of rare configuration types: {r.disc_tries} flip/solver attempts, "
                         f"{r.discovered} extra sample(s) in chambers the random search had not reached")
            if getattr(r, "special", None):
                rep = sum(1 for f in r.special if f[2] == "replaced")
                drop = sum(1 for f in r.special if f[2] == "dropped")
                kept = len(r.special) - rep - drop
                L.append(f"    genericity: {len(r.special)} sampled realization(s) lay on a special sub-locus of the figure (a relation that "
                         f"holds in them and breaks under a small deformation; an isosceles triangle among the samples of a free one): "
                         f"{rep} replaced by a nearby generic one, {drop} dropped" + (f", {kept} kept" if kept else ""))
            L += _choices_lines(r.choices, nl)
            L += _paths_lines(r.paths, r.choices)
        elif r.status == "degenerate":
            shown, more = _cap(r.issues, ni)
            L += [f"    - {i}" for i in shown] + ([f"    {more}"] if more else [])
        else:
            L += [f"    most violated: {show_clause_lit(l)} (residual {v:.2g})" for l, v in r.blame]
    L += _assertion_lines(val)
    return "\n".join(L) + "\n"


def _assertion_lines(val):
    res = getattr(val, "assertions", [])
    if not val.program.assertions:
        return []
    L = [_h("8. Assertions")]
    if not res:
        return L + ["(not evaluated: the construction has errors)"]
    word = {"forced": "FORCED (true)", "partial": "PARTIAL", "false": "FALSE", "undetermined": "UNDETERMINED"}
    for r in res:
        L.append(f"line {r.span.line}: {'global' if r.is_global else 'local'} assertion {r.name}: {word[r.status]}")
        if r.hyp:
            L.append("    hypotheses:   " + "; ".join(r.hyp))
        if r.n:
            L.append(f"    evidence:     {r.n} sampled realization(s) in {r.contexts} context(s): "
                     f"{r.n_true} true, {r.n_false} false, {r.n_undef} undefined")
        if r.reason:
            L.append(f"    note:         {r.reason}")
        for u in r.units:
            if u.kind == "test":
                L.append(f"    line {u.line:<4}{u.text}   [true {u.true}, false {u.false}, undefined {u.undef}]")
        if r.conditions:
            L.append("    it holds exactly when: " + " and ".join(r.conditions))
        if r.fails_when:
            L.append("    it fails exactly when: " + " and ".join(r.fails_when))
        for sd in r.sides:
            L.append("    in the samples it holds exactly when: " + sd)
        if r.cases:
            L.append("    case table (configuration types of the context):")
            L += [f"      {c}" for c in r.cases]
        if r.status in ("false", "partial") and (r.counterexample or r.failing):
            if r.failing:
                L.append("    in the first failing realization: " + "; ".join(r.failing))
            if r.counterexample:
                L.append("    objects named by the failing statement(s) there: " + r.counterexample)
        for h in _free_hints(r):
            L.append(f"    hint:         {h}")
        L.append("    (numerical evidence over sampled realizations, not a proof)")
    return L


def _choices_lines(ch, nl=15):
    if ch is None:
        return []
    out = []
    shown = [l for l in ch.lines if not l.forced or any("." in n and "#" in n for n in l.names)]
    for kind, head in (("line", "order of points forced onto a common line (hidden method points included):"),
                       ("circle", "cyclic order of points forced onto a common circle (up to rotation and reflection):")):
        sel = [l for l in shown if l.kind == kind]
        if not sel:
            continue
        out.append("    " + head)
        head_lines, more = _cap(sel, nl)
        for l in head_lines:
            out.append(f"      {{{', '.join(l.names)}}}: " + ("; ".join(f"{t} ({c}x)" for t, c in l.patterns)
                                                            + ("" if not l.forced else "   [same in every sample]")))
        if more:
            out.append("      " + more)
    if ch.n_types > 1 and ch.types:
        var = ch.varying
        out.append(f"    configuration types: {ch.n_types} over {ch.n_samples} sampled realizations "
                   "(no continuous deformation changes the order of points forced onto a line"
                   + (" or the cyclic order of points forced onto a circle)" if any(v.kind == "circle" for v in var) else ")"))
        exp = ch.merged or ch.explained
        head = ["#", "samples"] + [f"L{i + 1}" for i in range(len(var))] + [f"F{i + 1}" for i in range(len(exp))]
        rows = [[str(i + 1), str(t.count)] + t.cells + (t.mholds if ch.merged else t.holds) for i, t in enumerate(ch.types)]
        w = [max(len(h), *(len(r[k]) for r in rows)) for k, h in enumerate(head)]
        out += [f"      L{i + 1} = " + ("cyclic order around" if v.kind == "circle" else "order along")
                + f" {{{', '.join(v.names)}}}" for i, v in enumerate(var)]
        out += [f"      F{i + 1} = {e.text}" + ("" if e.type_determined else "   [not constant within a type]")
                for i, e in enumerate(exp)]
        out.append("      " + "  ".join(h.ljust(w[k]) for k, h in enumerate(head)))
        out += ["      " + "  ".join(c.ljust(w[k]) for k, c in enumerate(r)) for r in rows]
        for e in exp:
            if e.conditions:
                out.append(f"      {e.text}  <=>  " + "  and  ".join(e.conditions))
    return out


def _paths_lines(rep, ch):
    if rep is None:
        return []
    out = ["    path tracking between the sampled realizations (numerical; `connected` is a certificate, `blocked` and "
           "`stuck` only describe the path that was tried):"]
    for t, n, joined, miss in rep.within:
        if n > 1:
            out.append(f"      type {t + 1}: {joined} of {n} samples joined to the first one by a path"
                       + ("" if joined == n else "; the others were not reached (stuck or blocked): the search may have "
                          "failed, or the type may hold a finer invariant"))
    for a, b, r in rep.between:
        if r.status == "connected":
            out.append(f"      type {a + 1} -> type {b + 1}: CONNECTED by a path ({r.steps} steps): the invariants of "
                       "the configuration types are contradicted; this is a bug, please report it")
        elif r.status == "blocked":
            out.append(f"      type {a + 1} -> type {b + 1}: blocked after {100 * r.progress:.0f}% of the way: "
                       f"{r.wall[0]} and {r.wall[1]} come together")
        else:
            out.append(f"      type {a + 1} -> type {b + 1}: no path found ({100 * r.progress:.0f}% of the way, stuck)")
    out.append(f"      {rep.tracked} path(s) tracked")
    return out


def show_clause_lit(l):
    from .ir import show_lit
    return show_lit(l)

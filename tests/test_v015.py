import math, os, sys, unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
from test_geomt import Base
import run_corpus
from geomt import realize as R, summaries as SUM
from geomt.certify import stdlib_methods, certify
from geomt.ir import Obj, LCol, LPerp
from geomt.validate import validate

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, "corpus")

PRELUDE = "import: (perp, midpoint, between, beyond) -> basic\n"


class TestSummaries(Base):
    def test_registry_matches_stdlib_bodies(self):
        el, methods, diags = stdlib_methods()
        found = {m.summary.fingerprint for m in methods}
        self.assertEqual(found, set(SUM.REGISTRY), "a stdlib body drifted away from its certified summary")

    def test_summaries_are_certified(self):
        el, methods, _ = stdlib_methods()
        self.assertEqual(len(methods), len(SUM.REGISTRY))
        for md in methods:
            ok, rep = certify(el, md, 12, 11)
            self.assertTrue(ok, (md.name, rep))

    def test_binding_is_by_structure_not_name(self):
        p = self.write(PRELUDE + """
            method mid2: (point._p, point._q) -> point._r
            {
              line: .points(_p, _q) -> _k
              _k.points(_r)
              dist(_p, _r) = dist(_q, _r)
            }
            point: A, B
            point: .mid2(A, B) -> M
        """)
        v = validate(p, attempts=12)
        self.assertTrue(v.valid)
        self.assertEqual(v.branches[0][1].shadows, 1)
        p = self.write(PRELUDE + """
            method mid3: (point._p, point._q) -> point._r
            {
              line: .points(_p, _q) -> _k
              _k.points(_r)
              dist(_p, _r) = 2 * dist(_q, _r)
            }
            point: A, B
            point: .mid3(A, B) -> M
        """, "other.gmt")
        v = validate(p, attempts=12)
        self.assertTrue(v.valid)
        self.assertEqual(v.branches[0][1].shadows, 0)

    def test_bodies_with_globals_or_user_calls_are_never_summarised(self):
        self.assertIsNone(SUM.lookup(self._method("""
            method m: (point._a, point._b) -> point._c
            {
              line: .points(_a, _b) -> _l
              _l.points(_c)
              dist(_a, _c) = dist(_b, _c)
              _l.points(G)
            }
        """)))

    def _method(self, src):
        from geomt import ast as A
        from geomt.lexer import tokenize
        from geomt.parser import Parser
        from geomt.errors import Diagnostics
        st = Parser(tokenize(src.strip() + "\n", "t"), Diagnostics()).program()
        return next(s for s in st if isinstance(s, A.MethodDef))

    def test_eliminated_witnesses_and_same_verdict_and_dof(self):
        src = PRELUDE + """
            point: A, B, C
            line: .points(B, C) -> a
            line: c
            point: .perp(a, c) -> D
            point: .midpoint(A, D) -> M
        """
        on = validate(self.write(src), attempts=16, summaries=True)
        off = validate(self.write(src, "off.gmt"), attempts=16, summaries=False)
        self.assertTrue(on.valid and off.valid)
        ron, roff = on.branches[0][1], off.branches[0][1]
        self.assertGreater(ron.eliminated, 0)
        self.assertEqual(ron.status, "ok")
        self.assertEqual((ron.dof, ron.dof_total), (roff.dof, roff.dof_total))
        self.assertEqual(ron.lifted, len(ron.samples))

    def test_degenerate_figure_keeps_its_verdict(self):
        src = PRELUDE + """
            point: A, B
            point: .midpoint(A, B) -> M
            dist(A, M) = 2 * dist(M, B)
        """
        for flag in (True, False):
            v = validate(self.write(src, f"m{flag}.gmt"), attempts=12, summaries=flag)
            self.assertEqual(self.codes(v.diags), {"E302"}, flag)

    def test_primitives_jacobians(self):
        rng = np.random.default_rng(3)
        x = rng.normal(size=12)
        for it in ((6, (0, 2, 4), 0), (7, 6, 8)):
            rows = R._rows(it, x)
            for res, grad in rows:
                for i in range(len(x)):
                    h = np.zeros(len(x))
                    h[i] = 1e-6
                    num = (R._rows(it, x + h)[0][0] - R._rows(it, x - h)[0][0]) / 2e-6
                    self.assertAlmostEqual(num, grad.get(i, 0.0), places=6)

    def test_no_summaries_matches_v014_behaviour(self):
        v = validate(self.write(PRELUDE + "point: A, B\npoint: .midpoint(A, B) -> M\n"), attempts=12, summaries=False)
        self.assertTrue(v.valid)
        self.assertEqual(v.branches[0][1].shadows, 0)
        self.assertEqual(sum(1 for o in v.program.objects if o.hidden), 1)


class TestAssertionSyntax(Base):
    def test_local_and_global_forms_parse(self):
        prog, d = self.static("""
            point: A, B
            assert L:
              {
                dist(A, B) = dist(B, A)
              }
            assert G: (point._a, line._l)
              {
                _l.points(_a)
              }
            assert H: (point._a)
              { dist(_a, _a) = 0 } =>
              { dist(_a, _a) = 0 }
        """)
        self.assertEqual(len(d.errors), 0, [x.message for x in d.items])
        a = {x.name: x for x in prog.assertions}
        self.assertFalse(a["L"].is_global)
        self.assertTrue(a["G"].is_global and len(a["G"].params) == 2)
        self.assertEqual(len(a["H"].hyp.clauses), 1)

    def test_assertions_add_nothing_to_the_figure(self):
        base = "point: A, B\nline: .points(A, B) -> l\n"
        p0, _ = self.static(base)
        p1, _ = self.static(base + "assert X:\n  {\n    l.points(A)\n    point: _p\n  }\n")
        self.assertEqual((len(p0.objects), len(p0.clauses)), (len(p1.objects), len(p1.clauses)))

    def test_errors(self):
        cases = {
            "E130": "point: A\nassert S:\n  {\n  }\nassert S:\n  {\n  }\n",
            "E131": "assert S: (point.a)\n  {\n  }\n",
            "E003": "point: A\nassert O:\n  {\n    assert I:\n      {\n      }\n  }\n",
            "E101": "point: A\nassert G: (point._a)\n  {\n    dist(_a, A) = 1\n  }\n",
        }
        for code, src in cases.items():
            self.assertIn(code, self.codes(self.static(src)[1]), code)

    def test_assert_is_a_reserved_word(self):
        self.assertIn("E104", self.codes(self.static("point: assert\n")[1]))


class TestAssertionResolution(Base):
    def test_truth_values_are_plain_bools(self):
        from geomt import assertions as AS
        v = self.full("point: A, B, C\nline: .points(A, B) -> l\nassert S:\n  { l.points(C) }\n")
        res = v.branches[0][1]
        ctx = res.analysis[0]
        lit = v.program.assertions[0].test.clauses[0].alts[0][0]
        got = AS.lit_truth(lit, res.offsets, res.samples[0], 1.0, 1.0)
        self.assertIs(got, False)
        self.assertEqual(v.assertions[0].status, "false")

    def status(self, src, name=None):
        v = self.full(src)
        self.assertEqual(self.codes(v.diags) - {"E401"}, set(), [x.message for x in v.diags.items])
        r = {a.name: a for a in v.assertions}
        return r if name is None else r[name]

    def test_four_statuses(self):
        r = self.status(PRELUDE + """
            point: A, B, C
            point: .midpoint(A, B) -> M
            assert Forced:  { dist(A, M) = dist(M, B) }
            assert False_:  { dist(A, M) = dist(A, B) }
            assert Partial: { dist(A, C) < dist(B, C) }
            assert Undet:   { dist(A, B) = 1 } => { dist(A, B) > 0 } 
        """)
        self.assertEqual(r["Forced"].status, "forced")
        self.assertEqual(r["False_"].status, "false")
        self.assertEqual(r["Partial"].status, "partial")
        self.assertEqual((r["Partial"].n_true > 0, r["Partial"].n_false > 0), (True, True))
        self.assertIn(r["Undet"].status, ("forced", "undetermined"))

    def test_false_assertion_is_an_error_partial_a_warning(self):
        v = self.full("point: A, B, C\nassert F:\n  { dist(A, B) = dist(A, C) }\nassert P:\n  { dist(A, B) < dist(A, C) }\n")
        self.assertEqual(self.codes(v.diags), {"E401"})
        self.assertTrue(any(d.code == "W401" for d in v.diags.items))
        self.assertEqual(v.verdict, "INVALID")

    def test_forced_is_info_only(self):
        v = self.full("point: A, B\nassert S:\n  { dist(A, B) = dist(B, A) }\n")
        self.assertEqual(v.verdict, "VALID")
        self.assertTrue(any(d.code == "I401" for d in v.diags.items))

    def test_witnesses_are_existential(self):
        r = self.status(PRELUDE + """
            point: A, B
            point: .midpoint(A, B) -> M
            assert Yes:
              {
                line: _m
                _m.points(M)
                point: {_m} -> _P
                dist(_P, A) = dist(_P, B)
              }
            assert No:
              {
                point: _P
                dist(_P, A) < dist(_P, B)
                dist(_P, B) < dist(_P, A)
              }
        """)
        self.assertEqual(r["Yes"].status, "forced")
        self.assertEqual(r["No"].status, "false")

    def test_negation_and_disjunction(self):
        r = self.status("""
            point: A, B, C
            line: .points(A, B) -> l
            assert N: { !l.points(C) }
            assert O: { l.points(C) || dist(A, B) > 0 }
            assert Both: { l.points(C) || dist(A, C) = dist(B, C) }
        """)
        self.assertEqual(r["N"].status, "forced")
        self.assertEqual(r["O"].status, "forced")
        self.assertEqual(r["Both"].status, "false")

    def test_global_theorem_with_hypotheses(self):
        r = self.status(PRELUDE + """
            assert Foot: (line._l, line._m)
              { point: .perp(_l, _m) -> _p } =>
              { _l.points(_p)
                _m.points(_p) }
            assert Mid: (point._a, point._b, point._m, line._l)
              { _l.points(_a, _b, _m)
                dist(_a, _m) = dist(_m, _b) } =>
              { dist(_a, _b) = 2 * dist(_a, _m) }
            assert NotAlways: (point._a, point._b, point._m, line._l)
              { _l.points(_a, _b) } =>
              { dist(_a, _m) = dist(_m, _b) }
        """)
        self.assertEqual(r["Foot"].status, "forced")
        self.assertEqual(r["Mid"].status, "forced")
        self.assertEqual(r["NotAlways"].status, "false")

    def test_local_hypotheses_are_imposed_on_the_figure(self):
        r = self.status(PRELUDE + """
            point: A, B, C
            point: .midpoint(A, B) -> M
            assert Iso:
              { dist(C, A) = dist(C, B) } =>
              { angle(C, M, A) = 90 }
        """)
        self.assertEqual(r["Iso"].status, "forced")

    def test_vacuous_hypotheses_are_undetermined(self):
        r = self.status("point: A, B\ndist(A, B) = 3\nassert V:\n  { dist(A, B) = 5 } =>\n  { dist(A, B) > 0 }\n")
        self.assertEqual(r["V"].status, "undetermined")
        self.assertIn("vacuous", r["V"].reason)

    def test_absolute_lengths_in_assertions(self):
        r = self.status("""
            point: A, B, C
            dist(A, B) = 3
            dist(B, C) = 4
            angle(A, B, C) = 90
            assert Hyp: { dist(A, C) = 5 }
            assert Bad: { dist(A, C) = 6 }
        """)
        self.assertEqual(r["Hyp"].status, "forced")
        self.assertEqual(r["Bad"].status, "false")

    def test_case_table_for_partial_assertions(self):
        r = self.status("""
            point: A, B, C
            line: .points(A, B) -> l
            circle: .rad(A, C) -> g
            point: {l, g} -> X
            assert SameSide: { dist(X, B) < dist(X, A) + dist(A, B) }
        """, "SameSide")
        self.assertEqual(r.status, "partial")
        self.assertTrue(r.cases)
        self.assertEqual(r.fails_when, ["A lies between B and X"])

    def test_report_has_assertion_section(self):
        from geomt.report import build_report
        v = self.full("point: A, B\nassert S:\n  { dist(A, B) = dist(B, A) }\n")
        text = build_report(v)
        self.assertIn("8. Assertions", text)
        self.assertIn("FORCED", text)

    def test_assertions_do_not_change_the_figure(self):
        base = "point: A, B, C\nline: .points(A, B) -> l\n"
        a = self.full(base)
        b = self.full(base + "assert S:\n  { l.points(A) }\n")
        ra, rb = a.branches[0][1], b.branches[0][1]
        self.assertEqual((ra.dof, ra.nsol), (rb.dof, rb.nsol))


class TestMultipleRoots(Base):
    def test_probe_reaches_the_degenerate_double_root(self):
        v = self.full("""
            point: O, P, X
            circle: .rad(O, P) -> g
            angle(O, P, X) = 90
            line: .points(P, X) -> l
            point: {l, g} -> Y
        """)
        self.assertEqual(self.codes(v.diags), {"E302"})
        ctx_res = v.branches[0][1]
        self.assertEqual(ctx_res.status, "degenerate")

    def test_inconsistent_stays_inconsistent(self):
        v = self.full("point: A, B, M\ndist(A, M) = 5\ndist(B, M) = 7\ndist(A, M) = dist(B, M)\n")
        self.assertEqual(self.codes(v.diags), {"E301"})

    def test_stable_across_seeds(self):
        p = self.write("""
            point: O, P, X
            circle: .rad(O, P) -> g
            angle(O, P, X) = 90
            line: .points(P, X) -> l
            point: {l, g} -> Y
        """)
        for s in range(4):
            v = validate(p, seed=s, attempts=8)
            self.assertEqual(self.codes(v.diags), {"E302"}, s)


class TestCorpusTiers(unittest.TestCase):
    def _run(self, tier, slow_ok):
        d = os.path.join(CORPUS, tier)
        self.assertTrue(os.path.isdir(d))
        bad = []
        for f in sorted(os.listdir(d)):
            if not f[:1].isdigit() or not f.endswith(".gmt"):
                continue
            path = os.path.join(d, f)
            if f[:3] in SLOW and not slow_ok:
                continue
            exp, expa = run_corpus.expected(path), run_corpus.expected_assertions(path)
            got, amap = run_corpus.check(path, d, 0, 24)
            if exp is None or not run_corpus.matches(exp, got) or any(amap.get(k) != v for k, v in expa.items()):
                bad.append((f, exp, got, amap))
        self.assertEqual(bad, [])

    def test_regression_corpus(self):
        self._run("regression", bool(os.environ.get("GEOMT_FULL_CORPUS")))

    def test_stress_corpus(self):
        if not os.environ.get("GEOMT_FULL_CORPUS"):
            self.skipTest("stress tier: set GEOMT_FULL_CORPUS=1 (it only makes sense once the regression tier passes)")
        self._run("stress", True)

    def test_every_program_declares_its_expectation(self):
        for tier in ("regression", "stress"):
            d = os.path.join(CORPUS, tier)
            for f in os.listdir(d):
                if f[:1].isdigit() and f.endswith(".gmt"):
                    self.assertIsNotNone(run_corpus.expected(os.path.join(d, f)), f)


SLOW = {"054"}


if __name__ == "__main__":
    unittest.main()

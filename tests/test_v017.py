import math, os, sys, unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_geomt import Base
from geomt import realize as R
from geomt import discover as D
from geomt.validate import validate

HERE = os.path.dirname(os.path.abspath(__file__))
STRESS = os.path.join(HERE, "corpus", "stress")
FULL = bool(os.environ.get("GEOMT_FULL_CORPUS"))


def _num_jac(f, x, h=1e-6):
    r0 = f(x)
    J = np.zeros((len(r0), len(x)))
    for i in range(len(x)):
        xp, xm = x.copy(), x.copy()
        xp[i] += h
        xm[i] -= h
        J[:, i] = (f(xp) - f(xm)) / (2 * h)
    return J


ROWS = [
    (("a", 0, 2, 4), ("a", 4, 6, 8), False),
    (("a", 0, 2, 4), ("a", 4, 6, 8), True),
    (("*", ("d", 0, 2), ("d", 4, 6)), ("*", ("d", 2, 4), ("d", 6, 8)), False),
    (("/", ("d", 0, 2), ("d", 4, 6)), ("c", 0.75, 0), False),
    (("+", ("a", 0, 2, 4), ("neg", ("a", 2, 4, 6))), ("c", 1.0, 0), False),
    (("r", 10), ("*", ("d", 0, 2), ("c", 0.5, 1)), False),
    (("a", 0, 2, 4), ("c", 1.2, 0), True),
]


class TestProg(unittest.TestCase):
    def setUp(self):
        self.x = np.random.default_rng(5).normal(size=13) * 1.5
        self.prog = R._Prog(ROWS, 13)

    def test_rows_equal_the_scalar_reference(self):
        x = self.x
        r, J = self.prog.eq(x, True)
        for i, (ea, eb, cos) in enumerate(ROWS):
            (v, g), = R._rows((3 if cos else 4, ea, eb), x)
            self.assertAlmostEqual(r[i], v, places=12)
            gv = np.zeros(13)
            for k, w in g.items():
                gv[k] = w
            np.testing.assert_allclose(J[i], gv, atol=1e-12)

    def test_shared_subexpressions_are_merged(self):
        occurrences = sum(self._size(e) for ea, eb, _ in ROWS for e in (ea, eb))
        self.assertLess(self.prog.N, occurrences)

    @staticmethod
    def _size(e):
        return 1 if e[0] in ("c", "d", "a", "r") else 1 + sum(TestProg._size(c) for c in e[1:] if isinstance(c, tuple))

    def test_jacobian_against_finite_differences(self):
        J = self.prog.eq(self.x, True)[1]
        Jn = _num_jac(lambda z: self.prog.eq(z, False)[0], self.x)
        np.testing.assert_allclose(J, Jn, atol=1e-5)

    def test_hinge_rows(self):
        x, mu = self.x, 0.05
        r, J = self.prog.hinge(x, mu, True)
        v = [self.prog.eq(x, False)[0][i] + mu * 1.0 for i in range(len(ROWS))]
        self.assertEqual(len(r), len(ROWS))
        self.assertTrue(((r > 0) == (J != 0).any(axis=1)).all())
        self.assertTrue((r >= 0).all())

    def test_degenerate_angle_is_finite(self):
        x = self.x.copy()
        x[4:6] = x[2:4]
        r, J = self.prog.eq(x, True)
        self.assertTrue(np.isfinite(r).all() and np.isfinite(J).all())


class TestProgInSystem(Base):
    def test_large_systems_use_the_batched_rows_and_agree(self):
        n = R.PROG_MIN + 3
        src = "point: " + ", ".join(f"P{i}" for i in range(n)) + "\n" + "\n".join(
            f"angle(P{i},P{i+1},P{i+2}) = angle(P{i+1},P{i+2},P{i+3})" for i in range(n - 3))
        systems = []
        orig = R.System.__init__

        def init(self_, ctx, k):
            orig(self_, ctx, k)
            systems.append(self_)
        R.System.__init__ = init
        try:
            v = self.full(src, samples=3)
        finally:
            R.System.__init__ = orig
        big = [s_ for s_ in systems if s_.prog_eq is not None]
        small = [s_ for s_ in systems if s_.sc and s_.prog_eq is None]
        self.assertTrue(big and small, "both paths must occur: rows below PROG_MIN keep the scalar loop")
        s_ = big[-1]
        x = np.random.default_rng(1).normal(size=s_.n)
        r, J = s_.prog_eq.eq(x, True)
        for i, it in enumerate(s_.sc):
            (v0, g0), = R._rows(it, x)
            self.assertAlmostEqual(r[i], v0, places=10)
            gv = np.zeros(s_.n)
            for k, w in g0.items():
                gv[k] = w
            np.testing.assert_allclose(J[i], gv, atol=1e-9)


class TestHinges(Base):
    def test_hinge_jacobian_matches_finite_differences(self):
        prog = None
        systems = []
        orig = R.System.__init__

        def init(self_, ctx, k):
            orig(self_, ctx, k)
            systems.append(self_)
        R.System.__init__ = init
        try:
            self.full("""
            point: A, B, C, D
            line: .points(A,B) -> g
            circle: .rad(C, D) -> w
            point: {g, w} -> P
            """)
        finally:
            R.System.__init__ = orig
        s = max(systems, key=lambda s_: s_.n)
        x = np.random.default_rng(3).normal(size=s.n)
        for hidden_only in (False, True):
            r, J = s._hinges(x, 4.0, True, hidden_only)
            self.assertEqual(J.shape, (len(r), s.n))
            f = lambda z: s._hinges(z, 4.0, False, hidden_only)[0]
            if len(r):
                np.testing.assert_allclose(J, _num_jac(f, x), atol=1e-4)


class TestLmGuard(unittest.TestCase):
    @staticmethod
    def _ev(x, jac):
        r = np.array([1.0 / (1.0 + x[0] ** 2), x[1]])
        J = np.array([[-2 * x[0] / (1.0 + x[0] ** 2) ** 2, 0.0], [0.0, 1.0]]) if jac else None
        return r, J

    def test_flight_to_infinity_is_cut(self):
        x, c = R.lm(self._ev, np.array([1.0, 0.5]), np.arange(2), 400, blow=30.0)
        self.assertGreater(c, 1e-24)
        x2, _ = R.lm(self._ev, np.array([1.0, 0.5]), np.arange(2), 400)
        self.assertLessEqual(abs(x[0]), abs(x2[0]))
        self.assertLess(abs(x[0]), 1e4)

    def test_no_guard_by_default(self):
        self.assertIsNone(R.lm.__defaults__[-1])


class TestDiscovery(Base):
    QUAD = """
    point: A, B, C, D
    assert Convex:
      { angle(A,B,C) + angle(B,C,D) + angle(C,D,A) + angle(D,A,B) = 360 }
    """

    def test_signature_is_reflection_invariant(self):
        v = self.full(self.QUAD)
        res = v.branches[0][1]
        ctx, s, x = res.analysis
        sg = D.signature(ctx, x)
        self.assertEqual(D._canon(sg), D._canon(D.signature(ctx, R._mirror(ctx.objs, ctx.off, x))))

    def test_reflect(self):
        q = D._reflect(np.array([1.0, 2.0]), np.array([0.0, 0.0]), np.array([1.0, 0.0]))
        np.testing.assert_allclose(q, [1.0, -2.0])
        self.assertIsNone(D._reflect(np.array([1.0, 2.0]), np.array([1.0, 1.0]), np.array([1.0, 1.0])))

    def test_discovered_realizations_are_genuine(self):
        v = self.full(self.QUAD)
        res = v.branches[0][1]
        self.assertEqual(res.status, "ok")
        ctx, s, x0 = res.analysis
        for x in res.samples:
            self.assertEqual(len(x), len(x0))

    def test_cli_flag(self):
        from geomt.cli import main
        p = self.write(self.QUAD)
        self.assertIn(main([p, "--no-discovery", "--no-report", "-q"]), (0, 1))

    def test_discovery_is_off_for_internal_solves(self):
        import inspect
        self.assertFalse(inspect.signature(R.solve_branch).parameters["discover"].default)


class TestSides(Base):
    QUAD = TestDiscovery.QUAD

    def test_partial_assertion_names_a_side_condition(self):
        v = self.full(self.QUAD, samples=12)
        r = v.assertions[0]
        self.assertEqual(r.status, "partial")
        self.assertTrue(r.sides, "a side-of-line condition should single out the convex samples")
        self.assertTrue(all("side" in s for s in r.sides))
        warn = [d for d in v.diags.items if d.code == "W401"][0]
        self.assertTrue(any("exactly when" in n and "side" in n for n in warn.notes))


class TestReportDetail(Base):
    SRC = """
    point: A, B, C, D
    line: .points(A,B) -> a, .points(C,D) -> c
    point: {a,c} -> E
    """

    def _facts(self, **kw):
        from geomt.report import build_report
        text = build_report(self.full(self.SRC), **kw)
        return text, sum(1 for ln in text.splitlines() if ln.startswith("      - "))

    def test_levels(self):
        _, brief = self._facts(detail="brief")
        _, normal = self._facts(detail="normal")
        t, full = self._facts(detail="full")
        self.assertLessEqual(brief, 15)
        self.assertLessEqual(brief, normal)
        self.assertLessEqual(normal, full)
        self.assertNotIn("more (", t)

    def test_limit_and_hint(self):
        t, n = self._facts(limit=2)
        self.assertEqual(n, 2)
        self.assertIn("more (--report-detail full prints them all)", t)

    def test_cli_options(self):
        import tempfile
        from geomt.cli import main
        p = self.write(self.SRC)
        out = os.path.join(tempfile.mkdtemp(), "r.txt")
        self.assertEqual(main([p, "-q", "--report-limit", "3", "-o", out]), 0)
        self.assertIn("more (", open(out).read())


class TestScratchCoincidence(Base):
    """W403: a hidden point of a method body that coincides with a declared point (IMO 2024 G5, `bisector`)."""
    BODY = """
    import: (perp, between, beyond) -> basic
    method bisector: (point._b,point._a,point._c) -> line._j
      {
        point: .between(_a,_b) -> _k
        circle: .rad(_a,_k) -> _h
        line: .points(_a,_b) -> _l, .points(_a,_c) -> _m
        point: {_h,_l} -> _x, {_h,_m} -> _y
        circle: .rad([_x,_y],_a) -> _f; _g
        point: %s -> _d
        _j.points(_a,_d)
      }
    point: A, B, C
    line: .bisector(B,A,C) -> l
    """

    def test_under_specified_body_is_flagged(self):
        v = self.full(self.BODY % "{_f,_g}", samples=12)
        w = [d for d in v.diags.warnings if d.code == "W403"]
        self.assertTrue(w, "the trivial intersection `_d = _a` should be reported")
        self.assertIn("coincides with `A`", w[0].message)
        self.assertTrue(any("dist(_,_a) > 0" in n for n in w[0].notes))

    def test_unambiguous_body_is_quiet(self):
        v = self.full("""
        import: (perp, between, beyond) -> basic
        method bisector: (point._b,point._a,point._c) -> line._j
          {
            point: .between(_b,_c) && (angle(_b,_a,_) = angle(_,_a,_c)) -> _d
            _j.points(_a,_d)
          }
        point: A, B, C
        line: .bisector(B,A,C) -> l
        """, samples=8)
        self.assertEqual([d for d in v.diags.warnings if d.code == "W403"], [])

    def test_seed_prefers_the_other_intersection(self):
        class Fake:
            pass
        ctx = R.Ctx.__new__(R.Ctx)
        ctx.rng = np.random.default_rng(0)
        from geomt.ir import Obj
        P, Q = Obj(1, "point", "P", None), Obj(2, "point", "Q", None)
        ctx.objs, ctx.off = [P, Q], {1: 0, 2: 2}
        x = np.array([0.0, 0.0, 0.0, 0.0])
        placed = np.array([True, True, False, False])
        picks = [ctx._pick([(0.0, 0.0), (1.0, 1.0)], x, placed, Q) for _ in range(200)]
        far = sum(1 for p in picks if p[0] == 1.0)
        self.assertGreater(far, 150)
        self.assertLess(far, 200)


@unittest.skipUnless(FULL, "slow: set GEOMT_FULL_CORPUS=1")
class TestImoG5(unittest.TestCase):
    def _status(self, name, seed):
        v = validate(os.path.join(STRESS, name), search_paths=[STRESS], seed=seed, attempts=48)
        self.assertEqual({d.code for d in v.diags.errors}, set(), name)
        return v.assertions[0].status

    def test_partial_on_every_seed(self):
        for seed in (0, 1, 3):
            self.assertEqual(self._status("161_imo2025_sl_g5_partial.gmt", seed), "partial", seed)

    def test_imo2024_g5(self):
        self.assertEqual(self._status("164_imo2024_sl_g5.gmt", 0), "forced")
        v = validate(os.path.join(STRESS, "163_imo2024_sl_g5_trivial_root.gmt"), search_paths=[STRESS], seed=0)
        self.assertIn("E401", {d.code for d in v.diags.errors})
        self.assertIn("W403", {d.code for d in v.diags.warnings})

    def test_forced_with_crossing_diagonals(self):
        for seed in (0, 1):
            self.assertEqual(self._status("162_imo2025_sl_g5_convex.gmt", seed), "forced", seed)


if __name__ == "__main__":
    unittest.main()

import math, os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from test_geomt import Base
from geomt import realize as R
from geomt.ir import LEq, LLt, LInc

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, "corpus", "stress")


def dist(res, x, a, b):
    off = res.offsets
    ia, ib = off[a.id], off[b.id]
    return math.hypot(x[ia] - x[ib], x[ia + 1] - x[ib + 1])


class TestScaleFree(Base):
    def test_rewrite_first_length_fixes_the_unit(self):
        v = self.full("""
            point: A, B, C
            dist(A, B) = 6
            dist(B, C) = 9
            dist(A, C) = 12
        """)
        self.assertTrue(v.valid, [x.message for x in v.diags.items])
        res = v.branches[0][1]
        A, B, C = [o for o in v.program.objects if not o.hidden][:3]
        for x in res.samples:
            self.assertAlmostEqual(dist(res, x, A, B), 6, places=9)
            self.assertAlmostEqual(dist(res, x, B, C), 9, places=9)
            self.assertAlmostEqual(dist(res, x, A, C), 12, places=9)

    def test_degree_and_constant_helpers(self):
        d = ("d", "A", "B")
        self.assertEqual(R._deg(d), 1)
        self.assertEqual(R._deg(("+", d, ("c", 3.0, 1))), 1)
        self.assertIsNone(R._deg(("+", d, ("c", 3.0, 0))))
        self.assertEqual(R._deg(("*", d, d)), 2)
        self.assertEqual(R._deg(("/", d, d)), 0)
        self.assertEqual(R._deg(("a", "A", "B", "C")), 0)
        self.assertEqual(R._cval(("*", ("c", 3.0, 0), ("c", 4.0, 1))), (12.0, 1))
        self.assertIsNone(R._cval(("+", d, ("c", 1.0, 1))))

    def test_inconsistent_stays_inconsistent_not_degenerate(self):
        v = self.full("point: A, B\ndist(A, B) = 3\ndist(A, B) = 4\n")
        self.assertEqual(self.codes(v.diags), {"E301"})

    def test_forced_equality_against_conflicting_lengths_is_E301(self):
        from geomt.validate import validate
        p = self.write("""
            point: A, B, C, D
            line: l
            l.points(A, B)
            point: {l} && (dist(A, _) = dist(B, _)) -> M
            dist(A, M) = 5
            dist(B, M) = 7
        """)
        for seed in (0, 1):
            v = validate(p, attempts=24, seed=seed)
            self.assertEqual(self.codes(v.diags), {"E301"}, seed)

    def test_absolute_inequality_keeps_the_unit(self):
        v = self.full("""
            point: A, B, C
            dist(A, B) = 5
            dist(B, C) = 3
            dist(A, C) < 7
        """)
        self.assertTrue(v.valid, [x.message for x in v.diags.items])
        res = v.branches[0][1]
        A, B, C = [o for o in v.program.objects if not o.hidden][:3]
        for x in res.samples:
            self.assertAlmostEqual(dist(res, x, A, B), 5, places=7)
            self.assertLess(dist(res, x, A, C), 7)

    def test_triangle_inequality_with_lengths(self):
        v = self.full("point: A, B, C\ndist(A, B) = 5\ndist(B, C) = 1\ndist(A, C) = 10\n")
        self.assertEqual(self.codes(v.diags), {"E301"})


class TestScaleFreeRewrite(unittest.TestCase):
    A, B, C = "A", "B", "C"

    def test_rewrite(self):
        ab, bc = ("d", self.A, self.B), ("d", self.B, self.C)
        l1 = LEq(ab, ("c", 6.0, 1), True, False, True)
        l2 = LEq(("c", 9.0, 1), bc, True, False, True)
        new, info = R.scale_free([(l1, 1), (l2, 2)])
        self.assertEqual(len(new), 1)
        nl, st = new[0]
        self.assertEqual(st, 2)
        self.assertEqual(nl.a, bc)
        self.assertEqual(nl.b, ("*", ("c", 1.5, 0), ab))
        self.assertFalse(nl.absolute)
        var1, c1, back = info
        self.assertEqual((var1, c1), (ab, 6.0))
        self.assertIs(back[id(nl)], l2)

    def test_no_rewrite_for_absolute_inequalities_or_mixed_degrees(self):
        ab, bc = ("d", self.A, self.B), ("d", self.B, self.C)
        eq = LEq(ab, ("c", 6.0, 1), True, False, True)
        lt = LLt(bc, ("c", 3.0, 1), True, True)
        lits = [(eq, 1), (lt, 2)]
        self.assertEqual(R.scale_free(lits), (lits, None))
        mixed = [(LEq(("+", ab, ("c", 1.0, 0)), ("c", 7.0, 1), True, False, True), 1)]
        self.assertEqual(R.scale_free(mixed), (mixed, None))
        rel = [(LEq(ab, ("*", ("c", 2.0, 0), bc)), 1)]
        self.assertEqual(R.scale_free(rel), (rel, None))

    def test_first_plain_length_is_the_base(self):
        ab, bc = ("d", self.A, self.B), ("d", self.B, self.C)
        s1 = LEq(("+", ab, bc), ("c", 9.0, 1), True, False, True)
        s2 = LEq(bc, ("c", 3.0, 1), True, False, True)
        new, info = R.scale_free([(s1, 1), (s2, 2)])
        self.assertEqual(info[0], bc)
        self.assertEqual(new[0][0].b, ("*", ("c", 3.0, 0), bc))


class TestEngineHelpers(unittest.TestCase):
    def test_curve_intersections(self):
        L1 = ("line", (0.0, 1.0, 0.0))
        L2 = ("line", (1.0, 0.0, 2.0))
        self.assertEqual([tuple(round(t, 9) for t in p) for p in R._curve_inter(L1, L2)], [(2.0, 0.0)])
        self.assertEqual(R._curve_inter(L1, ("line", (0.0, 1.0, 1.0))), [])
        C = ("circle", (0.0, 0.0, 1.0))
        pts = R._curve_inter(L1, C)
        self.assertEqual(sorted(round(p[0], 9) for p in pts), [-1.0, 1.0])
        pts = R._curve_inter(C, ("circle", (1.0, 0.0, 1.0)))
        self.assertEqual(len(pts), 2)
        for x, y in pts:
            self.assertAlmostEqual(math.hypot(x, y), 1.0)
            self.assertAlmostEqual(math.hypot(x - 1, y), 1.0)
        self.assertEqual(R._curve_inter(C, ("circle", (5.0, 0.0, 1.0))), [])

    def test_offs_collects_every_referenced_object(self):
        e = ("+", ("d", 0, 2), ("*", ("c", 2.0, 0), ("r", 6)))
        self.assertEqual(sorted(R._offs(e, [])), [0, 2, 6])


class TestSeeding(Base):
    def test_intersection_construction_is_found_without_restarts(self):
        v = self.full("""
            point: A, B, C, D
            line: l, m
            l.points(A, B)
            m.points(C, D)
            point: {l, m} -> X
        """)
        self.assertTrue(v.valid)
        res = v.branches[0][1]
        self.assertGreaterEqual(res.nsol, 4)


class TestCaseStudyPMO27(Base):
    def test_pmo27_is_valid(self):
        from geomt.validate import validate
        path = os.path.join(CORPUS, "105_pmo27-1.gmt")
        v = validate(path, search_paths=[CORPUS], seed=0, attempts=24)
        self.assertEqual(self.codes(v.diags), set(), [x.message for x in v.diags.items])

    def test_pmo27_variants_with_each_length_alone(self):
        from geomt.validate import validate
        src = open(os.path.join(CORPUS, "105_pmo27-1.gmt"), encoding="utf-8").read()
        head = src[:src.index("dist(A,X) = 14")]
        for tail in ("dist(A,X) = 14\n", "dist(X,Q) = 6\n", "dist(A,X) = 14\ndist(X,Q) = 6\n"):
            p = self.write(head + tail)
            v = validate(p, search_paths=[CORPUS], seed=1, attempts=24)
            self.assertEqual(self.codes(v.diags), set(), (tail, [x.message for x in v.diags.items]))


if __name__ == "__main__":
    unittest.main()

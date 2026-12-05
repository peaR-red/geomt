import os, sys, unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_geomt import Base
from geomt import discover as D
from geomt import facts as F
from geomt.validate import validate

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, "corpus", "regression")

FOUR_ON_A_CIRCLE = """
point: O, A, B, C, D
circle: .rad(O, A) -> c
c.points(B, C, D)
"""


def _branch(path, **kw):
    v = validate(path, search_paths=[CORPUS], attempts=48, **kw)
    return v, v.branches[0][1]


class TestVectorizedAgainstReference(Base):
    def setUp(self):
        super().setUp()
        self.v, self.b = _branch(os.path.join(CORPUS, "004_orthocenter_concurrent.gmt"))
        self.ctx, self.s, _ = self.b.analysis

    def test_signature_equals_the_loop_version(self):
        self.assertGreaterEqual(len(self.b.pool), 4)
        for x in self.b.pool:
            self.assertEqual(D.signature(self.ctx, x), D.signature_py(self.ctx, x))

    def test_signature_of_a_small_figure(self):
        self.assertEqual(D.signature(self.ctx, self.b.pool[0], []), b"")

    def test_sample_facts_equal_the_loop_version(self):
        ctx = self.ctx
        for x in self.b.pool:
            args = ([], set(), set(), [])
            self.assertEqual(F._sample_facts(ctx.objs, ctx.off, x, *args),
                             F._sample_facts_py(ctx.objs, ctx.off, x, *args))

    def test_sample_key_sets_have_one_entry_per_realization(self):
        ctx = self.ctx
        sets = [F._sample_keys(ctx.objs, ctx.off, x, set(), set(), set(), []) for x in self.b.pool]
        self.assertEqual(len(sets), len(self.b.pool))
        self.assertTrue(all(isinstance(s, (set, frozenset)) for s in sets))


class TestCyclicOrder(Base):
    def test_four_points_on_a_circle_have_three_types(self):
        v = self.full(FOUR_ON_A_CIRCLE)
        ch = v.branches[0][1].choices
        self.assertEqual(ch.n_types, 3)
        circ = [l for l in ch.lines if l.kind == "circle"]
        self.assertEqual(len(circ), 1)
        self.assertEqual(sorted(circ[0].names), ["A", "B", "C", "D"])
        self.assertFalse(circ[0].forced)

    def test_inscribed_angle_facts_are_type_determined(self):
        v = self.full(FOUR_ON_A_CIRCLE)
        ch = v.branches[0][1].choices
        for t in ch.types:
            self.assertEqual(sum(1 for h in t.mholds if h == "yes"), 4, t)

    def test_types_are_seed_independent(self):
        for seed in (0, 3, 7):
            v = self.full(FOUR_ON_A_CIRCLE, seed=seed)
            self.assertEqual(v.branches[0][1].choices.n_types, 3, seed)

    def test_the_report_names_the_cyclic_order(self):
        from geomt.report import build_report
        rep = build_report(self.full(FOUR_ON_A_CIRCLE))
        self.assertIn("cyclic order of points forced onto a common circle", rep)
        self.assertIn("cyclic order around {A, B, C, D}", rep)

    def test_three_points_on_a_circle_have_no_cyclic_invariant(self):
        v = self.full("""
            point: O, A, B, C
            circle: .rad(O, A) -> c
            c.points(B, C)
            """)
        ch = v.branches[0][1].choices
        self.assertEqual([l for l in (ch.lines if ch else []) if l.kind == "circle"], [])

    def test_isosceles_trapezoid_is_concyclic_in_two_orders(self):
        v, b = _branch(os.path.join(CORPUS, "019_isosceles_trapezoid.gmt"))
        self.assertEqual(b.choices.n_types, 2)


class TestPathTracking(Base):
    def paths(self, src, attempts=None):
        if attempts is None:
            v = self.full(src, paths=True)
        else:
            v = validate(self.write(src), attempts=attempts, paths=True)
        return v.branches[0][1]

    def test_the_tracker_never_connects_different_types(self):
        b = self.paths(FOUR_ON_A_CIRCLE)
        rep = b.paths
        self.assertIsNotNone(rep)
        self.assertEqual(rep.families, b.choices.n_types)
        self.assertTrue(all(r.status != "connected" for _, _, r in rep.between))

    def test_walls_are_named(self):
        b = self.paths(FOUR_ON_A_CIRCLE)
        names = {"A", "B", "C", "D", "O", "c"}
        blocked = [r for _, _, r in b.paths.between if r.status == "blocked"]
        self.assertTrue(blocked)
        for r in blocked:
            self.assertTrue(set(r.wall) <= names, r.wall)

    def test_samples_of_one_type_are_joined(self):
        b = self.paths(FOUR_ON_A_CIRCLE, attempts=48)
        for t, n, joined, first in b.paths.within:
            self.assertEqual(joined, n, (t, n, joined, first))
            self.assertIsNone(first)

    def test_unjoined_samples_are_reported_not_hidden(self):
        b = self.paths(FOUR_ON_A_CIRCLE)
        rep = b.paths
        left = sum(n - joined for _, n, joined, _ in rep.within)
        self.assertEqual(left, len(rep.unjoined))
        self.assertTrue(all(r is None or r.status != "connected" for _, _, r in rep.unjoined))

    def test_a_single_type_figure_is_one_family(self):
        b = self.paths("""
            import: (midpoint) -> basic
            point: A, B
            point: .midpoint(A,B) -> M
            """)
        self.assertIsNone(b.paths)

    def test_the_report_has_a_path_section_only_on_request(self):
        from geomt.report import build_report
        self.assertNotIn("path tracking", build_report(self.full(FOUR_ON_A_CIRCLE)))
        self.assertIn("path tracking", build_report(self.full(FOUR_ON_A_CIRCLE, paths=True)))

    def test_euler_line_has_no_contradiction(self):
        _, b = _branch(os.path.join(CORPUS, "004_orthocenter_concurrent.gmt"), paths=True)
        if b.paths is not None:
            self.assertTrue(all(r.status != "connected" for _, _, r in b.paths.between))


if __name__ == "__main__":
    unittest.main()

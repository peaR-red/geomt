import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_geomt import Base
from geomt import facts as F
from geomt.ir import Obj
from geomt.report import build_report, render_diag

MIDSEGMENT = """
import: (midpoint) -> basic
point: A, B, C
point: .midpoint(A,B) -> M
point: .midpoint(A,C) -> N
point: .midpoint(B,C) -> L
dist(M,N) * 2 = dist(B,C)
dist(M,N) = dist(B,L)
angle(A,M,N) = angle(A,B,C)
dist(A,B) = 3
dist(A,C) = 4
dist(M,N) = 1.5
"""


class TestImplied(Base):
    def test_midsegment_theorem_is_implied_and_free_premises_are_not(self):
        v = self.full(MIDSEGMENT)
        self.assertEqual(self.codes(v.diags), set())
        lines = sorted(d.span.line for d in v.diags.items if d.code == "I340")
        self.assertEqual(lines, [7, 8, 9])
        d = next(d for d in v.diags.items if d.code == "I340" and d.span.line == 7)
        self.assertEqual((d.span.col, d.span.end), (1, 26))
        self.assertTrue(all(im.n >= 2 for im in v.implied))

    def test_restating_a_summarized_method_call_is_implied(self):
        v = self.full("""
            import: (midpoint) -> basic
            point: A, B
            point: .midpoint(A,B) -> M
            M.midpoint(A,B)
            """)
        self.assertEqual([d.span.line for d in v.diags.items if d.code == "I340"], [5])
        self.assertEqual(v.branches[0][1].shadows, 2)

    def test_the_report_marks_them(self):
        v = self.full(MIDSEGMENT)
        rep = build_report(v)
        self.assertEqual(rep.count("[implied by the statements above]"), 3)

    def test_nothing_is_implied_in_a_free_figure(self):
        v = self.full("""
            point: A, B, C
            dist(A,B) = dist(A,C)
            angle(A,B,C) < 80
            """)
        self.assertEqual([d for d in v.diags.items if d.code == "I340"], [])

    def test_constant_and_self_relations_are_not_reported(self):
        v = self.full("""
            point: A, B
            1 + 1 = 2
            dist(A, A) = 0
            dist(A, B) = 3
            dist(A, B) = 3
            """)
        self.assertEqual([d.span.line for d in v.diags.items if d.code == "I340"], [6])

    def test_a_literal_over_a_new_object_is_never_implied(self):
        v = self.full("""
            point: A, B
            line: .points(A,B) -> l
            point: {l} && dist(A,_) = dist(B,_) -> M
            """)
        self.assertEqual([d for d in v.diags.items if d.code == "I340"], [])

    def test_absolute_length_that_follows_from_the_others(self):
        v = self.full("""
            point: A, B, C
            angle(A,B,C) = 90
            dist(A,B) = 3
            dist(B,C) = 4
            dist(A,C) = 5
            """)
        self.assertEqual(self.codes(v.diags), set())
        got = [d for d in v.diags.items if d.code == "I340"]
        self.assertEqual([d.span.line for d in got], [6])
        self.assertTrue(any("not a free premise" in n for n in got[0].notes))

    def test_inconsistent_figure_has_no_implied_noise(self):
        v = self.full("""
            point: A, B, C
            angle(A,B,C) = 90
            dist(A,B) = 3
            dist(B,C) = 4
            dist(A,C) = 6
            """)
        self.assertIn("E301", self.codes(v.diags))


class TestSpansDoNotChangeSemantics(Base):
    def test_summaries_still_bind_to_the_stdlib_methods(self):
        from geomt import summaries as S
        from geomt.parser import Parser
        from geomt.lexer import tokenize
        from geomt.errors import Diagnostics
        here = os.path.dirname(os.path.abspath(__file__))
        src = open(os.path.join(here, "..", "geomt", "stdlib", "basic.gmt"), encoding="utf-8").read()
        defs = [m for m in Parser(tokenize(src, "basic"), Diagnostics()).program() if hasattr(m, "outs")]
        self.assertEqual({m.name for m in defs if S.lookup(m) is not None}, {"perp", "midpoint", "between", "beyond"})


class TestLiteralSpans(Base):
    SRC = """
    point: A, B, C
    dist(A,B) = 3
    dist(B,C) = 4
    dist(A,C) = 2 && angle(A,B,C) = 90
    """

    def test_every_lowered_literal_knows_its_source(self):
        prog, d = self.static(self.SRC)
        self.assertFalse(d.errors)
        lits = [l for c in prog.clauses for a in c.alts for l in a]
        self.assertTrue(lits and all(l.span is not None for l in lits))
        last = lits[-2:]
        self.assertEqual([(l.span.line, l.span.col, l.span.end) for l in last], [(5, 1, 14), (5, 18, 35)])

    def test_e301_points_at_the_violated_sub_expression(self):
        v = self.full(self.SRC)
        e = next(d for d in v.diags.errors if d.code == "E301")
        self.assertEqual(e.span.line, 5)
        self.assertIn(e.span.col, (1, 18))
        self.assertLess(e.span.end - e.span.col, 25)
        txt = "\n".join(e.notes)
        self.assertIn("<- main.gmt:5:", txt)
        self.assertIn("^", render_diag(e, v.sources))

    def test_method_call_literals_have_spans(self):
        v = self.full("""
            import: (midpoint) -> basic
            point: A, B
            point: .midpoint(A,B) -> M
            """)
        lits = [l for l, _ in v.branches[0][2]["lits"] if l.src is not None]
        self.assertTrue(lits)
        self.assertTrue(all(l.span.line == 4 and l.span.end > l.span.col for l in lits))
        body = [l for c in v.program.clauses for a in c.alts for l in a if l.src is None]
        self.assertTrue(all(l.span is not None for l in body))


class TestChainedFacts(Base):
    def test_equalities_chain(self):
        objs = [Obj(i, "point", n, None) for i, n in enumerate("ABCDEF")]
        byid = {o.id: o for o in objs}
        seg = lambda a, b: (a, b)
        facts = [F.Fact("eqdist", (seg(0, 1), seg(2, 3))), F.Fact("eqdist", (seg(0, 1), seg(4, 5))),
                 F.Fact("eqdist", (seg(2, 3), seg(4, 5)))]
        out = F.merge_facts([(f, "t") for f in facts], byid)
        self.assertEqual([t for t, _, _ in out], ["dist(A,B) = dist(C,D) = dist(E,F)"])
        self.assertEqual(len(out[0][1]), 3)

    def test_unrelated_classes_stay_apart_and_tokens_are_respected(self):
        objs = [Obj(i, "point", n, None) for i, n in enumerate("ABCDEF")]
        byid = {o.id: o for o in objs}
        f1 = F.Fact("eqdist", ((0, 1), (2, 3)))
        f2 = F.Fact("eqdist", ((2, 3), (4, 5)))
        self.assertEqual(len(F.merge_facts([(f1, "x"), (f2, "x")], byid)), 1)
        self.assertEqual(len(F.merge_facts([(f1, "x"), (f2, "y")], byid)), 2)
        f3 = F.Fact("eqdist", ((0, 2), (1, 3)))
        self.assertEqual(len(F.merge_facts([(f1, "x"), (f3, "x")], byid)), 2)

    def test_collinear_sets_and_incidences_merge(self):
        objs = [Obj(i, "point", n, None) for i, n in enumerate("ABCD")] + [Obj(4, "circle", "w", None)]
        byid = {o.id: o for o in objs}
        cols = [F.Fact("col", t) for t in ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))]
        self.assertEqual([t for t, _, _ in F.merge_facts([(f, 0) for f in cols], byid)], ["A, B, C, D are collinear"])
        inc = [F.Fact("inc", (0, 4)), F.Fact("inc", (1, 4)), F.Fact("inc", (2, 4))]
        self.assertEqual([t for t, _, _ in F.merge_facts([(f, 0) for f in inc], byid)], ["A, B, C lie on circle w"])
        two = [F.Fact("col", (0, 1, 2)), F.Fact("col", (0, 3, 2))]
        self.assertEqual(len(F.merge_facts([(f, 0) for f in two], byid)), 1)
        apart = [F.Fact("col", (0, 1, 2)), F.Fact("col", (0, 3, 3))]
        self.assertEqual(len(F.merge_facts([(f, 0) for f in [apart[0]]], byid)), 1)

    def test_report_chains_the_facts_of_a_real_figure(self):
        v = self.full("""
            import: (midpoint) -> basic
            point: A, B, C
            point: .midpoint(A,B) -> M
            point: .midpoint(A,C) -> N
            point: .midpoint(B,C) -> L
            """)
        r = v.branches[0][1]
        self.assertGreater(len(r.facts), len(r.fact_lines))
        self.assertTrue(any(l.count(" = ") >= 2 for l in r.fact_lines), r.fact_lines)
        chained = " ".join(r.fact_lines)
        for f in r.facts:
            if f.startswith("forced: dist("):
                for part in f[len("forced: "):].split(" = "):
                    self.assertIn(part, chained)

    def test_case_table_columns_are_merged(self):
        v = self.full("""
            point: A, B, C
            line: .points(A,B) -> l
            circle: .rad(A,B) -> g
            point: {l,g} -> X
            """)
        ch = v.branches[0][1].choices
        self.assertIsNotNone(ch)
        if ch.n_types > 1:
            self.assertLessEqual(len(ch.merged), len(ch.explained))
            self.assertTrue(all(len(t.mholds) == len(ch.merged) for t in ch.types))


HERE = os.path.dirname(os.path.abspath(__file__))


class TestOrderDiscovery(unittest.TestCase):
    CORPUS = os.path.join(HERE, "corpus", "regression")

    def types(self, name, seed, discover=True):
        from geomt.validate import validate
        v = validate(os.path.join(self.CORPUS, name), search_paths=[self.CORPUS], seed=seed, attempts=48, discover=discover)
        b = v.branches[0][1]
        return b.choices.n_types, b

    def test_orthocenter_has_four_types_for_every_seed(self):
        for seed in (0, 2, 6):
            self.assertEqual(self.types("004_orthocenter_concurrent.gmt", seed)[0], 4, seed)

    def test_it_is_discovery_that_finds_it(self):
        n0, _ = self.types("004_orthocenter_concurrent.gmt", 0, discover=False)
        n1, b = self.types("004_orthocenter_concurrent.gmt", 0)
        self.assertEqual((n0, n1), (3, 4))
        self.assertGreaterEqual(b.discovered, 1)
        self.assertEqual(len(b.samples), 12 + b.discovered)

    def test_partial_case_table_is_seed_independent(self):
        for seed in (0, 4, 8):
            self.assertEqual(self.types("123_assert_partial_case_table.gmt", seed)[0], 3, seed)

    def test_hinge_rows_match_their_definition(self):
        import numpy as np
        from geomt import discover as D
        rng = np.random.default_rng(3)
        x = rng.normal(size=12)
        specs = D._order_specs({0: 0, 1: 2, 2: 4, 3: 6}, (0, 1, 2, 3))
        self.assertEqual(len(specs), 4)
        for mu in (0.0, 0.05):
            r, J = D._hinge_rows(specs, x, mu, True)
            r0, _ = D._hinge_rows(specs, x, mu, False)
            self.assertTrue(np.array_equal(r, r0))
            h = 1e-6
            for i in range(len(specs)):
                if r[i] > 0:
                    for k in range(12):
                        xp, xm = x.copy(), x.copy()
                        xp[k] += h
                        xm[k] -= h
                        fd = (D._hinge_rows(specs, xp, mu, False)[0][i] - D._hinge_rows(specs, xm, mu, False)[0][i]) / (2 * h)
                        self.assertAlmostEqual(J[i, k], fd, delta=2e-4 * (1 + abs(fd) + mu * 10))
                else:
                    self.assertTrue(np.all(J[i] == 0))


if __name__ == "__main__":
    unittest.main()

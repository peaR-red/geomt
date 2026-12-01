import os, sys, unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_geomt import Base
from geomt import realize as R
from geomt.assertions import witness_form

HERE = os.path.dirname(os.path.abspath(__file__))
PRELUDE = "import: (perp, midpoint, between, beyond) -> basic\n"


def notes(v, code):
    return [n for d in v.diags.items if d.code == code for n in d.notes]


class TestAssertionDiagnostics(Base):
    TRAP = PRELUDE + """
    point: A, B
    point: .midpoint(A,B) -> M
    line: g
    assert Col:
      { g.points(A,M,B) }
    """
    EXISTENTIAL = PRELUDE + """
    point: A, B
    point: .midpoint(A,B) -> M
    assert Col:
      { line: _g
        _g.points(A,M,B) }
    """

    def test_free_line_is_false_and_explained(self):
        v = self.full(self.TRAP)
        self.assertEqual(self.codes(v.diags), {"E401"})
        ns = " | ".join(notes(v, "E401"))
        self.assertIn("is a free line of the file", ns)
        self.assertIn("`line: _g` on one line", ns)
        self.assertIn("`_g.points(A,M,B)`", ns)

    def test_counterexample_names_the_statement_objects(self):
        v = self.full(self.TRAP)
        ns = " | ".join(notes(v, "E401"))
        for name in ("A=(", "M=(", "B=(", "g:"):
            self.assertIn(name, ns)
        self.assertIn("A ∈ g fails (off by", ns)

    def test_existential_form_is_forced(self):
        v = self.full(self.EXISTENTIAL)
        self.assertEqual(self.codes(v.diags), set())
        self.assertTrue(any(r.status == "forced" for r in v.assertions))

    def test_constructed_line_is_forced(self):
        v = self.full(PRELUDE + """
        point: A, B
        point: .midpoint(A,B) -> M
        line: .points(A,B) -> g
        assert Col:
          { g.points(M) }
        """)
        self.assertEqual(self.codes(v.diags), set())

    def test_no_hint_for_determined_objects(self):
        v = self.full(PRELUDE + """
        point: A, B
        point: .midpoint(A,B) -> M
        assert Wrong:
          { dist(A,M) = dist(A,B) }
        """)
        self.assertEqual(self.codes(v.diags), {"E401"})
        self.assertNotIn("free", " ".join(notes(v, "E401")))

    def test_witness_form(self):
        self.assertEqual(witness_form("g.points(A,P,Q)", "g"), "_g.points(A,P,Q)")
        self.assertEqual(witness_form("g.points(g1, g)", "g"), "_g.points(g1, _g)")
        self.assertEqual(witness_form("dist(A,O_1) = dist(O_1,B)", "O_1"), "dist(A,_O_1) = dist(_O_1,B)")

    def test_semicolon_note_mentions_newlines(self):
        v = self.full(PRELUDE + "point: A, B\nassert One: { line: _g; _g.points(A,B) }\n")
        self.assertIn("E002", {d.code for d in v.diags.items})
        self.assertTrue(any("separate lines" in n for d in v.diags.items if d.code == "E002" for n in d.notes))


class TestConfigurationTypes(Base):
    def types(self, path):
        from geomt.validate import validate
        v = validate(path, search_paths=[os.path.dirname(path)], attempts=48)
        return v, [b[1].choices.n_types if b[1].choices else None for b in v.branches]

    def test_witness_orders_are_not_types(self):
        for f, was in (("016_reflection_via_midpoint.gmt", 7), ("019_isosceles_trapezoid.gmt", 11),
                       ("037_perp_chain_rectangle.gmt", 12), ("100_multi_output_method.gmt", 12)):
            v, t = self.types(os.path.join(HERE, "corpus", "regression", f))
            self.assertLess(t[0], was, f)
            self.assertFalse(v.diags.errors, f)

    def test_real_hidden_case_distinction_is_kept(self):
        v, t = self.types(os.path.join(HERE, "..", "examples", "07_prop_i2.gmt"))
        self.assertEqual(t[0], 2)


class TestEvaluatorIdentity(unittest.TestCase):
    def test_simple_rows_match_reference(self):
        rng = np.random.default_rng(3)
        n = 24
        x = rng.normal(size=n)
        pairs = [((1, 0, 4, 0.0), (1, 8, 12, 0.0)), ((1, 2, 6, 0.0), (0, 0, 0, 0.7)), ((2, 14, 0, 0.0), (1, 10, 16, 0.0)),
                 ((0, 0, 0, 1.3), (2, 17, 0, 0.0))]
        S = R._Simple(pairs, n)
        r, J = S.eq(x, True)

        def val(c, P, Q, V):
            return V if c == 0 else float(np.hypot(x[P] - x[Q], x[P + 1] - x[Q + 1])) if c == 1 else float(np.exp(x[P + 2]))
        ref = np.array([val(*a) - val(*b) for a, b in pairs])
        self.assertTrue(np.allclose(r, ref, rtol=0, atol=1e-15))
        h = 1e-7
        Jn = np.zeros((len(pairs), n))
        for k in range(n):
            xp = x.copy(); xp[k] += h
            Jn[:, k] = (S.eq(xp, False)[0] - r) / h
        self.assertTrue(np.allclose(J, Jn, atol=1e-5))


class TestCorpusAdditions(Base):
    def test_trap_program_in_corpus(self):
        from geomt.validate import validate
        p = os.path.join(HERE, "corpus", "regression", "140_assert_free_line_trap.gmt")
        v = validate(p, search_paths=[os.path.dirname(p)], attempts=24)
        self.assertEqual({d.code for d in v.diags.errors}, {"E401"})


if __name__ == "__main__":
    unittest.main()

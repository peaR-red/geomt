import glob, os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
from test_geomt import Base
from geomt.report import build_report
import run_corpus

HERE = os.path.dirname(os.path.abspath(__file__))
CORPUS = os.path.join(HERE, "corpus", "regression")
SLOW = {"004", "019", "020", "021", "032", "037", "044", "045", "054", "058", "114"}

BIS = """
    import: (perp, midpoint) -> basic
    method bis: (point._a, point._b) -> (line._l, point._m)
    {
      line: .points(_a, _b) -> _k
      _m.midpoint(_a, _b)
      _m.perp(_l, _k)
    }
"""


class TestMultiOutput(Base):
    def test_tuple_declaration_and_attachment(self):
        v = self.full(BIS + """
            point: A, B, C
            (line, point): .bis(A, B) -> (l, M)
            line: n
            point: N
            (n, N).bis(B, C)
            point: {l, n} -> O
            dist(O, A) = dist(O, C)
        """)
        self.assertTrue(v.valid, [x.message for x in v.diags.items])
        names = {o.name for o in v.program.objects if not o.hidden}
        self.assertTrue({"l", "M", "n", "N", "O"} <= names)

    def test_tuple_broadcast(self):
        prog, d = self.static(BIS + """
            point: A, B, C, D
            (line, point): .bis([A, C], [B, D]) -> (p, X); (q, Y)
        """)
        self.assertEqual(len(d.errors), 0, [x.message for x in d.errors])
        self.assertEqual(sorted(o.name for o in prog.objects if not o.hidden), ["A", "B", "C", "D", "X", "Y", "p", "q"])

    def test_single_receiver_on_multi_output_method_hints_at_tuples(self):
        d = self.static(BIS + "point: A, B\nline: l\nl.bis(A, B)\n")[1]
        self.assertIn("E108", self.codes(d))
        self.assertTrue(any("tuple" in n for x in d.errors for n in x.notes))

    def test_tuple_arity_and_kinds(self):
        d = self.static(BIS + "point: A, B\n(line, point): .bis(A, B) -> (l)\n")[1]
        self.assertIn("E002", self.codes(d))
        d = self.static(BIS + "point: A, B\n(point, line): .bis(A, B) -> (P, l)\n")[1]
        self.assertIn("E108", self.codes(d))

    def test_duplicate_receivers_rejected(self):
        d = self.static(BIS + "point: A, B\nline: l\n(l, l).bis(A, B)\n")[1]
        self.assertIn("E126", self.codes(d))

    def test_overload_by_output_kinds(self):
        d = self.static("""
            method m: (point._a) -> line._l
            { _l.points(_a) }
            method m: (point._a) -> (line._l, point._p)
            { _l.points(_a, _p) }
        """)[1]
        self.assertEqual(self.codes(d), set())
        d = self.static("""
            method m: (point._a) -> (line._l, point._p)
            { _l.points(_a, _p) }
            method m: (point._a) -> (line._l, point._p)
            { _l.points(_a, _p) }
        """)[1]
        self.assertIn("E110", self.codes(d))

    def test_outputs_must_be_distinct_scratch_names(self):
        d = self.static("method m: (point._a) -> (line._l, point._l)\n{ _l.points(_a) }\n")[1]
        self.assertIn("E102", self.codes(d))

    def test_second_bisector_must_coincide(self):
        v = self.full(BIS + """
            point: A, B
            (line, point): .bis(A, B) -> (l, M)
            (line, point): .bis(B, A) -> (l2, M2)
        """)
        self.assertIn("E302", self.codes(v.diags))


class TestMethodSelfCheck(Base):
    def test_unsatisfiable_body(self):
        v = self.full("""
            method impossible: (point._a, point._b, point._c) -> line._l
            {
              _l.points(_a, _b, _c)
              angle(_a, _b, _c) = 90°
            }
        """)
        self.assertIn("E303", self.codes(v.diags))
        self.assertEqual(v.method_checks[0].status, "unsatisfiable")

    def test_body_forcing_coincidence(self):
        v = self.full("method same: (point._a) -> point._b\n{ dist(_a, _b) = 0 }\n")
        self.assertIn("E304", self.codes(v.diags))

    def test_profile_conditions_and_outputs(self):
        v = self.full("""
            method iso: (point._a, point._b, point._c) -> (point._d, line._m)
            {
              dist(_a, _b) = dist(_b, _c)
              line: .points(_a, _c) -> _k
              _m.points(_b, _d)
              _k.points(_d)
            }
            method mid: (point._a, point._b) -> point._m
            {
              line: .points(_a, _b) -> _l
              _l.points(_m)
              dist(_a, _m) = dist(_b, _m)
            }
        """)
        iso, mid = v.method_checks
        self.assertEqual((iso.status, iso.conditions, iso.out_free), ("ok", 1, 1))
        self.assertEqual((mid.status, mid.conditions, mid.out_free), ("ok", 0, 0))
        self.assertTrue(any(x.code == "I320" for x in v.diags.items))
        self.assertIn("self-check:", build_report(v))

    def test_stdlib_methods_pass_their_own_check(self):
        stdlib = os.path.join(HERE, "..", "geomt", "stdlib")
        for name in ("basic.gmt", "elements.gmt"):
            from geomt.validate import validate
            v = validate(os.path.join(stdlib, name), attempts=12)
            self.assertTrue(v.valid, (name, [x.message for x in v.diags.errors]))
            self.assertTrue(all(c.status == "ok" for c in v.method_checks), name)


class TestBlame(Base):
    def test_core_names_only_the_conflicting_statements(self):
        v = self.full("""
            point: A, B, C, D
            dist(C, D) = 3
            line: l
            l.points(A, B)
            point: {l} && dist(A, _) = 1 -> P
            dist(A, P) = 2
        """)
        errs = [x for x in v.diags.errors if x.code == "E301"]
        self.assertTrue(errs, [x.message for x in v.diags.items])
        self.assertEqual(errs[0].span.line, 7)
        text = "\n".join(errs[0].notes)
        self.assertIn("dist(A, _) = 1", text)
        self.assertNotIn("dist(C, D) = 3", text)


class TestCorpus(unittest.TestCase):
    def test_corpus_programs(self):
        full = bool(os.environ.get("GEOMT_FULL_CORPUS"))
        files = sorted(glob.glob(os.path.join(CORPUS, "[0-9]*.gmt")))
        self.assertGreater(len(files), 80)
        for f in files:
            base = os.path.basename(f)
            if base[:3] in SLOW and not full:
                continue
            with self.subTest(base):
                exp = run_corpus.expected(f)
                self.assertIsNotNone(exp, "missing `// expect:` header")
                got = run_corpus.verdict(f, CORPUS, 0, 24)
                self.assertTrue(run_corpus.matches(exp, got), f"expected {exp}, got {got}")


if __name__ == "__main__":
    unittest.main()

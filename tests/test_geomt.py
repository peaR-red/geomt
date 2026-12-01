import os, sys, tempfile, textwrap, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from geomt.lexer import tokenize
from geomt.parser import Parser
from geomt.errors import Diagnostics
from geomt.elaborate import analyze
from geomt.validate import validate
from geomt.report import build_report
from geomt.ir import Obj
from geomt.facts import analyze_facts

ATTEMPTS = 12


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, src, name="main.gmt"):
        p = os.path.join(self.tmp.name, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(src))
        return p

    def static(self, src):
        d = Diagnostics()
        prog, _ = analyze(self.write(src), d)
        return prog, d

    def full(self, src, **kw):
        return validate(self.write(src), attempts=ATTEMPTS, **kw)

    def codes(self, d):
        return {x.code for x in d.items if x.severity == "error"}


class TestLexParse(Base):
    def test_unicode_names_numbers_degrees(self):
        toks = tokenize("point: A′, O₁, 点\nangle(A,B,C) = 2.5 * 90°", "t")
        vals = [t.value for t in toks if t.kind in ("NAME", "NUM")]
        self.assertIn("A′", vals); self.assertIn("O₁", vals); self.assertIn("点", vals)
        self.assertIn("2.5", vals)

    def test_newlines_ignored_inside_parens(self):
        d = Diagnostics()
        st = Parser(tokenize("l.points(A,\n  B)\n", "t"), d).program()
        self.assertEqual((len(st), len(d.items)), (1, 0))

    def test_multiple_syntax_errors_are_all_reported(self):
        _, d = self.static("point: A\nl.points(A B)\n_x\npoint: B\n")
        self.assertEqual(len([x for x in d.errors if x.code == "E002"]), 2)

    def test_semicolon_among_plain_names_has_hint(self):
        _, d = self.static("point: A; B\n")
        self.assertTrue(any("`,`" in n for x in d.errors for n in x.notes))


class TestStatic(Base):
    def test_redeclaration(self):
        self.assertIn("E102", self.codes(self.static("point: A\npoint: A\n")[1]))

    def test_undefined_and_type_errors(self):
        c = self.codes(self.static("point: A\nline: l\nl.points(A, Z)\npoint: {A} -> B\n")[1])
        self.assertTrue({"E101", "E109"} <= c)

    def test_self_reference_needs_placeholder(self):
        d = self.static("point: A\npoint: dist(Q,A) = dist(Q,A) -> Q\n")[1]
        self.assertIn("E101", self.codes(d))
        self.assertTrue(any("`_`" in n for x in d.errors for n in x.notes))

    def test_placeholder_outside_declaration(self):
        self.assertIn("E105", self.codes(self.static("point: A\ndist(A,_) = 1\n")[1]))

    def test_global_names_cannot_start_with_underscore(self):
        self.assertIn("E106", self.codes(self.static("point: _A\n")[1]))

    def test_dimension_mismatch(self):
        d = self.static("point: A, B, C\ndist(A,B) = angle(A,B,C)\n")[1]
        self.assertIn("E115", self.codes(d))

    def test_degenerate_angle_and_radius(self):
        d = self.static("point: A, B\ncircle: c\nc.rad(A,A)\nangle(A,A,B) = 1\n")[1]
        self.assertTrue({"E123", "E117"} <= self.codes(d))

    def test_points_method_rejected_on_points(self):
        self.assertIn("E108", self.codes(self.static("point: A, B\nA.points(B)\n")[1]))

    def test_broadcast_arity(self):
        d = self.static("point: A, B, C, D, E\nline: .points([A,B,C],[D,E]) -> p; q\n")[1]
        self.assertIn("E113", self.codes(d))

    def test_broadcast_semantics(self):
        prog, d = self.static("point: A, X, B, Y\nline: .points([A,X],[B,Y]) -> l; m\n")
        self.assertEqual(len(d.errors), 0)
        lits = [(a.p.name, a.c.name) for c in prog.clauses for a in c.alts[0]]
        self.assertEqual(sorted(lits), [("A", "l"), ("B", "l"), ("X", "m"), ("Y", "m")])

    def test_methods_not_allowed_under_or(self):
        d = self.static("point: A\nline: l\npoint: {l} || .points(A) -> L\n")[1]
        self.assertIn("E120", self.codes(d))

    def test_method_scratch_rules_and_unused_warning(self):
        d = self.static("""
            method foo: (point._a) -> line._l
            {
              point: x
              point: _k
              _l.points(_a)
            }
        """)[1]
        self.assertIn("E107", self.codes(d))
        self.assertTrue(any(x.code == "W201" for x in d.items))

    def test_method_globals_must_precede_definition(self):
        d = self.static("""
            method foo: (point._a) -> line._l
            {
              _l.points(_a, G)
            }
            point: G
        """)[1]
        self.assertIn("E101", self.codes(d))

    def test_rejected_method_does_not_cascade(self):
        d = self.static("""
            method foo: (point._a) -> line._l
            {
              _l.points(_a, _nope)
            }
            point: A
            line: l
            l.foo(A)
        """)[1]
        self.assertEqual(self.codes(d), {"E101"})

    def test_unknown_and_duplicate_methods(self):
        d = self.static("""
            method m1: (point._a) -> point._b
            {
              _b.perp(_a)
            }
        """)[1]
        self.assertIn("E108", self.codes(d))


class TestModules(Base):
    def test_import_and_dependencies_are_hygienic(self):
        self.write("""
            method helper: (point._a, point._b) -> line._l
            { _l.points(_a, _b) }
            method top: (point._a, point._b) -> point._m
            {
              line: .helper(_a, _b) -> _k
              _k.points(_m)
              dist(_a, _m) = dist(_b, _m)
            }
        """, "mod.gmt")
        prog, d = self.static("""
            import: top -> mod
            point: A, B
            point: .top(A, B) -> M
        """)
        self.assertEqual(len(d.errors), 0)
        self.assertTrue(any("helper" in x for x in prog.imports[0].deps))
        d2 = self.static("import: top -> mod\npoint: A, B\nline: l\nl.helper(A,B)\n")[1]
        self.assertIn("E108", self.codes(d2))

    def test_module_must_not_declare_objects(self):
        self.write("point: A\n", "bad.gmt")
        self.assertIn("E112", self.codes(self.static("import: bad\n")[1]))

    def test_missing_module_and_missing_method(self):
        self.assertIn("E125", self.codes(self.static("import: ghost\n")[1]))
        self.assertIn("E124", self.codes(self.static("import: nope -> basic\n")[1]))

    def test_cyclic_import(self):
        self.write("import: b\n", "a.gmt")
        self.write("import: a\n", "b.gmt")
        self.assertIn("E111", self.codes(self.static("import: a\n")[1]))


class TestRealization(Base):
    HEAD = "import: perp -> basic\npoint: A, B\nline: l, m\npoint: .perp(l, m) -> P\nl.points(A)\nm.points(B)\n"

    def test_perp_is_really_perpendicular(self):
        self.assertTrue(self.full(self.HEAD + "angle(A,P,B) = 90°\n").valid)

    def test_perp_is_not_60_degrees(self):
        v = self.full(self.HEAD + "angle(A,P,B) = 60°\n")
        self.assertIn("E301", self.codes(v.diags))

    PAR = """
        import: perp -> basic
        method parallel: (point._p, line._l) -> line._m
        {
          line: _k
          point: .perp(_l, _k) -> _f
          _k.points(_p)
          _p.perp(_k, _m)
        }
        point: P
        line: l
        line: .parallel(P, l) -> m
    """

    def test_user_method_parallel_is_valid(self):
        v = self.full(self.PAR)
        self.assertTrue(v.valid, [x.message for x in v.diags.items])
        self.assertFalse(v.diags.warnings)

    def test_parallel_lines_cannot_meet(self):
        v = self.full(self.PAR + "point: {l, m} -> X\n")
        self.assertIn("E302", self.codes(v.diags))

    def test_two_circle_construction(self):
        v = self.full("""
            point: A, B
            circle: .rad(A,B) -> p, .rad(B,A) -> q
            point: {p,q} -> X; Y
            line: .points([A,X],[B,Y]) -> l; m
            point: {l,m} -> M
        """)
        self.assertTrue(v.valid, [x.message for x in v.diags.items])

    def test_impossible_constraints(self):
        v = self.full("point: A, B, C\nline: l\nl.points(A,B,C)\nangle(A,B,C) = 90°\n")
        self.assertIn("E301", self.codes(v.diags))

    def test_forced_degeneracy_lines(self):
        v = self.full("point: A, B\nline: l, m\nl.points(A,B)\nm.points(A,B)\n")
        self.assertIn("E302", self.codes(v.diags))

    def test_forced_degeneracy_points(self):
        v = self.full("point: A, B\ndist(A,B) = 0\n")
        self.assertIn("E302", self.codes(v.diags))

    def test_negation_is_a_genericity_assertion(self):
        v = self.full("point: A, B\nline: l\nl.points(A,B)\npoint: {l} && !{l} -> C\n")
        self.assertFalse(v.valid)

    def test_disjunction_makes_branches(self):
        v = self.full("point: A, B\nline: l, m\nl.points(A,B)\npoint: {l} || {m} -> C\n")
        self.assertEqual((len(v.branches), v.valid), (2, True))

    def test_dof_of_free_triangle_is_two(self):
        v = self.full("point: A, B, C\n")
        self.assertEqual(v.branches[0][1].dof, 2)

    def test_midpoint_consequences(self):
        v = self.full("""
            import: midpoint -> basic
            point: A, B
            line: l
            l.points(A,B)
            point: .midpoint(A,B) -> M
        """)
        self.assertTrue(v.valid)
        facts = v.branches[0][1].facts
        self.assertTrue(any("M lies on line l" in f for f in facts))
        self.assertTrue(any("A, B, M are collinear" in f and f.startswith("forced:") for f in facts))
        self.assertTrue(any("M lies between A and B" in f and f.startswith("forced:") for f in facts))

    def test_partial_exact_relation_requires_multiple_supporting_realizations(self):
        objs = [Obj(i, "point", n, None, False, None) for i, n in enumerate(("A", "B", "C", "D"), 1)]
        off = {o.id: 2 * i for i, o in enumerate(objs)}
        r1 = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 1.0]
        r2 = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 1.0]
        r3 = [0.0, 0.0, 1.0, 0.0, 0.0, 1.0, 1.0, 2.0]
        results = analyze_facts(objs, off, [r1, r2, r3], [])
        eq = [r for r in results if r.fact.kind == "eqdist" and r.classification == "partial"]
        self.assertTrue(eq)
        self.assertEqual(eq[0].support, 2)
        self.assertEqual(eq[0].total, 3)

    def test_absolute_length_unpins_scale(self):
        self.assertTrue(self.full("point: A, B\ndist(A,B) = 5\n").valid)

    def test_report_is_generated(self):
        v = self.full("point: A, B\nline: l\nl.points(A,B)\n")
        r = build_report(v)
        for sec in ("1. Summary", "5. Objects", "6. Relations", "7. Realization"):
            self.assertIn(sec, r)


I2_COLLEAGUE = """
method equilateral: (point._a,point._b) -> point._c
  {
    circle: .rad(_a,_b) && .points(_c) -> _f, .rad(_b,_a) && .points(_c) -> _g
  }

method copy_segment: (point._a,point._b,point._c) -> point._x
  {
    point: .equilateral(_a,_b) -> _d, _e, _f, _g
    line: .points(_d,[_a,_b],[_e,_f],[_x,_g]) -> _l; _m
    circle: .rad(_b,_c) && .points(_g) -> _p, .rad(_d,_g) && .points(_x) -> _q
  }

point: A, B, C
point: .copy_segment(A,B,C) -> D
"""


class TestWarningSemantics(Base):
    def warns(self, src):
        return [x for x in self.static(src)[1].items if x.code == "W201"]

    def test_constrained_unused_scratch_is_not_flagged(self):
        self.assertEqual(self.warns("""
            method foo: (line._l) -> point._a
            {
              point: {_l} -> _k
              circle: .rad(_a, _a) -> _c
              _l.points(_a)
            }"""), [])

    def test_plain_unused_scratch_is_flagged(self):
        w = self.warns("method foo: (line._l) -> point._a\n{\n  point: _k\n  _l.points(_a)\n}\n")
        self.assertEqual(len(w), 1)
        self.assertIn("without any condition", w[0].message)

    def test_plain_scratch_used_through_broadcast_is_not_flagged(self):
        self.assertEqual(self.warns("""
            method foo: (point._a, point._b) -> point._c
            {
              point: _e, _f
              line: .points(_a, [_e, _f]) -> _l; _m
              _l.points(_b)
              _m.points(_c)
            }"""), [])

    def test_unused_parameter_still_warns(self):
        d = self.static("method foo: (point._a, point._b) -> line._l\n{\n  _l.points(_a)\n}\n")[1]
        self.assertTrue(any(x.code == "W202" for x in d.items))

    def test_colleagues_i2_has_no_warnings(self):
        v = self.full(I2_COLLEAGUE + "dist(B,C) = 5\ndist(A,D) = 3\n")
        self.assertEqual([x.code for x in v.diags.warnings], [])


class TestInequalities(Base):
    def verdict(self, body):
        v = self.full("point: A, B, C\n" + body)
        return v, self.codes(v.diags)

    def test_gt_is_normalised_and_negation_is_folded(self):
        prog, d = self.static("point: A, B, C\ndist(A,B) > dist(A,C)\n!(dist(A,B) < dist(A,C))\n")
        self.assertEqual(len(d.errors), 0)
        a, b = [c.alts[0][0] for c in prog.clauses]
        self.assertTrue(a.strict and not b.strict)
        self.assertEqual((a.a[2].name, a.b[2].name), ("C", "B"))

    def test_consistent_inequalities(self):
        self.assertTrue(self.verdict("dist(A,B) < dist(A,C)\nangle(A,B,C) < 90\nangle(A,B,C) > 30°")[0].valid)

    def test_contradictory_pair_is_impossible(self):
        self.assertIn("E301", self.verdict("angle(A,B,C) < 90°\nangle(A,B,C) > 100°")[1])

    def test_strict_inequality_forced_to_equality(self):
        self.assertIn("E302", self.verdict("dist(A,B) < dist(A,B)")[1])
        self.assertIn("E302", self.verdict("dist(A,B) < dist(A,C)\ndist(A,C) < dist(B,C)\ndist(B,C) < dist(A,B)")[1])

    def test_nonstrict_pair_forces_equality(self):
        v, c = self.verdict("dist(A,B) <= dist(A,C)\ndist(A,C) <= dist(A,B)")
        self.assertTrue(v.valid)
        self.assertTrue(any(f.startswith("forced: dist(A,B) = dist(A,C)") for f in v.branches[0][1].facts))

    def test_nonstrict_inequality_does_not_fake_a_discrete_case(self):
        v, _ = self.verdict("!(dist(A,B) < dist(A,C))")
        self.assertFalse(any("partial" in f for f in v.branches[0][1].facts))

    def test_dimension_mismatch_and_triangle_inequality(self):
        self.assertIn("E115", self.verdict("dist(A,B) < angle(A,B,C)")[1])
        v = self.full("point: A, B, C\nline: l\nl.points(A,B,C)\ndist(A,C) > dist(A,B) + dist(B,C)\n")
        self.assertIn("E302", self.codes(v.diags))

    def test_absolute_length_bounds_free_the_scale(self):
        v = self.full("point: A, B\ndist(A,B) > 3\ndist(A,B) < 4\n")
        self.assertTrue(v.valid)

    def test_between_and_beyond(self):
        v = self.full("import: (between, beyond) -> basic\npoint: A, B\npoint: .between(A,B) -> M\n"
                      "point: .beyond(A,B) -> C\n")
        self.assertTrue(v.valid, [x.message for x in v.diags.items])
        f = v.branches[0][1].facts
        self.assertTrue(any("M lies between A and B" in x for x in f))
        self.assertTrue(any("B lies between A and C" in x for x in f))


class TestChoices(Base):
    def test_order_analysis_on_synthetic_samples(self):
        from geomt.ir import Obj
        from geomt.choices import analyze_choices
        objs = [Obj(i, "point", n, None, False, None) for i, n in enumerate("ABC", 1)]
        off = {o.id: 2 * k for k, o in enumerate(objs)}
        mk = lambda a, b, c: [a, 0.0, b, 0.0, c, 0.0]
        ch = analyze_choices(objs, off, [mk(0, 1, 2), mk(0, 2, 1), mk(0, 1, 2), mk(1, 0, 2)], [], set())
        self.assertEqual(ch.n_types, 3)
        self.assertEqual(len(ch.varying), 1)
        self.assertEqual(sorted(c for _, c in ch.varying[0].patterns), [1, 1, 2])

    def test_free_witnesses_are_ignored(self):
        from geomt.ir import Obj
        from geomt.choices import analyze_choices
        objs = [Obj(1, "point", "A", None, False, None), Obj(2, "point", "B", None, False, None),
                Obj(3, "point", "w", None, True, "m#1")]
        off = {1: 0, 2: 2, 3: 4}
        ch = analyze_choices(objs, off, [[0, 0, 1, 0, 2, 0], [0, 0, 1, 0, -1, 0]], [], {3})
        self.assertEqual(ch.n_types, 1)

    def test_colleagues_i2_is_valid_and_here_is_why(self):
        v = self.full(I2_COLLEAGUE + "dist(B,C) = 5\ndist(A,D) = 3\n", seed=1)
        self.assertTrue(v.valid)

    def test_missing_direction_is_reported_as_configuration_types(self):
        v = validate(self.write(I2_COLLEAGUE), attempts=80, samples=16)
        self.assertTrue(v.valid)
        r = v.branches[0][1]
        self.assertTrue(any(f.startswith("partial: dist(A,D) = dist(B,C)") for f in r.facts))
        self.assertGreater(r.choices.n_types, 2)
        self.assertEqual(len(r.choices.varying), 2)
        self.assertTrue(r.choices.explained[0].type_determined)
        self.assertTrue(any(x.code == "I310" for x in v.diags.items))
        self.assertIn("configuration types", build_report(v))

    def test_stating_direction_proves_euclid_i2(self):
        src = "import: copy_segment -> elements\npoint: A, B, C\npoint: .copy_segment(A,B,C) -> D\n"
        v = self.full(src)
        self.assertTrue(v.valid)
        r = v.branches[0][1]
        self.assertTrue(any(f == "forced: dist(A,D) = dist(B,C)" for f in r.facts))
        self.assertFalse(any(x.code == "I310" for x in v.diags.items))
        self.assertEqual(r.choices.n_types, 1)
        for e in ("dist(B,C) = 5\ndist(A,D) = 3\n", "dist(A,D) = 3\ndist(B,C) = 5\n"):
            self.assertIn("E301", self.codes(self.full(src + e).diags))

    def test_transitive_dependencies_are_listed(self):
        prog, d = self.static("import: copy_segment -> elements\n")
        self.assertEqual(len(d.errors), 0)
        self.assertEqual(sorted(prog.imports[0].deps), ["beyond(point)", "equilateral(point)"])


class TestEngine(Base):
    def test_no_overflow_crash_with_many_restarts(self):
        v = validate(self.write(I2_COLLEAGUE + "dist(B,C) = 5\ndist(A,D) = 3\n"), attempts=90)
        self.assertTrue(v.valid)

    def test_reflected_solutions_count_once(self):
        v = self.full("point: A, B\ncircle: .rad(A,B) -> p, .rad(B,A) -> q\npoint: {p,q} -> X; Y\n")
        self.assertEqual(len(v.branches[0][1].samples), 1)
        self.assertEqual(v.branches[0][1].choices, None)

    def test_cli_options(self):
        from geomt.cli import main
        p = self.write("point: A, B\nline: l\nl.points(A,B)\n")
        self.assertEqual(main([p, "--no-report", "-q", "--no-choices", "--samples", "3", "--attempts", "12"]), 0)


EXAMPLES = {"01_midpoint": True, "02_two_circles": True, "03_perp_right_angle": False, "04_user_method": False,
            "05_disjunction": True, "06_errors": False, "07_prop_i2": True, "08_prop_i2_fixed": True}


class TestExamples(Base):
    def test_every_example_has_its_documented_verdict(self):
        root = os.path.join(os.path.dirname(__file__), "..", "examples")
        for name, expected in EXAMPLES.items():
            with self.subTest(example=name):
                v = validate(os.path.join(root, name + ".gmt"), attempts=48)
                self.assertEqual(v.valid, expected, [x.message for x in v.diags.errors])


if __name__ == "__main__":
    unittest.main()

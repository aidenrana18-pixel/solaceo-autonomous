"""Numeric comparison guards and fresh public SymPy issues from SWE-bench Full."""

# The warning was an exception in the official run. Promote it in isolated
# development probes too, without changing repository-wide warning settings.
WARNING_GUARD = """import warnings
warnings.filterwarnings('error', message='NotImplemented should not be used in a boolean context')
"""

NUMERIC_REPLAY_PROBES = {
    "reflected_numeric_equality": WARNING_GUARD + """from sympy import Float, Integer, Rational, Symbol
from sympy.core.basic import Basic
class Comparable:
    def __eq__(self, other):
        return isinstance(other, Basic)

x = Comparable()
for value in (Integer(4), Rational(5,7), Float('2.25'), Symbol('t')):
    assert value == x
""",
    "mixed_real_order": WARNING_GUARD + """from sympy import Float, Rational, sqrt
assert Rational(4,5) < Float('0.85') < sqrt(2)
assert sqrt(3) > Rational(5,3)
""",
    "finite_infinite_order": WARNING_GUARD + """from sympy import exp, oo
assert -oo < exp(-2) < oo
""",
    "nan_ordering": WARNING_GUARD + """from sympy import Integer, nan, zoo
assert not nan.has(zoo)
try:
    nan < Integer(7)
except TypeError:
    pass
else:
    raise AssertionError('NaN ordering must raise TypeError')
""",
    "irrational_inverse": WARNING_GUARD + """from sympy import sqrt
assert sqrt(3).invert(sqrt(5)) == 1/sqrt(3)
""",
    "complex_infinity_traversal": WARNING_GUARD + """from sympy import I, S, Symbol, oo
x = Symbol('x')
assert not (x + 2).has(S.ComplexInfinity)
assert oo**(2+I) is S.ComplexInfinity
""",
}

# Stable controls for unrelated issues. Reflected handling of unknown objects
# varies intentionally across historical revisions and is only a replay probe.
NUMERIC_GUARDS = {name: source for name, source in NUMERIC_REPLAY_PROBES.items()
                  if name != "reflected_numeric_equality"}

NUMERIC_CASES = {
    11818: (
        ("sets/sets.py sets/fancysets.py",
         "from sympy import FiniteSet, S, Union, oo\nu = Union(FiniteSet(oo), S.Complexes)",
         "u != S.Complexes and u.contains(oo) == S.true",
         "u.contains(2) == S.true"),
        {"signed_infinity": "Union(FiniteSet(-oo),S.Complexes).contains(-oo) == S.true",
         "finite_value": "Union(FiniteSet(2),S.Complexes) == S.Complexes"},
    ),
    11862: (
        ("utilities/lambdify.py printing/lambdarepr.py printing/pycode.py",
         "from sympy import Symbol, lambdify, sqrt\nfrom mpmath import mp\nmp.dps=55\nx=Symbol('x')\n"
         "def error(n):\n    expr=(sqrt(n)-x).evalf(50)\n    return abs(lambdify(x,expr,modules='mpmath')(mp.sqrt(n)))",
         "error(2) < mp.mpf('1e-45')", "error(3) < mp.mpf('1e-45')"),
        {"rational_baseline": "lambdify(x,x+2,modules='mpmath')(mp.mpf('0.5')) == mp.mpf('2.5')",
         "third_irrational": "error(7) < mp.mpf('1e-45')"},
    ),
    12428: (
        ("matrices/expressions/diagonal.py matrices/expressions/matexpr.py",
         "from sympy import DiagonalMatrix, MatrixSymbol, symbols\na=MatrixSymbol('A',3,3)\nd=DiagonalMatrix(a)\ni,j=symbols('i j',integer=True)",
         "d[i,j].subs(j,i) == a[i,i]", "d[1,1] == a[1,1]"),
        {"off_diagonal_zero": "d[0,2] == 0",
         "symbol_substitution": "d[i,j].subs({i:2,j:1}) == 0"},
    ),
    12454: (
        ("matrices/matrices.py matrices/common.py matrices/dense.py",
         "from sympy import Matrix, zeros",
         "zeros(4,2).is_upper", "Matrix([[1,2],[0,3],[0,0]]).is_upper"),
        {"lower_entry": "not Matrix([[1,2],[0,3],[0,1]]).is_upper",
         "square_baseline": "Matrix([[1,2],[0,3]]).is_upper"},
    ),
    12906: (
        ("core/relational.py",
         "from sympy import symbols\nx,y = symbols('x y')\nr=x**2 > -y/x",
         "r.canonical == r.canonical.canonical",
         "(x**3 > -2*y/x).canonical == (x**3 > -2*y/x).canonical.canonical"),
        {"equivalent_orientation": "(x < y).canonical == (y > x).canonical",
         "idempotent_simple": "(x > y).canonical.canonical == (x > y).canonical"},
    ),
    13177: (
        ("core/mod.py",
         "from sympy import Mod, Rational, Symbol\nx=Symbol('x')\nn=Symbol('n',integer=True)",
         "Mod(x**2,x).subs(x,Rational(3,2)) == Rational(3,4)",
         "Mod(x**2,x).subs(x,Rational(5,2)) == Rational(5,4)"),
        {"integer_specialization": "Mod(n**2,n) == 0",
         "unchanged_exact_division": "Mod(12,3) == 0"},
    ),
    13429: (
        ("core/numbers.py core/expr.py",
         "from sympy import Rational, pi, sqrt\nr=Rational(905502432259640373,288230376151711744)",
         "bool(pi < r) and bool(r > pi)",
         "bool(r-pi > 0) == bool(pi < r)"),
        {"reversed_order": "bool(r <= pi) == bool(pi >= r) and bool(r <= pi) is False",
         "far_from_rounding": "bool(Rational(7,5) < sqrt(2) < Rational(3,2))"},
    ),
    13581: (
        ("core/mod.py",
         "from sympy import Mod, Symbol\nx=Symbol('x',integer=True)",
         "Mod(Mod(x+1,2)+1,2) == Mod(x,2)",
         "Mod(Mod(x+2,5)+3,5) == Mod(x,5)"),
        {"different_modulus": "Mod(Mod(x,3)+3,3) == Mod(x,3)",
         "numeric_modulo": "Mod(-3,5) == 2"},
    ),
    13915: (
        ("core/power.py core/mul.py core/add.py",
         "from sympy import S, symbols\na,b=symbols('a b')\nr=(1/(a+b)+1/(a-b))/(1/(a+b)-1/(a-b))",
         "r.subs(b,a) is S.NaN",
         "r.subs(b,-a) is S.NaN"),
        {"regular_point": "r.subs({a:3,b:1}) == -3",
         "same_limit": "r.limit(b,a) == -1"},
    ),
    14333: (
        ("core/numbers.py core/intfunc.py",
         "from sympy import Mod, mod_inverse",
         "mod_inverse(-2,5) == 2 and mod_inverse(2,-5) == -2",
         "mod_inverse(-3,7) == 2 and mod_inverse(3,-7) == -2"),
        {"signed_congruence": "all(Mod(a*mod_inverse(a,m),m) == Mod(1,m) for a,m in [(3,7),(-3,7),(3,-7),(-3,-7)])",
         "positive_control": "mod_inverse(2,5) == 3"},
    ),
    16437: (
        ("core/numbers.py",
         "from sympy import Float",
         "Float('1_234.345_678',24) == Float('1234.345678',24)",
         "Float('9_876.54_321',28) == Float('9876.54321',28)"),
        {"negative_value": "Float('-1_000.0_125',28) == Float('-1000.0125',28)",
         "plain_string": "Float('12.5',24) == Float('12.5',24)"},
    ),
    18030: (
        ("polys/polyfuncs.py",
         "from sympy import Symbol, interpolate\nx=Symbol('x')",
         "interpolate((18,25,43,70,115),5) == 115",
         "interpolate((4,9,16),2) == 9"),
        {"explicit_points": "interpolate(((2,4),(3,9),(4,16)),4) == 16",
         "symbolic_polynomial": "interpolate((1,4,9),x).expand() == x**2"},
    ),
    18109: (
        ("core/add.py core/mul.py core/expr.py printing/pretty/pretty.py",
         "from sympy import Add, Mul, S, evaluate, oo\n"
         "def difference(lhs,rhs):\n    with evaluate(False):\n        return lhs-rhs",
         "isinstance(difference(oo,oo),Add)",
         "isinstance(difference(S.NegativeInfinity,S.NegativeInfinity),Add)"),
        {"preserve_evaluated_nan": "(oo-oo) is S.NaN",
         "preserve_unevaluated_terms": "len(difference(oo,oo).args) == 2"},
    ),
    18168: (
        ("sets/fancysets.py sets/sets.py",
         "from sympy import S",
         "S.Rationals.is_closed is False", "S.Rationals.is_open is False"),
        {"integers_closed": "S.Integers.is_closed is True",
         "rationals_unchanged_membership": "S.Rationals.contains(S.Half) == S.true"},
    ),
    18650: (
        ("core/power.py core/mul.py",
         "from sympy import Rational, sqrt",
         "sqrt(8)**Rational(2,3) == 2",
         "sqrt(27)**Rational(2,3) == 3"),
        {"reciprocal": "sqrt(125)**Rational(-2,3) == Rational(1,5)",
         "ordinary_power": "sqrt(9)**2 == 9"},
    ),
    20565: (
        ("sets/fancysets.py sets/sets.py",
         "from sympy import Float, Rational, S, pi",
         "S.Rationals.contains(0.5) == S.true",
         "S.Rationals.contains(Float('-0.125')) == S.true"),
        {"irrational_excluded": "S.Rationals.contains(pi) == S.false",
         "exact_rational": "S.Rationals.contains(Rational(1,7)) == S.true"},
    ),
    21286: (
        ("sets/fancysets.py",
         "from sympy import Range, Symbol\nk=Symbol('k',integer=True)",
         "Range(k,k+3,5).reversed.sup == k",
         "Range(k,k+1,5) == Range(k,k+4,5)"),
        {"shifted_symbolic_count": "Range(k+2,k+8,3).size == 2",
         "concrete_control": "list(Range(3,7,2)) == [3,5]"},
    ),
    21313: (
        ("sets/fancysets.py sets/sets.py",
         "from sympy import Float, Rational, S, Symbol, imageset\nx=Symbol('x')\nb=Float('0.433')\nc=Float('0.341')\na=Float('0.092')",
         "b in imageset(x,b+c*x,S.Integers)",
         "a in imageset(x,a+c*x,S.Integers)"),
        {"float_origin_preserved": "Float('0.812') in imageset(x,Float('0.812')+c*x,S.Integers)",
         "exact_control": "Rational(3,7) in imageset(x,Rational(3,7)+2*x,S.Integers)"},
    ),
}

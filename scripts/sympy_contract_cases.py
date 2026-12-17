"""Diagnostic probes and a disjoint cohort for SymPy contract checks.

Each fresh issue pairs the earlier setup/reproducer/edge form with named
behavioral contracts. Diagnostic fixtures are used only with saved patches
from the earlier study and are excluded from fresh inference.
"""

DIAGNOSTIC_PROBES = {
    14248: {
        "alternate_renderer": r"""from sympy import MatrixSymbol, latex, pretty
a,b = (MatrixSymbol(name,3,3) for name in ('M','N'))
assert '-M' in latex(-a)
assert '+ -' not in pretty(a-a*b,use_unicode=False)
""",
        "larger_negative_coefficient": """from sympy import MatrixSymbol
a = MatrixSymbol('M',3,3)
assert str(-3*a) == '-3*M'
""",
    },
    18763: {
        "product_grouping": r"""from sympy import Subs, Symbol, latex
a,b = (Symbol(name) for name in ('a','b'))
assert r'\left(a b\right)' in latex(Subs(a*b,a,4))
""",
        "whole_power_grouping": r"""from sympy import Subs, Symbol, latex
a = Symbol('a')
text = latex(Subs(a**2,a,4))
assert r'\left(' in text and r'\right)' in text
""",
    },
    21930: {
        "fermion_sibling": r"""from sympy import Symbol,latex
from sympy.physics.secondquant import Fd
q = Symbol('q')
assert latex(Fd(q)) == r'{a^\dagger_{q}}'
""",
    },
    22080: {
        "standalone_printer_contract": """from sympy import Mod, Symbol, pycode
q = Symbol('q')
assert pycode(Mod(q,5)) == 'q % 5'
""",
        "nested_execution": """from sympy import Mod, lambdify, symbols
q,r = symbols('q r')
expression = -Mod(q,r)
fn = lambdify((q,r),expression,modules=[])
assert all(fn(a,b) == -(a%b) for a,b in [(-2,7),(9,4),(6,3)])
""",
    },
    23950: {
        "symbolic_set_elements": """from sympy import Contains, FiniteSet, symbols
x,a,b = symbols('x a b')
target = FiniteSet(a,b)
assert Contains(x,target).as_set() == target
""",
        "symbolic_interval_bound": """from sympy import Contains, Interval, Symbol
x = Symbol('x')
a = Symbol('a', positive=True)
target = Interval(0,a)
assert Contains(x,target).as_set() == target
""",
    },
}

FRESH_CASES = {
    13091: (
        ("core/basic.py core/expr.py core/numbers.py",
         """from sympy import Basic, Symbol
class Foreign:
    def __eq__(self, other):
        return isinstance(other,Basic)
    def __ne__(self, other):
        return not self == other
x = Symbol('x')
foreign = Foreign()""",
         "x == foreign", "foreign == x"),
        {"opposite_comparison": "not (x != foreign)",
         "preserve_structural_equality": "x == Symbol('x') and x != Symbol('y')"},
    ),
    13878: (
        ("stats/crv_types.py stats/crv.py",
         """from sympy import Integral, Rational, asin, pi, simplify, sqrt
from sympy.stats import Arcsin, Laplace, Uniform, cdf
f = cdf(Arcsin('x',0,3))""",
         "not f(1).has(Integral) and simplify(f(1)-2*asin(sqrt(Rational(1,3)))/pi) == 0",
         "f(Rational(3,2)) == Rational(1,2)"),
        {"support_boundaries": "f(0) == 0 and f(3) == 1",
         "laplace_location": "cdf(Laplace('y',2,3))(2) == Rational(1,2)",
         "preserve_uniform_cdf": "cdf(Uniform('z',0,4))(1) == Rational(1,4)"},
    ),
    15875: (
        ("core/add.py core/power.py",
         """from sympy import I, Symbol
def canceled(a):
    return (a+I)**2 - (a*a-1) - 2*a*I""",
         "canceled(1).is_zero is not False", "canceled(2).is_zero is not False"),
        {"known_nonzero": "(2+3*I).is_zero is False",
         "symbolic_unknown": "(Symbol('z')+I).is_zero in (None, False)"},
    ),
    16766: (
        ("printing/pycode.py printing/codeprinter.py",
         """from sympy import IndexedBase, Symbol, pycode
p = IndexedBase('p')
j = Symbol('j', integer=True)""",
         "pycode(p[0]) == 'p[0]'", "pycode(p[j]) == 'p[j]'"),
        {"nested_arithmetic": "eval(pycode(2*p[j]+1), {'p':[3,5], 'j':1}) == 11",
         "alternate_index": "pycode(p[j+1]).replace(' ','') == 'p[j+1]'"},
    ),
    16792: (
        ("utilities/codegen.py utilities/autowrap.py",
         """import numpy as np
from sympy import MatrixSymbol,S
from sympy.utilities.autowrap import autowrap
x = MatrixSymbol('x',2,1)
values = np.array([[3.0],[7.0]])""",
         "autowrap(S.One,args=(x,),backend='cython')(values) == 1.0",
         "autowrap(x[1,0],args=(x,),backend='cython')(values) == 7.0"),
        {"alternate_constant": "autowrap(S(5),args=(x,),backend='cython')(values) == 5.0",
         "alternate_argument": "autowrap(x[0,0]+2,args=(x,),backend='cython')(values) == 5.0"},
    ),
    16886: (
        ("crypto/crypto.py",
         """from sympy.crypto.crypto import encode_morse, decode_morse""",
         "encode_morse('1') == '.----'",
         "decode_morse('.----') == '1'"),
        {"preserve_neighboring_digit": "decode_morse(encode_morse('20')) == '20'",
         "mixed_round_trip": "decode_morse(encode_morse('A10')) == 'A10'"},
    ),
    19637: (
        ("core/sympify.py",
         """from sympy import Symbol
from sympy.core.sympify import kernS
x = Symbol('x')""",
         "kernS('(2*x)/(x-1)').equals(2*x/(x-1))",
         "kernS('(3*x)/(x+2)').equals(3*x/(x+2))"),
        {"preserve_symbol_binding": "kernS('z+1').free_symbols == {Symbol('z')}",
         "nested_rational_expression": "kernS('((x+1)/(x-2))/(x+3)').equals((x+1)/((x-2)*(x+3)))"},
    ),
    20428: (
        ("polys/polytools.py polys/polyclasses.py polys/densebasic.py",
         """from sympy import Poly, Rational, Symbol, sqrt
x = Symbol('x')
u = (24201+253*sqrt(9165))**Rational(1,3)
d = u + 2273005839412*sqrt(9165)
expr = -117968192370600*18**Rational(1,3)/(d*u)
expr -= 15720318185*2**Rational(2,3)*3**Rational(1,3)*u/d
expr += 15720318185*12**Rational(1,3)*u/d
expr += 117968192370600*2**Rational(1,3)*3**Rational(2,3)/(d*u)
p = Poly(expr,x)""",
         "p.clear_denoms()[1].is_zero",
         "p.clear_denoms()[1].as_expr() == 0"),
        {"scaled_zero": "Poly(expr*x,x).clear_denoms()[1].is_zero",
         "preserve_nonzero": "not Poly(x+Rational(1,2),x).clear_denoms()[1].is_zero"},
    ),
    20438: (
        ("sets/sets.py sets/handlers/intersection.py core/relational.py",
         """from sympy import Eq, FiniteSet, ProductSet, S
pair = FiniteSet(1,2)
cart = ProductSet(pair,pair)
explicit = FiniteSet((1,1),(1,2),(2,1),(2,2))""",
         "Eq(cart,explicit).simplify() == S.true",
         "cart.is_subset(explicit) is True and explicit.is_subset(cart) is True"),
        {"omitted_member": "cart.is_subset(FiniteSet((1,1),(2,1),(2,2))) is False",
         "reversed_equality": "Eq(explicit,cart).simplify() == S.true"},
    ),
    20590: (
        ("core/symbol.py core/basic.py",
         """from sympy import Symbol, Dummy
x = Symbol('x')""",
         "not hasattr(x,'__dict__')",
         "Symbol('t',integer=True).is_integer is True"),
        {"dummy_identity": "Dummy('d') != Dummy('d')",
         "ordinary_symbols_equal": "x == Symbol('x') and x != Symbol('q')"},
    ),
    20916: (
        ("printing/pretty/pretty_symbology.py printing/pretty/pretty.py",
         """from sympy import Symbol, pretty
def render(name):
    return pretty(Symbol(name),use_unicode=True)""",
         "render('omega_0') == 'ω₀'",
         "render('alpha_1') == 'α₁'"),
        {"preserve_latin_subscript": "render('x_2') == 'x₂'",
         "preserve_greek_name": "render('omega') == 'ω'"},
    ),
    21612: (
        ("parsing/latex/_parse_latex_antlr.py parsing/latex/__init__.py",
         r"""from sympy import Rational, Symbol, simplify
from sympy.parsing.latex import parse_latex
a,b,c,x = (Symbol(n) for n in ('a','b','c','x'))
def same(source, expected):
    return simplify(parse_latex(source)-expected) == 0""",
         r"same(r'\frac{\frac{a^3+b}{c}}{\frac{1}{c^2}}',c*(a**3+b))",
         r"same(r'\frac{\frac{2}{3}}{\frac{4}{5}}',Rational(5,6))"),
        {"symbolic_fraction_in_denominator": r"same(r'\frac{1}{\frac{x}{2}}',2/x)",
         "plain_fraction": r"same(r'\frac{3}{5}',Rational(3,5))"},
    ),
    22456: (
        ("codegen/ast.py",
         """from sympy.codegen.ast import String, QuotedString
s = String('alpha')""",
         "s.func(*s.args) == s",
         "String('beta').func(*String('beta').args) == String('beta')"),
        {"subclass_round_trip": "QuotedString('a b').func(*QuotedString('a b').args) == QuotedString('a b')",
         "preserve_text": "String('alpha').text == 'alpha' and String('beta') != String('alpha')"},
    ),
}

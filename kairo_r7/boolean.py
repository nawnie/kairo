"""Small supplied Boolean basis; synthesize minimal tree expressions by semantics."""
from functools import lru_cache
from itertools import product

VARIABLES = {'s': 240, 'a': 204, 'c': 170}
LEAVES = ((0, ('const', 0)), (255, ('const', 1))) + tuple((v, ('var', k)) for k, v in VARIABLES.items())


def evaluate(expr, bindings):
    op = expr[0]
    if op == 'var':
        return bindings[expr[1]]
    if op == 'arg':
        return bindings[expr[1]]
    if op == 'const':
        return expr[1]
    if op == 'not':
        return 1 - evaluate(expr[1], bindings)
    a, b = evaluate(expr[1], bindings), evaluate(expr[2], bindings)
    if op == 'and': return a & b
    if op == 'or': return a | b
    if op == 'xor': return a ^ b
    raise ValueError(op)


def signature(expr):
    return sum(evaluate(expr, {'s': s, 'a': a, 'c': c}) << (4*s + 2*a + c)
               for s, a, c in product((0, 1), repeat=3))


@lru_cache(maxsize=1)
def catalog():
    best = {sig: (0, expr) for sig, expr in LEAVES}
    by_cost = {0: sorted(best)}
    for cost in range(1, 16):
        pending = {}
        def add(sig, expr):
            if sig in best and best[sig][0] < cost:
                return
            if sig not in pending or repr(expr) < repr(pending[sig]):
                pending[sig] = expr
        for sig in by_cost.get(cost - 1, ()):
            add(sig ^ 255, ('not', best[sig][1]))
        for left_cost in range(cost):
            right_cost = cost - 1 - left_cost
            for left in by_cost.get(left_cost, ()):
                for right in by_cost.get(right_cost, ()):
                    if left > right:
                        continue
                    le, re = best[left][1], best[right][1]
                    for op, sig in (('and', left & right), ('or', left | right), ('xor', left ^ right)):
                        add(sig, (op, le, re))
        by_cost[cost] = sorted(pending)
        for sig, expr in pending.items():
            best[sig] = (cost, expr)
        if len(best) == 256:
            return best
    raise AssertionError('Boolean enumeration did not close all 256 functions')


def output_signature(mask):
    return sum(((mask >> (2*s+a)) & 1) << (4*s+2*a+c)
               for s, a, c in product((0, 1), repeat=3))


def abstract(expr):
    """Replace variable identities with shared formal parameters in traversal order."""
    variables = []
    def visit(node):
        if node[0] == 'var':
            if node[1] not in variables:
                variables.append(node[1])
            return ('arg', variables.index(node[1]))
        if node[0] == 'const':
            return node
        return (node[0], *(visit(child) for child in node[1:]))
    return visit(expr), len(variables)


def instantiate(template, arguments):
    if template[0] == 'arg':
        return arguments[template[1]]
    if template[0] == 'const':
        return tuple(template)
    return (template[0], *(instantiate(child, arguments) for child in template[1:]))


def transfer_costs(library):
    # This is a search-description prior. A macro call does not magically reduce
    # the cost of executing its underlying Boolean gates or of certification.
    costs = {sig: cost for sig, (cost, _) in catalog().items()}
    provenance = {}
    atoms = tuple(expr for _, expr in LEAVES) + tuple(('not', ('var', v)) for v in VARIABLES)
    atom_cost = lambda e: int(e[0] == 'not')
    for macro in library.get('macros', []):
        for args in product(atoms, repeat=macro['arity']):
            expr = instantiate(macro['template'], args)
            sig = signature(expr)
            cost = 1 + sum(atom_cost(arg) for arg in args)
            if cost < costs[sig]:
                costs[sig] = cost
                provenance[sig] = {'macro': macro['id'], 'arguments': args, 'expanded_expression': expr}
    return costs, provenance

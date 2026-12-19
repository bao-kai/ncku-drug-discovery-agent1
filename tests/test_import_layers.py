"""Import direction of the Agent 1 evidence stage, from parsed source: no cycle, no upward edge, no script as library.

Counts every import, including function-local and TYPE_CHECKING ones: a deferred import still closes a runtime cycle.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULES = {p.stem: p for p in ROOT.glob('*.py')}
# Bottom -> top. A module may import evidence modules only from strictly lower layers.
LAYERS = [
    ['evidence_models'],
    ['evidence_selection', 'evidence_packet', 'organizer_wire'],
    ['execution_coverage', 'automatic_followup', 'filter_assessment'],
    ['local_material'],
    ['evidence_preparation'],
    ['evidence_organizer'],
    ['evidence_verification'],
    ['execution_organization'],
]
LEAF_UTILITIES = ['evidence_models', 'run_records', 'strict_json']  # import no repository module
SCRIPTS = {'agent', 'run_nim_evidence'}  # entry points: never imported by a library module


def imports(name):
    """(imported repo module, is function-local) for every import statement in the module."""
    tree = ast.parse(MODULES[name].read_text(encoding='utf-8'))
    top = {id(n) for n in tree.body}
    found = []
    for node in ast.walk(tree):
        targets = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                   [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else [])
        for target in targets:
            module = target.split('.')[0]
            if module in MODULES and module != name:
                found.append((module, id(node) not in top))
    return found


def graph():
    return {name: {m for m, _ in imports(name)} for name in MODULES}


def test_repository_import_graph_has_no_cycle():
    edges, state, cycles = graph(), {}, []

    def visit(node, path):
        state[node] = 'open'
        for nxt in sorted(edges[node]):
            if state.get(nxt) == 'open':
                cycles.append(path[path.index(nxt):] + [nxt])
            elif nxt not in state:
                visit(nxt, path + [nxt])
        state[node] = 'done'

    for name in sorted(edges):
        if name not in state:
            visit(name, [name])
    assert cycles == []


def test_evidence_modules_import_only_lower_layers_at_module_level():
    layer = {name: i for i, names in enumerate(LAYERS) for name in names}
    assert set(layer) <= set(MODULES)
    upward = [(name, m) for name in layer for m, _ in imports(name) if m in layer and layer[m] >= layer[name]]
    deferred = [(name, m) for name in layer for m, local in imports(name) if local]
    assert upward == [] and deferred == []


def test_leaf_utilities_and_scripts_keep_their_place():
    assert {name: sorted(graph()[name]) for name in LEAF_UTILITIES} == {name: [] for name in LEAF_UTILITIES}
    assert sorted((name, m) for name, ms in graph().items() for m in ms if m in SCRIPTS) == []

"""Import direction of the Agent 1 evidence stage, from parsed source: no cycle, no upward edge, no script as library.

Scope: root `*.py` + every root package (dir with `__init__.py`, e.g. `tools/`), modules named by dotted path.
Edges: `import`/`from` (absolute, relative, self), literal `importlib.import_module("m")` / `__import__("m")`.
Function-local imports count for cycles: a deferred import still closes a runtime cycle.
`if TYPE_CHECKING:` imports never execute -> excluded from the runtime-cycle check, still counted for layers and leaves.
Module-scope conditional / try imports run at import time -> module-level, not deferred.
Not seen: non-literal dynamic imports, `sys.modules` tricks, imports from outside the scanned tree.
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Bottom -> top. A module may import evidence modules only from strictly lower layers.
LAYERS = [
    ['evidence_models'],
    ['evidence_selection', 'evidence_packet', 'organizer_wire'],
    ['execution_coverage', 'automatic_followup', 'filter_assessment', 'research_classification'],
    ['local_material', 'research_comparison'],
    ['evidence_preparation'],
    ['evidence_organizer'],
    ['evidence_verification'],
    ['execution_organization'],
]
LEAF_UTILITIES = ['evidence_models', 'run_records', 'strict_json']  # import no repository module
SCRIPTS = {'agent', 'run_nim_evidence'}  # entry points: never imported by a library module
# Stage-artifact contract (load/save/version gate): below every stage that writes or reads artifacts.
ARTIFACT_CONTRACT = 'stage_artifacts'


def collect(root):
    """{dotted module name: path} for root modules and root packages (recursive); `pkg/__init__.py` -> `pkg`."""
    modules = {p.stem: p for p in root.glob('*.py')}
    for init in root.glob('*/__init__.py'):
        for p in init.parent.rglob('*.py'):
            parts = p.relative_to(root).with_suffix('').parts
            modules['.'.join(parts[:-1] if parts[-1] == '__init__' else parts)] = p
    return modules


def _package(modules, name):
    return name if modules[name].name == '__init__.py' else name.rpartition('.')[0]


def _absolute(modules, name, target, level):
    """Absolute dotted name of `target` imported `level` dots up from module `name`; None if it leaves the tree."""
    if not level:
        return target
    base = _package(modules, name).split('.') if _package(modules, name) else []
    if level - 1 > len(base):
        return None
    base = base[:len(base) - (level - 1)]
    return '.'.join(base + ([target] if target else [])) or None


def _resolve(modules, name, dotted):
    """Repository modules executed by importing `dotted` from `name`: longest known prefix + its parent packages.

    Parent `__init__` runs on a submodule import -> edge, except for the importer's own packages (already executing).
    """
    parts = dotted.split('.')
    for n in range(len(parts), 0, -1):
        target = '.'.join(parts[:n])
        if target in modules:
            parents = ['.'.join(parts[:k]) for k in range(1, n)]
            return [p for p in parents if p in modules and not (name == p or name.startswith(p + '.'))] + [target]
    return []


def _dynamic_target(node):
    """Literal module name of `importlib.import_module("m")`, `import_module("m")` or `__import__("m")`."""
    func = node.func
    called = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
    if called in ('import_module', '__import__') and node.args:
        arg = node.args[0]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            return arg.value
    return None


def _is_type_checking(test):
    return (isinstance(test, ast.Name) and test.id == 'TYPE_CHECKING') or (
        isinstance(test, ast.Attribute) and test.attr == 'TYPE_CHECKING')


def imports(modules, name):
    """(imported repo module, function-local, TYPE_CHECKING-only) for every import in module `name`."""
    found = []

    def add(dotted, local, typed):
        found.extend((m, local, typed) for m in _resolve(modules, name, dotted) if dotted)

    def visit(node, local, typed):
        if isinstance(node, ast.Import):
            for a in node.names:
                add(a.name, local, typed)
        elif isinstance(node, ast.ImportFrom):
            base = _absolute(modules, name, node.module, node.level)
            for a in node.names if base else []:
                sub = f'{base}.{a.name}'
                add(sub if sub in modules else base, local, typed)
        elif isinstance(node, ast.Call) and (target := _dynamic_target(node)):
            level = len(target) - len(target.lstrip('.'))
            add(_absolute(modules, name, target[level:], level) or '', local, typed)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            local = True
        if isinstance(node, ast.If) and _is_type_checking(node.test):
            for child in node.body:
                visit(child, local, True)
            for child in node.orelse:
                visit(child, local, typed)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, local, typed)

    visit(ast.parse(modules[name].read_text(encoding='utf-8')), False, False)
    return found


def graph(modules, runtime=False):
    """Import edges; `runtime` drops TYPE_CHECKING-only imports."""
    return {name: {m for m, _, typed in imports(modules, name) if not (runtime and typed)} for name in modules}


def cycles(edges):
    state, found = {}, []

    def visit(node, path):
        state[node] = 'open'
        for nxt in sorted(edges[node]):
            if state.get(nxt) == 'open':
                found.append(path[path.index(nxt):] + [nxt])
            elif nxt not in state:
                visit(nxt, path + [nxt])
        state[node] = 'done'

    for name in sorted(edges):
        if name not in state:
            visit(name, [name])
    return found


MODULES = collect(ROOT)


def test_repository_import_graph_has_no_runtime_cycle():
    assert 'tools.chembl_tools' in MODULES
    assert cycles(graph(MODULES, runtime=True)) == []


def test_evidence_modules_import_only_lower_layers_at_module_level():
    layer = {name: i for i, names in enumerate(LAYERS) for name in names}
    assert set(layer) <= set(MODULES)
    upward = [(name, m) for name in layer for m, _, _ in imports(MODULES, name) if m in layer and layer[m] >= layer[name]]
    deferred = [(name, m) for name in layer for m, local, _ in imports(MODULES, name) if local]
    assert upward == [] and deferred == []


def test_leaf_utilities_and_scripts_keep_their_place():
    edges = graph(MODULES)
    assert {name: sorted(edges[name]) for name in LEAF_UTILITIES} == {name: [] for name in LEAF_UTILITIES}
    assert sorted((name, m) for name, ms in edges.items() for m in ms if m in SCRIPTS) == []


def test_stage_artifacts_imports_only_leaf_utilities():
    edges = graph(MODULES)
    assert set(edges[ARTIFACT_CONTRACT]) <= set(LEAF_UTILITIES)
    assert {name for name, ms in edges.items() if ARTIFACT_CONTRACT in ms} >= {
        'plan_execution', 'execution_organization', 'agent1_workflow', 'agent2_material', 'agent2_workflow'}


# Synthetic trees: each case is a detection the collector once missed.

def _tree(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding='utf-8')
    return collect(root)


def _runtime_cycles(root, files):
    return cycles(graph(_tree(root, files), runtime=True))


def test_package_back_edge_closes_a_cycle(tmp_path):
    found = _runtime_cycles(tmp_path, {
        'agent.py': 'from tools import X\n',
        'tools/__init__.py': 'from tools.a import X\n',
        'tools/a.py': 'import agent\nX = 1\n',
    })
    assert found == [['agent', 'tools', 'tools.a', 'agent']]


def test_relative_imports_resolve(tmp_path):
    found = _runtime_cycles(tmp_path, {
        'pkg/__init__.py': '',
        'pkg/b.py': 'from . import c\n',
        'pkg/c.py': 'from .b import f\n',
    })
    assert found == [['pkg.b', 'pkg.c', 'pkg.b']]


def test_self_import_is_a_cycle(tmp_path):
    assert _runtime_cycles(tmp_path, {'x.py': 'import x\n'}) == [['x', 'x']]


def test_literal_dynamic_imports_are_edges(tmp_path):
    found = _runtime_cycles(tmp_path, {
        'a.py': 'import importlib\ndef f():\n    return importlib.import_module("b")\n',
        'b.py': 'M = __import__("a")\n',
    })
    assert found == [['a', 'b', 'a']]


def test_module_scope_conditional_imports_are_module_level_and_type_checking_is_not_runtime(tmp_path):
    modules = _tree(tmp_path, {
        'a.py': ('from typing import TYPE_CHECKING\nimport os\n'
                 'if os.environ.get("X"):\n    import b\n'
                 'try:\n    import c\nexcept ImportError:\n    c = None\n'
                 'if TYPE_CHECKING:\n    import d\n'
                 'def f():\n    import e\n'),
        'b.py': '', 'c.py': '', 'e.py': '',
        'd.py': 'import a\n',
    })
    assert sorted(imports(modules, 'a')) == [
        ('b', False, False), ('c', False, False), ('d', False, True), ('e', True, False)]
    assert cycles(graph(modules, runtime=True)) == []
    assert cycles(graph(modules)) == [['a', 'd', 'a']]

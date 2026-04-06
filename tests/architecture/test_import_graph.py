"""Import guard: lib imports itself at module top, without cycles; core stays below studio."""
import ast
import unittest
from graphlib import CycleError, TopologicalSorter

from tests.support import ROOT


def modules():
    return {'.'.join(p.relative_to(ROOT).with_suffix('').parts).removesuffix('.__init__'): p
            for p in (ROOT / 'lib').rglob('*.py')}


def imported(node, known):
    """Modules an import statement loads: the named ones and every package __init__ above them."""
    if isinstance(node, ast.Import):
        names = [a.name for a in node.names]
    else:
        names = [f'{node.module}.{a.name}' if f'{node.module}.{a.name}' in known else node.module or '' for a in node.names]
    return {'.'.join(parts[:i]) for name in names if (parts := name.split('.'))[0] == 'lib'
            for i in range(1, len(parts) + 1)} & known.keys()


class ImportGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = modules()
        cls.trees = {name: ast.parse(path.read_text(encoding='utf-8')) for name, path in cls.modules.items()}

    def imports(self, name, nodes):
        above = {name} | {name[:i] for i, c in enumerate(name) if c == '.'}  # a module's own packages load before it
        return set().union(*(imported(n, self.modules) for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom)))) - above

    def test_no_import_cycle(self):
        graph = {name: self.imports(name, ast.walk(tree)) for name, tree in self.trees.items()}
        try:
            TopologicalSorter(graph).prepare()
        except CycleError as exc:
            self.fail('import cycle: ' + ' -> '.join(exc.args[1]))

    def test_lib_modules_are_imported_at_module_top(self):
        delayed = [f'{name}:{n.lineno}' for name, tree in self.trees.items()
                   for f in ast.walk(tree) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))
                   for n in ast.walk(f) if self.imports(name, [n])]
        self.assertEqual(delayed, [])

    def test_core_does_not_import_studio(self):
        upward = [f'{name} -> {target}' for name, tree in self.trees.items() if name.startswith('lib.core')
                  for target in self.imports(name, ast.walk(tree)) if target.startswith('lib.studio')]
        self.assertEqual(upward, [])

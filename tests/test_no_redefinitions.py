"""A function or class defined twice in one scope: the later silently replaces the earlier for every caller (plan_lint
had two _stems, the beat matcher's 6-letter stems never used). Ruff's F811 misses it once the first is referenced."""
import ast
import collections
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


class RedefinitionTests(unittest.TestCase):
    def test_no_scope_defines_a_name_twice(self):
        found = []
        for path in [*(ROOT / 'lib').rglob('*.py'), ROOT / 'cli.py']:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef))]:
                names = collections.Counter(n.name for n in scope.body
                                            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
                found += [f'{path.relative_to(ROOT)}: {name}' for name, count in names.items() if count > 1]
        self.assertEqual(found, [])


if __name__ == '__main__':
    unittest.main()

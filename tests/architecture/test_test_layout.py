"""Test layout guard: domain directories, no bootstrap boilerplate, rule-based names."""
import ast
import re
import unittest

from tests.support import ROOT

TESTS = ROOT / 'tests'
TOP_DOMAINS = {'core', 'llm', 'prompting', 'animation', 'audio', 'contracts', 'architecture', 'e2e'}
FORBIDDEN_NAMES = (
    re.compile(r'_fixes'),
    re.compile(r'(^|_)run\d*(_|\.py$)'),
    re.compile(r'(^|_)review\d+(_|\.py$)'),
)


def layout_problem(path):
    parts = path.relative_to(TESTS).parts
    if len(parts) == 2 and parts[0] in TOP_DOMAINS:
        return None
    if len(parts) == 3 and parts[0] == 'studio':
        return None
    return f'{path.relative_to(ROOT)} is not under an allowed domain directory'


def sys_path_mutation(tree):
    sys_names = {'sys'}
    path_names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == 'sys':
                    sys_names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module == 'sys':
            for alias in node.names:
                if alias.name == 'path':
                    path_names.add(alias.asname or alias.name)

    def is_path(node):
        if isinstance(node, ast.Attribute) and node.attr == 'path':
            return isinstance(node.value, ast.Name) and node.value.id in sys_names
        return isinstance(node, ast.Name) and node.id in path_names

    def target_mutates(node):
        if isinstance(node, (ast.Tuple, ast.List)):
            return any(target_mutates(elt) for elt in node.elts)
        if isinstance(node, ast.Starred):
            return target_mutates(node.value)
        if isinstance(node, ast.Subscript):
            return is_path(node.value)
        return is_path(node)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if (isinstance(func, ast.Attribute) and func.attr in {'insert', 'append', 'extend'}
                    and is_path(func.value)):
                return node.lineno
        if isinstance(node, ast.Assign) and any(target_mutates(t) for t in node.targets):
            return node.lineno
        if isinstance(node, ast.AnnAssign) and node.value is not None and target_mutates(node.target):
            return node.lineno
        if isinstance(node, ast.AugAssign) and target_mutates(node.target):
            return node.lineno
    return None


def main_block(tree):
    for node in ast.walk(tree):
        if not isinstance(node, ast.If) or not isinstance(node.test, ast.Compare):
            continue
        test = node.test
        if len(test.ops) != 1 or not isinstance(test.ops[0], ast.Eq):
            continue
        left, right = test.left, test.comparators[0]
        name_left = isinstance(left, ast.Name) and left.id == '__name__'
        name_right = isinstance(right, ast.Name) and right.id == '__name__'
        main_left = isinstance(left, ast.Constant) and left.value == '__main__'
        main_right = isinstance(right, ast.Constant) and right.value == '__main__'
        if (name_left and main_right) or (name_right and main_left):
            return node.lineno
    return None


class LayoutGuardTests(unittest.TestCase):
    def test_every_test_file_lives_in_an_allowed_domain_directory(self):
        problems = [problem for path in sorted(TESTS.rglob('test_*.py'))
                    if (problem := layout_problem(path))]
        self.assertEqual(problems, [])

    def test_no_test_file_mutates_sys_path_or_has_a_main_block(self):
        problems = []
        for path in sorted(TESTS.rglob('test_*.py')):
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            line = sys_path_mutation(tree)
            if line is not None:
                problems.append(f'{path.relative_to(ROOT)}:{line} mutates sys.path')
            line = main_block(tree)
            if line is not None:
                problems.append(f'{path.relative_to(ROOT)}:{line} has an if __name__ block')
        self.assertEqual(problems, [])

    def test_no_test_filename_uses_incident_or_run_review_naming(self):
        problems = []
        for path in sorted(TESTS.rglob('test_*.py')):
            for pattern in FORBIDDEN_NAMES:
                if pattern.search(path.name):
                    problems.append(f'{path.relative_to(ROOT)} matches {pattern.pattern}')
                    break
        self.assertEqual(problems, [])

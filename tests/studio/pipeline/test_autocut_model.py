"""Autocut model behavior."""
import types as pytypes
import unittest
from unittest import mock


class AutocutJudgeTests(unittest.TestCase):
    def test_model_flag_selects_the_judge(self):
        from lib.commands import animation
        args = pytypes.SimpleNamespace(style='s', llm='gemini', model='judge-x', json='j', clips_dir='c',
                                       out_dir='o', min_fidelity=3, edge_trim=0)
        with mock.patch.object(animation, 'load_project', return_value=(mock.Mock(), None, None)), \
                mock.patch.object(animation, '_make_vision_llm') as make, \
                mock.patch.object(animation, 'run_autocut'):
            animation.cmd_autocut(args)
        self.assertEqual(make.call_args.kwargs['model'], 'judge-x')

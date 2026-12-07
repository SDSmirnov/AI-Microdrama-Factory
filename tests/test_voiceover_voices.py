"""voiceover reads each character's ref voice, as animation does."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.commands.audio import cmd_voiceover
from lib.core.utils import DEFAULT_OUTPUT_DIR, DEFAULT_REF_DIR


class VoiceoverScriptTests(unittest.TestCase):
    def test_the_speakers_ref_voice_joins_the_tone(self):
        cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as d:
            os.chdir(d)
            try:
                (refs := Path(DEFAULT_REF_DIR)).mkdir(parents=True)
                (refs / 'ruslan.json').write_text(json.dumps(
                    {'name': 'Ruslan', 'type': 'Character', 'voice': 'male, ~45, deep [baritone]'}), encoding='utf-8')
                (out := Path(DEFAULT_OUTPUT_DIR)).mkdir(parents=True)
                panels = [{'panel_index': i, 'voiceover': 'Поздно.',
                           'voiceover_settings': {'gender': 'male', 'actor': who, 'tone': tone}}
                          for i, who, tone in ((1, 'Ruslan', 'tired'), (2, 'Nobody', 'tired'), (3, 'Nobody', ''))]
                (out / 'animation_metadata.json').write_text(
                    json.dumps({'scenes': [{'scene_id': 1, 'panels': panels}]}), encoding='utf-8')
                cmd_voiceover(SimpleNamespace(out_dir='vo', output='voiceover.sh'))
                script = Path('voiceover.sh').read_text(encoding='utf-8')
            finally:
                os.chdir(cwd)
        self.assertIn("'male [tone tired, male, ~45, deep [baritone]: Поздно.'", script)
        self.assertIn("'male [tone tired]: Поздно.'", script)
        self.assertIn("'male [tone neutral]: Поздно.'", script)


if __name__ == '__main__':
    unittest.main()

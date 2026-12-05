"""AI_PANEL_PROMPT=lean: the style minus what a single panel does not use or what contradicts its blocking."""
import unittest

from lib.studio.artist.panels import lean_preamble

PREAMBLE = """# Visual Style Template
## Format Specification
FORMAT: Single 2K portrait grid (9 panel-pairs), 9:16
RESOLUTION: 2K — 2048 × 3640 px master frame
## Rendering Style
STYLE: Photorealistic Cinematic.
CAMERA: Sony VENICE 2
LENS: Zeiss Supreme Prime set — 35mm, 50mm, 85mm
## Camera Grammar (9:16 Vertical)
EYELINE — placed at 40–45% of frame height.
## Composition Rules
1. Rule of thirds.
## Real-world anchor
- **Analog**: Present-day Moscow.
- **Evidence**: «— Как тебе ночная Москва?»
## Screenplay instructions
- When in Maybach, Viktor sits right to driver
## Composition Style
cinematic_fpov
## Protagonist
- Name: Alisa
"""


class LeanPreambleTests(unittest.TestCase):
    def test_drops_what_a_single_panel_overrides(self):
        lean = lean_preamble(PREAMBLE, blocked=False)
        for gone in ('FORMAT:', 'RESOLUTION:', 'Evidence', 'Viktor', 'cinematic_fpov', 'Protagonist'):
            self.assertNotIn(gone, lean)
        for kept in ('STYLE: Photorealistic', 'Present-day Moscow', 'CAMERA: Sony', 'LENS: Zeiss', 'EYELINE'):
            self.assertIn(kept, lean)

    def test_a_blocked_panel_also_drops_camera_lens_and_composition(self):
        lean = lean_preamble(PREAMBLE, blocked=True)
        for gone in ('CAMERA: Sony', 'LENS: Zeiss', 'EYELINE', 'Rule of thirds'):
            self.assertNotIn(gone, lean)
        self.assertIn('STYLE: Photorealistic', lean)


if __name__ == '__main__':
    unittest.main()

"""Item 8a: the scene's landmark list in every clip prompt of the scene.

From already-stored anchor JSONs only. No compass line (one view's compass
contradicted clips shot from another) and no other panels' placements (they
contradicted the clip's own); the panel's own Disposition stays. No anchor
JSON -> omitted, one log line.
"""
import logging
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib.animation.prompt_builder import RefBite, build_spatial_map, \
    build_video_prompt

AXES = ("Normalized [0,1]. X: 0=image-left (West), 1=image-right (East). "
        "Y: 0=entrance/south (village side), 1=far/north (seaward embrasure). "
        "View-Primary (camera faces North/primary): lateral=X, depth=Y. "
        "View-To-Entrance/View-Opposite (camera at north embrasure facing "
        "South): x_mirrored=1-x (LEFT/RIGHT SWAP), depth reversed.")

ANCHOR_JSON = {
    "name": "Observation-Post-View-Primary",
    "anchor_points": {
        "axes": AXES,
        "objects": [
            {"id": "plywood-dirt-floor", "label": "floor"},
            {"id": "seaward-embrasure-lip", "label": "lip"},
            {"id": "east-sandbag-stack", "label": "stack"},
        ],
    },
}
SIBLING_JSON = dict(ANCHOR_JSON)  # populated variant of the same location


class _StubCatalog:
    """Duck-typed _RefCatalog: .info (slug -> json) + .lookup(slug)."""

    def __init__(self, info):
        self.info = info

    def lookup(self, slug):
        key = slug.lower()
        return self.info.get(key), None


def _scene(refs, dispositions):
    return {"scene_id": 1, "panels": [
        {"panel_index": i + 1, "location_references": [refs[i]],
         "visual_disposition": dispositions[i],
         "state": {"actors": []}}
        for i in range(len(refs))
    ]}


class SpatialMapTests(unittest.TestCase):
    def setUp(self):
        self.catalog = _StubCatalog({
            "observation-post-view-primary": ANCHOR_JSON,
            "observation-post-view-opposite": {"name": "x"},  # empty variant
        })

    def test_map_is_landmarks_only(self):
        scene = _scene(
            ["Observation-Post-View-Opposite", "Observation-Post-View-Primary"],
            ["Lin stands at [seaward-embrasure-lip].", "Hu stands beside [east-sandbag-stack]."])
        text = build_spatial_map(scene, self.catalog)
        self.assertEqual(len(text.splitlines()), 1)
        self.assertNotIn("GEOMETRY", text)
        self.assertNotIn("x_mirrored", text)
        self.assertNotIn("stands", text)

    def test_landmarks_from_anchor_points_objects(self):
        scene = _scene(["Observation-Post-View-Primary"], [""])
        text = build_spatial_map(scene, self.catalog)
        landmarks = [l for l in text.splitlines() if "Landmarks" in l][0]
        for anchor in ("plywood-dirt-floor", "seaward-embrasure-lip",
                       "east-sandbag-stack"):
            self.assertIn(f"[{anchor}]", landmarks)

    def test_populated_sibling_used_when_variant_json_empty(self):
        scene = _scene(["Observation-Post-View-Opposite"], [""])
        text = build_spatial_map(scene, self.catalog)
        self.assertIn("[plywood-dirt-floor]", text)  # landmarks found anyway

    def test_no_anchor_json_omitted_with_log(self):
        catalog = _StubCatalog({"hall-view-primary": {"name": "Hall"}})
        scene = _scene(["Hall-View-Primary"], [""])
        with self.assertLogs(level=logging.INFO) as logs:
            text = build_spatial_map(scene, catalog)
        self.assertEqual(text, "")
        self.assertTrue(any("anchor" in o.lower() for o in logs.output))

    def test_map_is_first_line_of_spatial_blocking(self):
        scene = _scene(["Observation-Post-View-Primary"], [""])
        smap = build_spatial_map(scene, self.catalog)
        panel = _scene(["Observation-Post-View-Primary"], [""])[
            "panels"][0]
        panel["visual_start"] = "[SCALE] MS 35mm eye-level cam@[wall]"
        refs = [RefBite("<IMAGE_0>", None, "first_frame", "f", ""),
                RefBite("<IMAGE_1>", None, "location",
                        "Observation-Post-View-Primary", "a post")]
        prompt = build_video_prompt(panel, refs, [], 4, spatial_map=smap)
        block = prompt.split("SPATIAL BLOCKING:")[1].split("OPTICS:")[0]
        first = block.strip().splitlines()[0]
        self.assertTrue(first.startswith("Landmarks"))  # map pasted verbatim, first line
        self.assertIn("[SCALE] MS 35mm", block)  # panel's own lines follow

    def test_panel_disposition_kept_once(self):
        dispo = "Lin stands at [seaward-embrasure-lip] on [plywood-dirt-floor]."
        scene = _scene(["Observation-Post-View-Primary"], [dispo])
        smap = build_spatial_map(scene, self.catalog)
        panel = scene["panels"][0]
        panel["visual_start"] = "[SCALE] MS 35mm eye-level cam@[wall]"
        refs = [RefBite("<IMAGE_0>", None, "first_frame", "f", "")]
        prompt = build_video_prompt(panel, refs, [], 4, spatial_map=smap)
        self.assertEqual(prompt.count(dispo), 1)
        self.assertIn(f"Disposition: {dispo}", prompt)

    def test_panel_disposition_kept_when_map_does_not_cover_it(self):
        scene = _scene(["Observation-Post-View-Primary"], [""])
        smap = build_spatial_map(scene, self.catalog)
        panel = scene["panels"][0]
        panel["visual_disposition"] = "Hu stands beside [east-sandbag-stack]."
        panel["visual_start"] = "[SCALE] MS 35mm eye-level cam@[wall]"
        refs = [RefBite("<IMAGE_0>", None, "first_frame", "f", "")]
        prompt = build_video_prompt(panel, refs, [], 4, spatial_map=smap)
        self.assertIn("Disposition: Hu stands beside [east-sandbag-stack].",
                      prompt)

    def test_empty_map_keeps_spatial_blocking_unchanged(self):
        panel = {"panel_index": 1, "location_references": [],
                 "visual_disposition": "",
                 "visual_start": "[SCALE] MS 35mm eye-level cam@[wall]",
                 "state": {"actors": []}}
        refs = [RefBite("<IMAGE_0>", None, "first_frame", "f", "")]
        prompt = build_video_prompt(panel, refs, [], 4, spatial_map="")
        self.assertNotIn("Landmarks", prompt)


if __name__ == "__main__":
    unittest.main()

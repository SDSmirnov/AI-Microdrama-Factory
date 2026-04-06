"""Render, QA, and edit consume the same resolved refs (variants + composite insets)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PIL import Image


from lib.core.project import Project
from lib.core.utils import safe_name
from lib.studio.artist.panels import _build_ref_contents
from lib.studio.qa import critic, editor
from lib.studio.artist.render_utils import _ref_label, resolved_label, unrendered_views
from lib.studio.geometry.views import view_refs
from lib.studio.refs.ref_resolver import ResolvedRef
from lib.studio.refs.variations import file_sha256, parse_variation, variant_paths


def make_image(path, size, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def add_ref(project, name, kind, size=(4, 4), color="red", desc="wide view"):
    slug = safe_name(name)
    project.ref_dir.mkdir(parents=True, exist_ok=True)
    info = {"name": name, "type": kind, "visual_desc": desc, "video_visual_desc": desc}
    (project.ref_dir / f"{slug}.json").write_text(json.dumps(info), encoding="utf-8")
    png = make_image(project.ref_dir / f"{slug}.png", size, color)
    project.character_info[name] = info
    project.character_images[name] = str(png)
    return png


def write_variant(project, base_ref, base_png, key, size=(8, 8), color="blue"):
    spec = parse_variation(key)
    png_path, json_path = variant_paths(project.ref_dir, base_ref, spec)
    make_image(png_path, size, color)
    sidecar = {
        "base_ref": base_ref,
        "variation": spec.key,
        "axes": spec.axes,
        "base_sha256": file_sha256(base_png),
        "image_sha256": file_sha256(png_path),
        "qa": {"status": "passed", "summary": "ok"},
    }
    json_path.write_text(json.dumps(sidecar), encoding="utf-8")
    return png_path


class RenderResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.project = Project(output_dir=root / "out", ref_dir=root / "ref_thriller",
                               panels_dir=root / "panels")
        self.project.character_info = {}
        self.project.character_images = {}
        self.base_png = add_ref(self.project, "Stadium-View-Primary", "Outdoor")
        self.variant_png = write_variant(self.project, "Stadium-View-Primary", self.base_png,
                                         "winter+morning+crowd")
        self.panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                      "location_variations": {"Stadium-View-Primary": "winter+morning+crowd"}}

    def test_panel_render_uses_variant_png_and_variation_label(self):
        contents, opened = _build_ref_contents(self.panel, self.project)
        self.addCleanup(lambda: [img.close() for img in opened])
        images = [c for c in contents if isinstance(c, Image.Image)]
        labels = [c for c in contents if isinstance(c, str) and c.startswith("↑")]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0].size, (8, 8))  # variant, not the 4x4 base
        self.assertIn("VARIATION", labels[0])
        self.assertIn("winter", labels[0])
        self.assertIn("Stadium-View-Primary", labels[0])

    def test_composite_panel_passes_inset_ref_with_inset_label(self):
        add_ref(self.project, "CCTV-Feed", "Room", size=(6, 6), color="green")
        panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                 "composite": {"kind": "screen", "mode": "screen", "inner_ref": "CCTV-Feed"}}
        contents, opened = _build_ref_contents(panel, self.project)
        self.addCleanup(lambda: [img.close() for img in opened])
        images = [c for c in contents if isinstance(c, Image.Image)]
        labels = [c for c in contents if isinstance(c, str) and c.startswith("↑")]
        self.assertEqual(sorted(img.size for img in images), [(4, 4), (6, 6)])
        self.assertTrue(any("INSET REFERENCE" in label and "CCTV-Feed" in label for label in labels))

    def test_scene_grid_render_uses_variant_png_and_variation_label(self):
        from io import BytesIO
        from lib.studio.artist import grids

        self.project.output_dir.mkdir(parents=True, exist_ok=True)
        captured = {}

        class GridLLM:
            def make_image(self, prompt, refs=None, aspect_ratio=None, image_size=None):
                captured["refs"] = refs
                buf = BytesIO()
                Image.new("RGB", (8, 8), "white").save(buf, "PNG")
                return buf.getvalue()

            def analyze_image(self, image=None, prompt="", schema=None):
                return {"passed": True, "reason": ""}

        scene = {"scene_id": 1, "location": "Stadium",
                 "panels": [dict(self.panel, panel_index=i) for i in range(1, 5)]}
        config = {
            "format": {"panel_aspect_ratio": "9:16", "type": "grid"},
            "image_generation": {"image_size": "1K"},
            "slicing": {"enabled": False},
        }
        grids._render_single_grid(scene, 1, {}, config, self.project, GridLLM())
        images = [r for r in captured["refs"] if isinstance(r, Image.Image)]
        labels = [r for r in captured["refs"] if isinstance(r, str) and "VARIATION" in r]
        self.assertTrue(any(img.size == (8, 8) for img in images))
        self.assertTrue(labels)
        self.assertIn("winter", labels[0])


class LabelTests(unittest.TestCase):
    def test_variation_label_differs_from_base_and_inset_is_distinct(self):
        base = _ref_label("Stadium-View-Primary", "Outdoor", "desc")
        variant = _ref_label("Stadium-View-Primary", "Outdoor", "desc",
                             variation="winter+crowd", variation_axes={"season": "winter", "density": "crowd"})
        inset = resolved_label(ResolvedRef("CCTV-Feed", "inset", Path("x.png"), inset=True, composite_kind="screen"), "desc")
        self.assertIn("SCENE ENVIRONMENT", base)
        self.assertIn("VARIATION", variant)
        self.assertIn("winter", variant)
        self.assertNotEqual(base, variant)
        self.assertIn("INSET REFERENCE", inset)

    def test_fallback_note_is_visible_in_label(self):
        label = _ref_label("Stadium-View-Primary", "Outdoor", "desc",
                           fallback_variation="winter+crowd")
        self.assertIn("winter+crowd", label)
        self.assertIn("missing", label.lower())


class QaResolutionTests(unittest.TestCase):
    def test_qa_receives_variant_image_and_variation_annotation(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            project = Project(output_dir=root / "out", ref_dir=root / "ref_thriller",
                              panels_dir=root / "panels")
            project.character_info = {}
            project.character_images = {}
            base_png = add_ref(project, "Stadium-View-Primary", "Outdoor")
            write_variant(project, "Stadium-View-Primary", base_png, "winter+morning+crowd")
            panel = {"panel_index": 1, "visual_start": "v", "location_references": ["Stadium-View-Primary"],
                     "location_variations": {"Stadium-View-Primary": "winter+morning+crowd"}}
            scene = {"scene_id": 1, "panels": [panel]}
            catalog = critic.load_ref_catalog(project.ref_dir)
            captured = {}

            class Judge:
                def analyze_image(self, image=None, prompt="", refs=None, schema=None):
                    captured["image"] = image
                    captured["prompt"] = prompt
                    return {"fidelity": 9, "character_consistency": 9, "composition_match": 9,
                            "dramatic_intensity": 9, "artifacts": [], "fix_action": "none",
                            "edit_instructions": [], "refinement_prompt": "", "reasoning": "ok"}

            with mock.patch.dict(os.environ, {"AI_BLOCKING": "off"}):
                critic.analyze_panel(llm=Judge(), panel_img=Image.new("RGB", (4, 4)),
                                     panel_meta=panel, scene_meta=scene, ref_catalog=catalog,
                                     scene_id=1, panel_id=1, threshold=8, project=project)
            images = [c for c in captured["image"] if isinstance(c, Image.Image)]
            annotations = [c for c in captured["image"] if isinstance(c, str) and "VARIANT" in c]
            self.assertTrue(any(img.size == (8, 8) for img in images))  # variant image shown to judge
            self.assertFalse(any(img.size == (4, 4) and img is not images[-1] for img in images[:1]))
            self.assertTrue(annotations)
            self.assertIn("winter", annotations[0])


class EditResolutionTests(unittest.TestCase):
    def test_refine_panel_uses_variant_ref_for_targeted_edit_and_regen_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            project = Project(output_dir=root / "out", ref_dir=root / "ref_thriller",
                              panels_dir=root / "panels", refined_dir=root / "refined")
            project.character_info = {}
            project.character_images = {}
            base_png = add_ref(project, "Stadium-View-Primary", "Outdoor")
            write_variant(project, "Stadium-View-Primary", base_png, "winter+morning+crowd")
            make_image(project.panels_dir / "001_01_static.png", (4, 4), "white")
            panel = {"panel_index": 1, "visual_start": "v", "references": [],
                     "location_references": ["Stadium-View-Primary"],
                     "location_variations": {"Stadium-View-Primary": "winter+morning+crowd"}}
            metadata = {"scenes": [{"scene_id": 1, "panels": [panel]}]}

            class EditLLM:
                def __init__(self):
                    self.refs = None

                def edit_image(self, src_img, prompt, refs=None, aspect_ratio=None, image_size=None):
                    self.refs = refs
                    return b"REFINED"

            llm = EditLLM()
            with mock.patch("lib.studio.qa.editor._panel_blocking_context", return_value=("", None, False)), \
                    mock.patch("lib.studio.qa.editor._panel_image_size", return_value="1K"):
                action = editor.refine_panel(
                    1, 1, "static", metadata, {"image_generation": {"aspect_ratio": "9:16"}}, llm,
                    {"1_1": {"fidelity": 6, "fix_action": "edit", "refinement_prompt": "fix it"}},
                    project=project, prompts={"imagery": ""})
            self.assertEqual(action, "edit")
            images = [r for r in llm.refs if isinstance(r, Image.Image)]
            labels = [r for r in llm.refs if isinstance(r, str) and "VARIATION" in r]
            self.assertTrue(any(img.size == (8, 8) for img in images))  # variant ref used
            self.assertTrue(labels)
            self.assertIn("winter", labels[0])


class AvailabilityTests(unittest.TestCase):
    def test_used_views_includes_composite_inner_ref(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "out"
            out.mkdir()
            (out / "animation_metadata.json").write_text(json.dumps({"scenes": [{
                "scene_id": 1, "panels": [{
                    "panel_index": 1, "location_references": ["Office-View-From-Entrance"],
                    "composite": {"kind": "screen", "mode": "screen", "inner_ref": "CCTV-Feed"},
                }]}]}), encoding="utf-8")
            project = SimpleNamespace(output_dir=out, ref_dir=Path(d) / "ref_thriller",
                                      character_info={}, character_images={})
            used = view_refs.used_views(project)
            self.assertIn(safe_name("Office-View-From-Entrance"), used)
            self.assertIn(safe_name("CCTV-Feed"), used)

    def test_unrendered_views_includes_composite_inner_ref_without_png(self):
        with tempfile.TemporaryDirectory():
            project = SimpleNamespace(
                character_info={"Office-View-From-Entrance": {}, "CCTV-Feed": {}},
                character_images={"Office-View-From-Entrance": "office.png"},
            )
            scenes = [{"scene_id": 1, "panels": [{
                "location_references": ["Office-View-From-Entrance"],
                "composite": {"kind": "screen", "mode": "screen", "inner_ref": "CCTV-Feed"},
            }]}]
            self.assertEqual(unrendered_views(scenes, project), ["CCTV-Feed"])



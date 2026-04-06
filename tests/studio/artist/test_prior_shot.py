"""Idea 4: deterministic prior-shot details continuity inside one scene."""
import hashlib
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image


from lib.core.project import Project
from lib.core.utils import safe_name
from lib.studio.qa import critic, editor
from lib.studio.artist import panels
from lib.studio.artist.panels import _build_ref_contents
from lib.studio.artist.render_utils import _ref_label
from lib.studio.refs.ref_resolver import resolve_panel_refs, resolve_scene_refs
from lib.studio.refs.variations import file_sha256, parse_variation, variant_paths


def make_image(path, size=(6, 6), color="white"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)
    return path


def add_ref(project, name, kind="Room", size=(4, 4), color="red"):
    project.ref_dir.mkdir(parents=True, exist_ok=True)
    info = {"name": name, "type": kind, "visual_desc": f"desc {name}",
            "video_visual_desc": f"desc {name}"}
    (project.ref_dir / f"{safe_name(name)}.json").write_text(json.dumps(info), encoding="utf-8")
    png = make_image(project.ref_dir / f"{safe_name(name)}.png", size, color)
    project.character_info[name] = info
    project.character_images[name] = str(png)
    return png


def write_panel(project, scene_id, panel_index, color="blue", size=(6, 6)):
    path = project.panels_dir / f"{scene_id:03d}_{panel_index:02d}_static.png"
    return make_image(path, size, color)


def write_qa(panel_path, status="passed", sha=None):
    record = {"status": status}
    if sha is not None:
        record["png_sha256"] = sha
    elif panel_path.exists():
        record["png_sha256"] = hashlib.sha256(panel_path.read_bytes()).hexdigest()
    panel_path.with_suffix(".qa.json").write_text(json.dumps(record), encoding="utf-8")


def write_variant(project, base_ref, base_png, key):
    spec = parse_variation(key)
    png_path, json_path = variant_paths(project.ref_dir, base_ref, spec)
    make_image(png_path, (8, 8), "green")
    json_path.write_text(json.dumps({
        "base_ref": base_ref,
        "variation": spec.key,
        "axes": spec.axes,
        "base_sha256": file_sha256(base_png),
        "image_sha256": file_sha256(png_path),
        "qa": {"status": "passed", "summary": "ok"},
    }), encoding="utf-8")
    return png_path


class PriorShotFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.project = Project(output_dir=root / "out", ref_dir=root / "ref_thriller",
                               panels_dir=root / "panels", refined_dir=root / "refined")
        self.project.character_info = {}
        self.project.character_images = {}
        self.project.panels_dir.mkdir(parents=True, exist_ok=True)
        for name, kind in (
            ("Office-View-From-Entrance", "Room"),
            ("Office-View-To-Entrance", "Room"),
            ("Office-View-Primary", "Outdoor"),
            ("Office-View-Primary-Zoom-2x", "Outdoor"),
            ("Hall-View-From-Entrance", "Room"),
        ):
            add_ref(self.project, name, kind)

    def scene(self, panels):
        return {"scene_id": 1, "location": "Office", "panels": panels}

    def panel(self, index, loc="Office-View-From-Entrance", **extra):
        return {"panel_index": index, "location_references": [loc],
                "visual_start": f"start {index}", "visual_end": f"end {index}", **extra}

    def prior_refs(self, panel, scene, purpose="render"):
        return [r for r in resolve_panel_refs(panel, scene, self.project, purpose).refs
                if r.kind == "prior_shot"]


class PriorShotSelectionTests(PriorShotFixture):
    def test_selects_nearest_earlier_panel_same_scene_place_and_view_family(self):
        p1 = write_panel(self.project, 1, 1, "blue")
        p2 = write_panel(self.project, 1, 2, "yellow")
        current = self.panel(3)
        scene = self.scene([self.panel(1), self.panel(2), current])
        refs = self.prior_refs(current, scene)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].png_path, p2)
        self.assertEqual(refs[0].prior_panel_index, 2)
        self.assertTrue(refs[0].prior_shot)
        self.assertNotEqual(refs[0].png_path, p1)

    def test_view_alike_family_matches_but_other_view_does_not(self):
        write_panel(self.project, 1, 1, "blue")
        current = self.panel(2, loc="Office-View-Primary-Zoom-2x")
        scene = self.scene([self.panel(1, loc="Office-View-Primary"), current])
        refs = self.prior_refs(current, scene)
        self.assertEqual(len(refs), 1)
        self.assertEqual(refs[0].prior_panel_index, 1)

        other_view = self.panel(2, loc="Office-View-To-Entrance")
        scene = self.scene([self.panel(1, loc="Office-View-From-Entrance"), other_view])
        self.assertEqual(self.prior_refs(other_view, scene), [])

    def test_skips_previous_panel_from_another_place(self):
        write_panel(self.project, 1, 1, "blue")
        current = self.panel(2)
        scene = self.scene([self.panel(1, loc="Hall-View-From-Entrance"), current])
        self.assertEqual(self.prior_refs(current, scene), [])

    def test_skips_previous_panels_before_a_time_cut(self):
        write_panel(self.project, 1, 1, "blue")
        current = self.panel(2, state={"time_cut": True})
        scene = self.scene([self.panel(1), current])
        self.assertEqual(self.prior_refs(current, scene), [])

        # A panel after the cut may use the first panel of its own time segment, not one before the cut.
        p2 = write_panel(self.project, 1, 2, "yellow")
        after_cut = self.panel(3)
        scene = self.scene([self.panel(1), self.panel(2, state={"time_cut": True}), after_cut])
        refs = self.prior_refs(after_cut, scene)
        self.assertEqual([r.png_path for r in refs], [p2])

    def test_skips_missing_failed_and_stale_pngs(self):
        p1 = self.project.panels_dir / "001_01_static.png"
        current = self.panel(2)
        scene = self.scene([self.panel(1), current])
        self.assertEqual(self.prior_refs(current, scene), [])  # missing

        write_panel(self.project, 1, 1, "blue")
        write_qa(p1, status="failed")
        self.assertEqual(self.prior_refs(current, scene), [])

        write_qa(p1, status="passed", sha="0" * 64)
        self.assertEqual(self.prior_refs(current, scene), [])

    def test_prefers_passed_qa_over_nearer_unjudged_panel(self):
        p1 = write_panel(self.project, 1, 1, "blue")
        write_panel(self.project, 1, 2, "yellow")
        write_qa(p1, status="passed")
        current = self.panel(3)
        scene = self.scene([self.panel(1), self.panel(2), current])
        refs = self.prior_refs(current, scene)
        self.assertEqual([r.png_path for r in refs], [p1])

    def test_never_selects_current_panel(self):
        write_panel(self.project, 1, 2, "blue")
        current = self.panel(2)
        scene = self.scene([self.panel(1), current])
        self.assertEqual(self.prior_refs(current, scene), [])

    def test_no_prior_shot_when_no_qualifying_panel_exists(self):
        current = self.panel(1)
        scene = self.scene([current])
        resolved = resolve_panel_refs(current, scene, self.project, "render")
        self.assertEqual([r.kind for r in resolved.refs], ["base"])

    def test_variation_selection_must_match(self):
        base = Path(self.project.character_images["Office-View-From-Entrance"])
        write_variant(self.project, "Office-View-From-Entrance", base, "winter+crowd")
        write_panel(self.project, 1, 1, "blue")
        winter = self.panel(2, location_variations={"Office-View-From-Entrance": "winter+crowd"})
        base_panel = self.panel(2)
        scene = self.scene([self.panel(1), winter])
        self.assertEqual(self.prior_refs(winter, scene), [])
        scene = self.scene([self.panel(1, location_variations={"Office-View-From-Entrance": "winter+crowd"}),
                            base_panel])
        self.assertEqual(self.prior_refs(base_panel, scene), [])

        same = self.scene([self.panel(1, location_variations={"Office-View-From-Entrance": "winter+crowd"}),
                           winter])
        self.assertEqual(len(self.prior_refs(winter, same)), 1)

    def test_scene_grid_refs_do_not_include_per_panel_prior_shots(self):
        write_panel(self.project, 1, 1, "blue")
        scene = self.scene([self.panel(1), self.panel(2)])
        refs = resolve_scene_refs(scene, self.project, "render")
        self.assertEqual([r.kind for r in refs], ["base"])


class PriorShotIntegrationTests(PriorShotFixture):
    def test_prior_shot_is_last_and_label_is_details_only(self):
        write_panel(self.project, 1, 1, "blue")
        add_ref(self.project, "Max", "Character", size=(3, 3), color="black")
        current = {"panel_index": 2, "references": ["Max"],
                   "location_references": ["Office-View-From-Entrance"]}
        scene = self.scene([self.panel(1), current])
        resolved = resolve_panel_refs(current, scene, self.project, "render")
        self.assertEqual([r.kind for r in resolved.refs], ["base", "base", "prior_shot"])
        contents, opened = _build_ref_contents(current, self.project, scene)
        self.addCleanup(lambda: [img.close() for img in opened])
        images = [c for c in contents if isinstance(c, Image.Image)]
        labels = [c for c in contents if isinstance(c, str) and c.startswith("↑")]
        self.assertEqual(len(images), 3)
        self.assertEqual(images[-1].size, (6, 6))  # prior panel, last
        self.assertIn("PRIOR SHOT", labels[-1])
        low = labels[-1].lower()
        for phrase in ("set dressing", "props", "surfaces", "lighting", "background details",
                       "do not copy", "people", "poses", "framing", "action"):
            self.assertIn(phrase, low)
        self.assertIn("SCENE ENVIRONMENT", labels[1])  # canonical location still before prior shot

    def test_render_qa_and_edit_resolve_the_same_prior_shot_ref(self):
        prior = write_panel(self.project, 1, 1, "blue", size=(7, 7))
        write_panel(self.project, 1, 2, "white", size=(4, 4))
        add_ref(self.project, "Max", "Character", size=(3, 3), color="black")
        p1 = self.panel(1)
        p2 = {"panel_index": 2, "references": ["Max"], "visual_start": "v", "visual_end": "v",
              "location_references": ["Office-View-From-Entrance"]}
        scene = self.scene([p1, p2])
        resolved = resolve_panel_refs(p2, scene, self.project, "render")
        prior_ref = next(r for r in resolved.refs if r.kind == "prior_shot")
        self.assertEqual(prior_ref.png_path, prior)

        # render
        contents, opened = _build_ref_contents(p2, self.project, scene)
        self.addCleanup(lambda: [img.close() for img in opened])
        self.assertTrue(any(isinstance(c, Image.Image) and c.size == (7, 7) for c in contents))
        self.assertTrue(any(isinstance(c, str) and "PRIOR SHOT" in c for c in contents))

        # QA
        catalog = critic.load_ref_catalog(self.project.ref_dir)
        captured = {}

        class Judge:
            def analyze_image(self, image=None, prompt="", refs=None, schema=None):
                captured["image"] = image
                return {"fidelity": 9, "character_consistency": 9, "composition_match": 9,
                        "dramatic_intensity": 9, "artifacts": [], "fix_action": "none",
                        "edit_instructions": [], "refinement_prompt": "", "reasoning": "ok"}

        with mock.patch.dict(os.environ, {"AI_BLOCKING": "off"}):
            critic.analyze_panel(llm=Judge(), panel_img=Image.new("RGB", (4, 4)),
                                 panel_meta=p2, scene_meta=scene, ref_catalog=catalog,
                                 scene_id=1, panel_id=2, threshold=8, project=self.project)
        self.assertTrue(any(isinstance(c, Image.Image) and c.size == (7, 7)
                            for c in captured["image"]))
        self.assertTrue(any(isinstance(c, str) and "PRIOR SHOT" in c for c in captured["image"]))

        # edit
        metadata = {"scenes": [scene]}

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
                1, 2, "static", metadata, {"image_generation": {"aspect_ratio": "9:16"}}, llm,
                {"1_2": {"fidelity": 6, "fix_action": "edit", "refinement_prompt": "fix it"}},
                project=self.project, prompts={"imagery": ""})
        self.assertEqual(action, "edit")
        self.assertTrue(any(isinstance(r, Image.Image) and r.size == (7, 7) for r in llm.refs))
        self.assertTrue(any(isinstance(r, str) and "PRIOR SHOT" in r for r in llm.refs))

    def test_targeted_edit_keeps_prior_shot_ref_when_ops_name_other_refs(self):
        prior = write_panel(self.project, 1, 1, "blue", size=(7, 7))
        write_panel(self.project, 1, 2, "white", size=(4, 4))
        add_ref(self.project, "Max", "Character", size=(3, 3), color="black")
        scene = self.scene([self.panel(1),
                            {"panel_index": 2, "references": ["Max"], "visual_start": "v", "visual_end": "v",
                             "location_references": ["Office-View-From-Entrance"]}])
        metadata = {"scenes": [scene]}

        class EditLLM:
            def __init__(self):
                self.refs = None

            def edit_image(self, src_img, prompt, refs=None, aspect_ratio=None, image_size=None):
                self.refs = refs
                return b"REFINED"

        llm = EditLLM()
        qa = {"fidelity": 6, "fix_action": "targeted", "edit_instructions": [
            {"op": "recolor", "target": "coat", "to": "blue", "ref": "Max"}]}
        with mock.patch("lib.studio.qa.editor._panel_blocking_context", return_value=("", None, False)), \
                mock.patch("lib.studio.qa.editor._panel_image_size", return_value="1K"):
            action = editor.refine_panel(
                1, 2, "static", metadata, {"image_generation": {"aspect_ratio": "9:16"}}, llm,
                {"1_2": qa}, project=self.project, prompts={"imagery": ""})
        self.assertEqual(action, "targeted")
        self.assertTrue(any(isinstance(r, Image.Image) and r.size == (7, 7) for r in llm.refs))
        self.assertTrue(prior.exists())

    def test_prompt_label_directly_marks_details_only(self):
        label = _ref_label("Prior-Shot-P01", "PriorShot", "", prior_shot=True)
        self.assertIn("PRIOR SHOT", label)
        self.assertIn("do not copy people, poses, framing, or action", label.lower())


class SequentialRenderTests(PriorShotFixture):
    def test_render_panels_is_sequential_in_panel_index_order_for_prior_shot_scenes(self):
        scene = self.scene([self.panel(3), self.panel(1), self.panel(2)])
        self.project.output_dir.mkdir(parents=True, exist_ok=True)
        (self.project.output_dir / "animation_metadata.json").write_text(
            json.dumps({"scenes": [scene]}), encoding="utf-8")
        self.project.image_workers = 4
        order, prior_seen = [], {}

        def fake_render(sc, panel, scene_id, frame_type, aspect_ratio, project, llm, prompts, config):
            pid = panel["panel_index"]
            order.append(pid)
            time.sleep(0.02)
            prior_seen[pid] = [r.prior_panel_index for r in
                               resolve_panel_refs(panel, sc, project, "render").refs
                               if r.kind == "prior_shot"]
            make_image(project.panels_dir / f"{scene_id:03d}_{pid:02d}_static.png", (5, 5), "blue")
            return True

        config = {"image_generation": {"aspect_ratio": "9:16"}}
        with mock.patch.object(panels, "_load_scenes", return_value=[scene]), \
                mock.patch("lib.studio.continuity.lost_found.dress"), \
                mock.patch.object(panels, "_render_single_panel", side_effect=fake_render):
            panels.render_panels({}, config, mock.Mock(), self.project)
        self.assertEqual(order, [1, 2, 3])
        self.assertEqual(prior_seen, {1: [], 2: [1], 3: [2]})



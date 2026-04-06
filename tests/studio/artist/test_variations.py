"""Location render variants: vocabulary, sidecars, generation, requests."""
import argparse
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


from PIL import Image

from lib.core.project import Project
from lib.core.utils import safe_name
from lib.studio.refs.ref_errors import MissingRefAsset, RefResolutionError, VariationError
from lib.studio.refs.variations import (
    collect_variation_requests, file_sha256, generate_variant, panel_variation_requests,
    parse_variation, qa_variant, resolve_variant_asset, variant_paths,
)


class FakeImageLLM:
    def __init__(self, result=b"EDITED", delay=0.0):
        self.result = result
        self.delay = delay
        self.calls = []
        self._lock = threading.Lock()

    def edit_image(self, src_img, prompt, refs=None, aspect_ratio=None, image_size=None):
        with self._lock:
            self.calls.append({"src_img": src_img, "prompt": prompt, "refs": refs,
                               "aspect_ratio": aspect_ratio, "image_size": image_size})
        if self.delay:
            time.sleep(self.delay)
        return self.result


class FakeVisionLLM:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def analyze_image(self, image=None, prompt="", refs=None, schema=None):
        self.calls.append({"image": image, "prompt": prompt})
        return self.result


def make_base(root, name="Stadium-View-Primary"):
    ref_dir = Path(root) / "ref_thriller"
    ref_dir.mkdir(parents=True, exist_ok=True)
    slug = safe_name(name)
    info = {"name": name, "type": "Outdoor", "visual_desc": "A wide stadium."}
    (ref_dir / f"{slug}.json").write_text(json.dumps(info), encoding="utf-8")
    png = ref_dir / f"{slug}.png"
    png.write_bytes(b"BASE-PNG")
    project = Project(output_dir=Path(root) / "out", ref_dir=ref_dir, panels_dir=Path(root) / "panels")
    project.character_info = {name: info}
    project.character_images = {name: str(png)}
    return ref_dir, project, png


class VocabularyTests(unittest.TestCase):
    def test_parse_normalizes_to_canonical_token_order(self):
        spec = parse_variation("summer+day+rain+crowd")
        self.assertEqual(spec.key, "summer+rain+day+crowd")
        self.assertEqual(spec.axes,
                         {"season": "summer", "weather": "rain", "time": "day", "density": "crowd"})

    def test_unknown_token_lists_allowed_values(self):
        with self.assertRaises(VariationError) as cm:
            parse_variation("winter+banana")
        self.assertIn("banana", str(cm.exception))
        for token in ("spring", "winter", "rain", "crowd", "ruined"):
            self.assertIn(token, str(cm.exception))

    def test_duplicate_axis_is_rejected(self):
        with self.assertRaises(VariationError):
            parse_variation("winter+summer")

    def test_empty_spec_is_rejected(self):
        with self.assertRaises(VariationError):
            parse_variation("")

    def test_panel_requests_accept_place_list_and_dict(self):
        panel = {"location_references": ["Stadium-View-Primary"],
                 "location_variations": [{"place": "Stadium", "variation": "winter+crowd"}]}
        reqs = panel_variation_requests(panel)
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0].target, "Stadium")
        self.assertEqual(reqs[0].spec.key, "winter+crowd")

        panel["location_variations"] = {"Stadium-View-Primary": "spring+night+empty"}
        reqs = panel_variation_requests(panel)
        self.assertEqual(reqs[0].target, "Stadium-View-Primary")
        self.assertEqual(reqs[0].spec.key, "spring+night+empty")

    def test_collect_requests_maps_place_to_location_reference(self):
        scenes = [{"scene_id": 1, "panels": [
            {"panel_index": 2, "location_references": ["Stadium-View-Primary"],
             "location_variations": [{"place": "Stadium", "variation": "winter+crowd"}]},
        ]}]
        reqs = collect_variation_requests(scenes)
        self.assertEqual(len(reqs), 1)
        sid, pid, base_ref, spec = reqs[0]
        self.assertEqual((sid, pid, base_ref, spec.key), (1, 2, "Stadium-View-Primary", "winter+crowd"))

    def test_collect_requests_rejects_unknown_place(self):
        scenes = [{"scene_id": 1, "panels": [
            {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
             "location_variations": [{"place": "Nowhere", "variation": "winter"}]},
        ]}]
        with self.assertRaises(VariationError):
            collect_variation_requests(scenes)


class GenerationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ref_dir, self.project, self.base_png = make_base(self.tmp.name)
        self.spec = parse_variation("winter+morning+crowd")

    def test_generate_writes_png_and_sidecar_then_skips_valid_asset(self):
        llm = FakeImageLLM(b"VARIANT-PNG")
        sidecar = generate_variant(self.ref_dir, "Stadium-View-Primary", self.spec, llm,
                                   aspect_ratio="16:9", image_size="1K")
        png_path, json_path = variant_paths(self.ref_dir, "Stadium-View-Primary", self.spec)
        self.assertTrue(png_path.exists())
        self.assertEqual(png_path.read_bytes(), b"VARIANT-PNG")
        saved = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["variation"], "winter+morning+crowd")
        self.assertEqual(saved["axes"], {"season": "winter", "time": "morning", "density": "crowd"})
        self.assertEqual(saved["base_sha256"], file_sha256(self.base_png))
        self.assertEqual(saved["image_sha256"], file_sha256(png_path))
        self.assertEqual(saved["qa"]["status"], "generated")
        self.assertEqual(sidecar["variation"], saved["variation"])
        self.assertEqual(len(llm.calls), 1)
        self.assertEqual(Path(llm.calls[0]["src_img"]), self.base_png)
        self.assertIn("architecture", llm.calls[0]["prompt"].lower())
        self.assertIn("winter", llm.calls[0]["prompt"].lower())
        self.assertEqual(self.base_png.read_bytes(), b"BASE-PNG")

        # Idempotent rerun: valid asset is skipped.
        generate_variant(self.ref_dir, "Stadium-View-Primary", self.spec, llm,
                         aspect_ratio="16:9", image_size="1K")
        self.assertEqual(len(llm.calls), 1)

    def test_empty_edit_response_marks_failed_and_preserves_base(self):
        llm = FakeImageLLM(b"")
        with self.assertRaises(RefResolutionError):
            generate_variant(self.ref_dir, "Stadium-View-Primary", self.spec, llm,
                             aspect_ratio="16:9", image_size="1K")
        png_path, json_path = variant_paths(self.ref_dir, "Stadium-View-Primary", self.spec)
        self.assertEqual(self.base_png.read_bytes(), b"BASE-PNG")
        self.assertFalse(png_path.exists())
        sidecar = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(sidecar["qa"]["status"], "failed")

    def test_failed_variant_qa_is_marked_and_rejected_by_resolver(self):
        llm = FakeImageLLM(b"VARIANT-PNG")
        qa = FakeVisionLLM({"passed": False, "summary": "roof geometry changed"})
        sidecar = generate_variant(self.ref_dir, "Stadium-View-Primary", self.spec, llm,
                                   aspect_ratio="16:9", image_size="1K", qa_llm=qa)
        self.assertEqual(sidecar["qa"]["status"], "failed")
        self.assertIn("roof", sidecar["qa"]["summary"])
        with self.assertRaises(MissingRefAsset):
            resolve_variant_asset(self.ref_dir, "Stadium-View-Primary", self.spec)

    def test_passed_variant_qa_is_accepted_by_resolver(self):
        llm = FakeImageLLM(b"VARIANT-PNG")
        qa = FakeVisionLLM({"passed": True, "summary": "architecture kept"})
        sidecar = generate_variant(self.ref_dir, "Stadium-View-Primary", self.spec, llm,
                                   aspect_ratio="16:9", image_size="1K", qa_llm=qa)
        self.assertEqual(sidecar["qa"]["status"], "passed")
        png_path, _ = resolve_variant_asset(self.ref_dir, "Stadium-View-Primary", self.spec)
        self.assertEqual(png_path.read_bytes(), b"VARIANT-PNG")

    def test_variant_qa_labels_each_image(self):
        png = Path(self.ref_dir) / "real.png"
        Image.new("RGB", (4, 4)).save(png)
        qa = FakeVisionLLM({"passed": True, "summary": ""})
        qa_variant(qa, png, png, self.spec)
        kinds = [c.strip() if isinstance(c, str) else "image" for c in qa.calls[0]["image"]]
        self.assertEqual(kinds, ["# BASE VIEW", "image", "# VARIANT VIEW", "image"])

    def test_concurrent_generation_leaves_valid_sidecar(self):
        llm = FakeImageLLM(b"VARIANT-PNG", delay=0.05)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(
                lambda _: generate_variant(self.ref_dir, "Stadium-View-Primary", self.spec, llm,
                                           aspect_ratio="16:9", image_size="1K"),
                range(2)))
        png_path, json_path = variant_paths(self.ref_dir, "Stadium-View-Primary", self.spec)
        saved = json.loads(json_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["image_sha256"], file_sha256(png_path))
        self.assertEqual(saved["base_sha256"], file_sha256(self.base_png))
        self.assertEqual(len(results), 2)
        self.assertEqual(len(llm.calls), 1)


class CliRegistrationTests(unittest.TestCase):
    def test_render_variations_parser_defaults(self):
        from lib.commands import variations
        parser = argparse.ArgumentParser()
        variations.register(parser.add_subparsers())
        args = parser.parse_args(["render-variations", "1", "--views", "used", "--write", "--force"])
        self.assertEqual(args.scene, "1")
        self.assertEqual(args.views, "used")
        self.assertTrue(args.write)
        self.assertTrue(args.force)



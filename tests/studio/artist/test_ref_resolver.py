"""Shared reference resolver: base refs, location variants, composite insets."""
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock


from lib.studio.refs.ref_errors import CompositeError, MissingRefAsset, VariationError
from lib.studio.refs.ref_resolver import resolve_panel_refs, resolve_scene_refs
from tests.support import add_ref, make_project, write_variant


class BaseResolutionTests(unittest.TestCase):
    def test_base_refs_keep_declared_order_and_names(self):
        with tempfile.TemporaryDirectory() as d:
            project = make_project(d, [("Zed", "Character", None), ("Anna", "Character", None),
                                       ("Hall-View-From-Entrance", "Room", None)])
            panel = {"references": ["Zed", "Anna", "Zed"],
                     "location_references": ["Hall-View-From-Entrance"]}
            resolved = resolve_panel_refs(panel, None, project, "render")
            self.assertEqual([r.name for r in resolved.refs],
                             ["Zed", "Anna", "Hall-View-From-Entrance"])
            self.assertTrue(all(r.kind == "base" for r in resolved.refs))
            self.assertEqual(resolved.refs[0].png_path, Path(project.character_images["Zed"]))

    def test_resolver_does_not_mutate_panel_or_scene(self):
        with tempfile.TemporaryDirectory() as d:
            project = make_project(d, [("Stadium-View-Primary", "Outdoor", None)])
            write_variant(project.ref_dir, "Stadium-View-Primary",
                          Path(project.character_images["Stadium-View-Primary"]), "winter+crowd")
            panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                     "location_variations": [{"place": "Stadium", "variation": "winter+crowd"}]}
            scene = {"scene_id": 1, "panels": [panel]}
            before_panel, before_scene = copy.deepcopy(panel), copy.deepcopy(scene)
            resolve_panel_refs(panel, scene, project, "render")
            self.assertEqual(panel, before_panel)
            self.assertEqual(scene, before_scene)


class VariationResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = make_project(self.tmp.name, [("Stadium-View-Primary", "Outdoor", None)])
        self.base_png = Path(self.project.character_images["Stadium-View-Primary"])
        self.panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                      "location_variations": {"Stadium-View-Primary": "winter+morning+crowd"}}

    def test_variant_resolves_same_for_render_qa_edit_with_base_name(self):
        variant_png, _ = write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                                       "winter+morning+crowd", b"WINTER-VARIANT")
        for purpose in ("render", "qa", "edit"):
            with self.subTest(purpose=purpose):
                refs = resolve_panel_refs(self.panel, None, self.project, purpose).refs
                self.assertEqual(len(refs), 1)
                ref = refs[0]
                self.assertEqual(ref.name, "Stadium-View-Primary")
                self.assertEqual(ref.kind, "variation")
                self.assertEqual(ref.variation, "winter+morning+crowd")
                self.assertEqual(ref.variation_axes,
                                 {"season": "winter", "time": "morning", "density": "crowd"})
                self.assertEqual(ref.png_path, variant_png)

    def test_place_entry_resolves_to_location_ref_variant(self):
        variant_png, _ = write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                                       "spring+night+empty")
        panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                 "location_variations": [{"place": "Stadium", "variation": "spring+night+empty"}]}
        ref = resolve_panel_refs(panel, None, self.project, "render").refs[0]
        self.assertEqual(ref.kind, "variation")
        self.assertEqual(ref.png_path, variant_png)

    def test_missing_variant_fails_with_actionable_diagnostic(self):
        with self.assertRaises(MissingRefAsset) as cm:
            resolve_panel_refs(self.panel, None, self.project, "render")
        msg = str(cm.exception)
        self.assertIn("render-variations", msg)
        self.assertIn("winter+morning+crowd", msg)

    def test_stale_variant_when_base_hash_changes(self):
        write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                      "winter+morning+crowd")
        self.base_png.write_bytes(b"NEW-BASE-RENDER")
        with self.assertRaises(MissingRefAsset) as cm:
            resolve_panel_refs(self.panel, None, self.project, "render")
        self.assertIn("stale", str(cm.exception).lower())

    def test_invalid_variation_token_fails_and_lists_allowed(self):
        panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"],
                 "location_variations": {"Stadium-View-Primary": "winter+banana"}}
        with self.assertRaises(VariationError) as cm:
            resolve_panel_refs(panel, None, self.project, "render")
        msg = str(cm.exception)
        self.assertIn("banana", msg)
        self.assertIn("winter", msg)
        self.assertIn("crowd", msg)

    def test_explicit_fallback_env_uses_base_and_marks_it(self):
        with mock.patch.dict(os.environ, {"AI_VARIANT_FALLBACK": "1"}):
            ref = resolve_panel_refs(self.panel, None, self.project, "render").refs[0]
        self.assertEqual(ref.kind, "base")
        self.assertEqual(ref.png_path, self.base_png)
        self.assertEqual(ref.info.get("variation_fallback"), "winter+morning+crowd")

    def test_scene_grid_uses_variant_when_every_panel_agrees(self):
        variant_png, _ = write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                                       "winter+morning+crowd")
        panel = dict(self.panel)
        scene = {"scene_id": 1, "panels": [panel, dict(panel, panel_index=2)]}
        refs = resolve_scene_refs(scene, self.project, "render")
        self.assertEqual([r.png_path for r in refs], [variant_png])

    def test_scene_grid_rejects_base_and_variant_for_same_ref(self):
        write_variant(self.project.ref_dir, "Stadium-View-Primary", self.base_png,
                      "winter+morning+crowd")
        base_panel = {"panel_index": 1, "location_references": ["Stadium-View-Primary"]}
        variant_panel = dict(self.panel, panel_index=2)
        scene = {"scene_id": 1, "panels": [base_panel, variant_panel]}
        with self.assertRaises(VariationError) as cm:
            resolve_scene_refs(scene, self.project, "render")
        self.assertIn("Stadium-View-Primary", str(cm.exception))


class CompositeResolutionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = make_project(self.tmp.name, [
            ("Office-View-From-Entrance", "Room", None),
            ("CCTV-Feed", "Room", None),
        ])
        self.panel = {
            "panel_index": 1,
            "location_references": ["Office-View-From-Entrance"],
            "references": ["Max"],
            "composite": {"kind": "screen", "mode": "screen", "inner_ref": "CCTV-Feed",
                          "device_anchor": "desk-monitor"},
        }
        add_ref(self.tmp.name, "Max", "Character")
        self.project.character_info["Max"] = json.loads(
            (self.project.ref_dir / "max.json").read_text(encoding="utf-8"))
        self.project.character_images["Max"] = str(self.project.ref_dir / "max.png")

    def test_composite_adds_inset_after_base_refs_and_keeps_outer_primary(self):
        refs = resolve_panel_refs(self.panel, None, self.project, "render").refs
        self.assertEqual([r.name for r in refs], ["Max", "Office-View-From-Entrance", "CCTV-Feed"])
        self.assertEqual(refs[1].kind, "base")
        self.assertEqual(refs[2].kind, "inset")
        self.assertEqual(refs[2].png_path, Path(self.project.character_images["CCTV-Feed"]))
        self.assertEqual(self.panel["location_references"][0], "Office-View-From-Entrance")

    def test_missing_inner_asset_fails(self):
        panel = dict(self.panel, composite={"kind": "screen", "mode": "screen",
                                            "inner_ref": "Missing-Feed"})
        with self.assertRaises(MissingRefAsset) as cm:
            resolve_panel_refs(panel, None, self.project, "render")
        self.assertIn("Missing-Feed", str(cm.exception))

    def test_invalid_composite_metadata_is_rejected(self):
        bad = [
            {"kind": "portal", "mode": "screen", "inner_ref": "CCTV-Feed"},
            {"kind": "screen", "mode": "sideways", "inner_ref": "CCTV-Feed"},
            {"kind": "window", "mode": "inside_out", "inner_ref": "Office-View-From-Entrance"},
            {"kind": "window", "mode": "inside_out", "inner_ref": "CCTV-Feed", "nested": True},
            {"kind": "window", "mode": "inside_out"},
        ]
        for comp in bad:
            with self.subTest(comp=comp):
                panel = dict(self.panel, composite=comp)
                with self.assertRaises(CompositeError):
                    resolve_panel_refs(panel, None, self.project, "render")



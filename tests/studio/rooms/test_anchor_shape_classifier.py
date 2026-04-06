from lib.core.schemas import ANCHOR_SHAPE_SCHEMA
from lib.studio.geometry.rooms.room_models import classify_object, is_armless, is_enclosed_desk
from lib.studio.geometry.views.view_geometry import view_camera


def test_anchor_shape_schema_has_required_contract():
    assert ANCHOR_SHAPE_SCHEMA["required"] == ["objects"]
    item = ANCHOR_SHAPE_SCHEMA["properties"]["objects"]["items"]
    assert "category" in item["properties"]
    assert "operations" in item["properties"]
    assert item["properties"]["placement"]["enum"] == ["floor", "wall", "ceiling", ""]


def test_classify_object_respects_explicit_category():
    obj = {"id": "weird-thing", "label": "Mystery prop", "category": "cabinet"}
    assert classify_object(obj) == "cabinet"


def test_is_armless_and_enclosed_desk():
    chair = {"id": "operator-chair", "label": "Operator chair", "notes": "armless swivel chair"}
    assert is_armless(chair) is True
    desk = {"id": "control-desk", "label": "Control desk console"}
    assert is_enclosed_desk(desk) is True
    normal = {"id": "console-table", "label": "Console table"}
    assert is_enclosed_desk(normal) is False


def test_view_camera_by_wall_offset_for_long_room():
    anchors = {"room_m": [4.0, 10.0]}
    cx, cy, fdx, fdy = view_camera("View-By-Entrance", anchors)
    assert (cx, fdx, fdy) == (0.5, 0.0, -1.0)
    assert abs(cy - 0.15) < 1e-9  # the station BY_CUT_M (1.5 m) from the entrance wall

    cx2, cy2, _, _ = view_camera("View-By-Far-Wall", anchors)
    assert abs(cy2 - 0.85) < 1e-9
    assert abs(view_camera("View-By-Entrance", {"room_m": [5.5, 4.0]})[1] - 0.3) < 1e-9  # shallow: BY_DEPTH_SHARE

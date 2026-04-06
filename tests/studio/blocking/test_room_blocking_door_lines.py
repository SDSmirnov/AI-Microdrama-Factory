from lib.studio.geometry.blocking.place_lines import door_lines


def test_door_lines_closed_default():
    lines = door_lines({"main-door": "closed"})
    assert len(lines) == 1
    assert "closed" in lines[0]
    assert "no light or view through the doorway" in lines[0]


def test_door_lines_open_interior_door_adds_void_guard():
    anchors = {
        "room_m": [6.0, 4.0],
        "objects": [
            {"id": "hall-door", "x": 0.5, "y": 0.0, "label": "hall door", "opens": "into_room"}
        ],
    }
    lines = door_lines({"hall-door": "open"}, anchors=anchors, outdoor=False)
    assert "dim enclosed interior hallway/vestibule wall" in lines[0]
    assert "NEVER exterior sky" in lines[0]

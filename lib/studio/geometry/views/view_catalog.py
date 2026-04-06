"""View catalog: suffixes, per-view instructions, and metadata helpers."""
from lib.core.utils import ROOFTOP_EDGES, rooftop

_MULTIPANEL_MARKERS = ('top:', 'bottom:', 'top panel', 'bottom panel', '2-panel', 'two-panel',
                       'panel stacked', 'panels stacked', 'left panel', 'right panel')


# Outdoor wide views (view_geometry.wide_camera): from the curb of one side, a hero three-quarter angle across at the
# other side and down the place, on a 24 mm lens, so a long run of that side's frontage and the road along it share one
# frame (an ortho view square to a facade frames a single shopfront). suffix → the ortho view it films the side of:
# tables of frame sides and directions read it as that one.
WIDE_VIEWS = {'View-Primary-Ortho-Wide': 'View-Ortho-Primary', 'View-Primary-Opposite-Ortho-Wide': 'View-Ortho-Opposite'}

# Optional on-demand 2× telephoto views of outdoor street/venue views (never auto-created by casting or
# remake_room_refs; created on demand via `cli.py zoom-view` / `create_zoom_view`). suffix → its parent view suffix:
# same camera position and heading, half tan(hfov/2), matching a centre 50%×50% crop of the parent PNG.
ZOOM_FACTOR = 2.0
ZOOM_SUFFIX = 'Zoom-2x'
ZOOM_VIEWS: dict[str, str] = {
    f'{s}-{ZOOM_SUFFIX}': s
    for s in ('View-Primary', 'View-Opposite', 'View-Ortho-Primary', 'View-Ortho-Opposite', *WIDE_VIEWS)
}
ZOOM_ALIKE = {z: WIDE_VIEWS.get(p, p) for z, p in ZOOM_VIEWS.items()}


# Y-axis views look along the room depth (entrance → far wall).
# X-axis views look across the room width (left wall → right wall).
_Y_AXIS_VIEWS = frozenset({
    'View-From-Entrance', 'View-To-Entrance',
    'View-Center-To-Far', 'View-Center-To-Entrance',
    'View-By-Far-Wall', 'View-By-Entrance',
    'View-Primary-Zoom-2x', 'View-Opposite-Zoom-2x',
})

_X_AXIS_VIEWS = frozenset({'View-From-Left-Wall', 'View-From-Right-Wall', 'View-Center-To-Left', 'View-Center-To-Right',
                           'View-Ortho-Primary', 'View-Ortho-Opposite', *WIDE_VIEWS,
                           *(z for z, p in ZOOM_VIEWS.items() if p not in ('View-Primary', 'View-Opposite'))})


# Rooftops (`rooftop`): View-Primary is a high oblique of the whole roof from above; at each of its four edges one
# camera stands just inside, looking out over it, and one hovers outside, looking back onto the roof, all elevated
# (view_geometry.view_camera, rooftop_rig): action films shoot roofs from their edges. Front is the edge the station
# looks at (+y), left and right are View-Primary's.
# suffix → (edge, 'Out' looking out over it from inside | 'In' looking onto the roof from outside, heading)
ROOFTOP_EDGE_VIEWS = {f'View-{edge}-Edge-{way}': (edge, way, (fx, fy) if way == 'Out' else (-fx, -fy))
                      for edge, (fx, fy) in ROOFTOP_EDGES.items() for way in ('Out', 'In')}
# Each heading's street view: tables of frame sides and directions read an edge view as the one looking its way.
_HEADING_VIEW = {(0, 1): 'View-Primary', (0, -1): 'View-Opposite', (1, 0): 'View-Ortho-Primary',
                 (-1, 0): 'View-Ortho-Opposite'}
ROOFTOP_ALIKE = {s: _HEADING_VIEW[f] for s, (_, _, f) in ROOFTOP_EDGE_VIEWS.items()}
VIEW_ALIKE = {**ROOFTOP_ALIKE, **WIDE_VIEWS, **ZOOM_ALIKE}  # a view the side and direction tables read as another
_TURN = {
    (0, 1): 'same left/right as View-Primary',
    (0, -1): 'turned 180 degrees from View-Primary: left and right are SWAPPED',
    (1, 0): "turned 90 degrees right of View-Primary: the roof's front edge runs off to the image-left, its rear "
            "edge to the image-right",
    (-1, 0): "turned 90 degrees left of View-Primary: the roof's front edge runs off to the image-right, its rear "
             "edge to the image-left",
}

# Outdoor: Primary +y from the station, Opposite -y from three quarters along, Ortho-Primary +x from the left side,
# Ortho-Opposite -x from the right side, both at mid-depth (view_geometry.view_camera), and their WIDE_VIEWS; a
# rooftop's edge views.
_STREET_VIEW_SUFFIXES = frozenset(_HEADING_VIEW.values()) | WIDE_VIEWS.keys()
_OUTDOOR_VIEW_SUFFIXES = _STREET_VIEW_SUFFIXES | ROOFTOP_EDGE_VIEWS.keys() | ZOOM_VIEWS.keys()


# Per-view spatial consistency note injected into the render prompt alongside the style reference.
# Tells the model HOW the reference is spatially related to this view — critical for
# lateral/rotated views where a generic "180-degree turn" rule is simply wrong.
_VIEW_RENDER_CONSISTENCY: dict[str, str] = {
    'View-To-Entrance': (
        "MATERIAL MATCH: ALL wall surfaces, floor, ceiling, fixtures, and furniture must be "
        "IDENTICAL to the style reference in material, color, and texture. "
        "SPATIAL RULE: this is a 180-degree turn — left and right are SWAPPED. "
        "Every object on the LEFT in the reference must appear on the RIGHT here, and vice versa; "
        "directional floor/rug patterns and ceiling beams rotate 180°."
    ),
    'View-Center-To-Entrance': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: 180-degree turn toward entrance — left/right SWAPPED vs reference. "
        "Entrance door is in the mid-background. No far wall visible."
    ),
    'View-By-Entrance': (
        "MATERIAL MATCH: entrance-wall materials and door frame must match the style reference exactly. "
        "SPATIAL RULE: left/right SWAPPED vs reference — same mirroring as View-To-Entrance."
    ),
    'View-From-Left-Wall': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: camera rotated 90° — strict 1-point rectilinear view perpendicular to the image-right wall (x=1), "
        "which is now flat straight ahead (zero diagonal corner angle). "
        "Entrance-side furniture (low Y in reference) appears image-right; "
        "far-side furniture (high Y in reference) appears image-left. "
        "Rotate directional rug patterns, floor stripes, ceiling beams/lamps and window light 90°."
    ),
    'View-From-Right-Wall': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: camera rotated 90° — strict 1-point rectilinear view perpendicular to the image-left wall (x=0), "
        "which is now flat straight ahead (zero diagonal corner angle). "
        "Entrance-side furniture (low Y in reference) appears image-left; "
        "far-side furniture (high Y in reference) appears image-right. "
        "Rotate directional rug patterns, floor stripes, ceiling beams/lamps and window light 90°."
    ),
    'View-Ortho-Primary': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: turned 90° right of the reference, from its image-left side at mid-depth. What lined the "
        "reference's image-right side is now straight ahead, seen head-on across the place; the reference's distance "
        "runs off to the image-left."
    ),
    'View-Ortho-Opposite': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: turned 90° left of the reference, from its image-right side at mid-depth. What lined the "
        "reference's image-left side is now straight ahead, seen head-on across the place; the reference's distance "
        "runs off to the image-right."
    ),
    'View-Primary-Ortho-Wide': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: from the curb of the reference's image-left side, near its camera, turned about 55° right of "
        "it: what lined the reference's image-right side runs across the frame at a three-quarter angle, its stretch "
        "nearest the camera large at the image-right, receding toward the image-LEFT into the reference's distance."
    ),
    'View-Primary-Opposite-Ortho-Wide': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: from the curb of the reference's image-right side, far along its direction, turned about 125° "
        "left of it: what lined the reference's image-left side runs across the frame at a three-quarter angle, its "
        "stretch nearest the camera large at the image-right, receding toward the image-LEFT back toward where the "
        "reference's camera stands."
    ),
    **{s: f"MATERIAL MATCH: ALL materials must match the style reference exactly. SPATIAL RULE: {_TURN[f]}."
       for s, (_, _, f) in ROOFTOP_EDGE_VIEWS.items()},
    **{z: (f"MATERIAL MATCH: EXACT 2× telephoto zoom of {p}. Keep EVERY structure, seat row, bench, opening, "
           f"material, colour, lighting fixture and angle identical to the 2× cropped parent image — only sharpen "
           f"and resolve architectural detail at twice the scale; do not shift, widen, pull back, or invent features.")
       for z, p in ZOOM_VIEWS.items()},
    'View-Center-To-Far': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: SAME left/right orientation as reference — no mirroring. "
        "Camera at room center; far wall appears closer and dominates the frame."
    ),
    'View-Center-To-Left': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: camera at room center turned 90° left — the image-left wall (x=0) is straight ahead, square-on. "
        "Entrance-side furniture (low Y in reference) appears image-left; far-side furniture (high Y) image-right. "
        "The image-right wall is behind the camera and NOT visible."
    ),
    'View-Center-To-Right': (
        "MATERIAL MATCH: ALL materials must match the style reference exactly. "
        "SPATIAL RULE: camera at room center turned 90° right — the image-right wall (x=1) is straight ahead, square-on. "
        "Entrance-side furniture (low Y in reference) appears image-right; far-side furniture (high Y) image-left. "
        "The image-left wall is behind the camera and NOT visible."
    ),
    'View-By-Far-Wall': (
        "MATERIAL MATCH: far-wall materials, window frames, and surface details must match the style reference exactly. "
        "SPATIAL RULE: SAME left/right orientation as reference — no mirroring. "
        "Far wall framed whole, corner to corner, floor to ceiling; mid-room furniture is cut away and NOT visible."
    ),
}


_VIEW_CAMERA_PHRASES = {
    'View-From-Entrance':      'viewed from the entrance, looking into the room',
    'View-To-Entrance':        'viewed from the far end, looking back toward the entrance',
    'View-From-Left-Wall':     'viewed from the image-left wall, looking across the room',
    'View-From-Right-Wall':    'viewed from the image-right wall, looking across the room',
    'View-Center-To-Far':      'viewed from room center, looking toward the far wall',
    'View-Center-To-Entrance': 'viewed from room center, looking toward the entrance',
    'View-Center-To-Left':     'viewed from room center, looking toward the image-left wall',
    'View-Center-To-Right':    'viewed from room center, looking toward the image-right wall',
    'View-By-Far-Wall':        'the far wall seen whole, the room cut ~1.5 m before it (silhouette position)',
    'View-By-Entrance':        'the entrance wall seen whole, the room cut ~1.5 m before it (threshold position)',
    'Interior-From-Entrance':  'interior viewed from the rear-view mirror, looking back at the rear seats',
    'Interior-To-Entrance':    'interior viewed from behind the rear seat, looking forward to the windshield',
    'Exterior':                'exterior view',
    'View-Primary':            'primary direction view',
    'View-Opposite':           'opposite direction view',
    'View-Ortho-Primary':      'cross view, 90° right of the primary direction',
    'View-Ortho-Opposite':     'cross view, 90° left of the primary direction',
    'View-Primary-Ortho-Wide': 'wide three-quarter view of the right side, from the left curb, down the place',
    'View-Primary-Opposite-Ortho-Wide': 'wide three-quarter view of the left side, from the right curb, back up the place',
    **{s: f"from just inside the roof's {e.lower()} edge, looking out over it" if way == 'Out'
       else f"from outside the roof's {e.lower()} edge, looking onto the roof" for s, (e, way, _) in ROOFTOP_EDGE_VIEWS.items()},
}
_VIEW_CAMERA_PHRASES.update({
    z: f"2× zoomed-in view of {_VIEW_CAMERA_PHRASES[p]}" for z, p in ZOOM_VIEWS.items()
})


def _view_logline(base_logline: str, view_suffix: str) -> str:
    """Build a view-specific logline_subject_info without inheriting camera-position language.

    Strips the part after the first view-position clause (', viewed', ' — ', '. ') from
    the base logline and appends the correct per-view camera phrase.
    """
    # Strip any existing view-position suffix from base
    for marker in (', viewed', ' — ', '. '):
        idx = base_logline.find(marker)
        if idx != -1:
            base_logline = base_logline[:idx]
    base_logline = base_logline.strip().rstrip('.')
    camera_phrase = _VIEW_CAMERA_PHRASES.get(view_suffix, view_suffix.replace('-', ' ').lower())
    return f"{base_logline} — {camera_phrase}"


_ROOM_VIEWS = [
    (
        'View-From-Entrance',
        'Wide shot standing at the entrance doorway, camera looking INTO the room toward the opposite wall. '
        'Use the wall layout from visual_desc: show the opposite wall, left wall, right wall, center floor. '
        'All furniture and decor visible from this angle must match that layout exactly. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-To-Entrance',
        'Rectilinear 1-point perspective shot from the far end of the room, camera perpendicular to and looking BACK toward the entrance wall and door. '
        'CRITICAL SPATIAL RULE — 180-degree turn: left and right walls are SWAPPED relative to View-From-Entrance. '
        'What was on the LEFT when entering is now on the RIGHT. What was on the RIGHT when entering is now on the LEFT. '
        'Example: if the bar was on the IMAGE-LEFT wall in View-From-Entrance, it must appear on the IMAGE-RIGHT side of this image. '
        'Use the room layout from visual_desc to determine the correct left/right placement for each wall. '
        'Show the entrance wall with its door at the far end. '
        'All furniture and materials must be identical to the View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-From-Left-Wall',
        'Rectilinear 1-point perspective shot with camera on the IMAGE-LEFT wall (x=0 as seen in View-From-Entrance), optical axis perpendicular (90°) to the IMAGE-RIGHT wall. '
        'SPATIAL RE-MAPPING relative to View-From-Entrance: '
        'IMAGE-RIGHT wall (x=1) is now the FAR WALL straight ahead. '
        'Far wall (straight ahead in View-From-Entrance) is now image-LEFT. '
        'Entrance wall (behind camera in View-From-Entrance) is now image-RIGHT. '
        'Re-position all furniture using the room layout from visual_desc: '
        'entrance-side objects (low Y) appear image-right, far-wall objects (high Y) appear image-left. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-From-Right-Wall',
        'Rectilinear 1-point perspective shot with camera on the IMAGE-RIGHT wall (x=1 as seen in View-From-Entrance), optical axis perpendicular (90°) to the IMAGE-LEFT wall. '
        'SPATIAL RE-MAPPING relative to View-From-Entrance: '
        'IMAGE-LEFT wall (x=0) is now the FAR WALL straight ahead. '
        'Entrance wall (behind camera in View-From-Entrance) is now image-LEFT. '
        'Far wall (straight ahead in View-From-Entrance) is now image-RIGHT. '
        'Re-position all furniture using the room layout from visual_desc: '
        'entrance-side objects (low Y) appear image-left, far-wall objects (high Y) appear image-right. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-Center-To-Far',
        'Rectilinear 1-point perspective shot at the CENTER of the room, looking straight toward the FAR wall (high Y, straight ahead in View-From-Entrance). '
        'Left/right orientation SAME as View-From-Entrance: image-left wall (x=0) stays image-left, image-right wall (x=1) stays image-right. '
        'Camera is mid-room: far wall fills the mid-background; center-floor furniture dominates the foreground. '
        'Entrance wall is behind the camera and NOT visible. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-Center-To-Entrance',
        'Rectilinear 1-point perspective shot at the CENTER of the room, looking straight toward the ENTRANCE wall (low Y, behind camera in View-From-Entrance). '
        'CRITICAL: left/right SWAPPED vs View-From-Entrance — image-left wall (x=0) is now image-RIGHT, image-right wall (x=1) is now image-LEFT. '
        'Camera is mid-room: entrance wall and door fill the mid-background; center-floor furniture dominates the foreground. '
        'Far wall is behind the camera and NOT visible. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-Center-To-Left',
        'Rectilinear 1-point perspective shot at the CENTER of the room, looking straight toward the IMAGE-LEFT wall (x=0 as seen in View-From-Entrance), optical axis perpendicular to it. '
        'SPATIAL RE-MAPPING relative to View-From-Entrance: entrance-side objects (low Y) appear image-left, far-wall objects (high Y) appear image-right — as in View-From-Right-Wall, from mid-room. '
        'Camera is mid-room: the image-left wall fills the mid-background; the left half of the room is the foreground. '
        'The image-right wall is behind the camera and NOT visible. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-Center-To-Right',
        'Rectilinear 1-point perspective shot at the CENTER of the room, looking straight toward the IMAGE-RIGHT wall (x=1 as seen in View-From-Entrance), optical axis perpendicular to it. '
        'SPATIAL RE-MAPPING relative to View-From-Entrance: entrance-side objects (low Y) appear image-right, far-wall objects (high Y) appear image-left — as in View-From-Left-Wall, from mid-room. '
        'Camera is mid-room: the image-right wall fills the mid-background; the right half of the room is the foreground. '
        'The image-left wall is behind the camera and NOT visible. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-By-Far-Wall',
        'The room is cut ~1.5 m before the FAR WALL / WINDOW side; the camera looks at the far wall square-on (same axis direction as View-From-Entrance). '
        'Left/right orientation UNCHANGED vs View-From-Entrance — NO mirroring. '
        'The far wall is framed whole, corner to corner and floor to ceiling, side walls, floor and ceiling entering at the frame edges: window panes, far-wall texture, any objects on the far wall dominate. '
        'CRITICAL: mid-room furniture is cut away — NOT visible. Only objects within ~1.5 m of the far wall appear. '
        'Characters placed at this position will appear silhouetted against window light. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
    (
        'View-By-Entrance',
        'The room is cut ~1.5 m before the ENTRANCE WALL; the camera is looking toward the entrance door, square-on to its wall (same axis direction as View-To-Entrance). '
        'CRITICAL: left/right SWAPPED vs View-From-Entrance — same mirroring as View-To-Entrance. '
        'The entrance wall is framed whole, corner to corner and floor to ceiling, the door whole in it, side walls, floor and ceiling entering at the frame edges. '
        'CRITICAL: mid-room furniture is cut away — NOT visible. Only objects within ~1.5 m of the entrance wall appear. '
        'All materials and lighting identical to View-From-Entrance style reference. '
        'Empty room, no people, architectural photography.',
    ),
]


_VEHICLE_VIEWS = [
    (
        'Exterior',
        'Full exterior, three-quarter front angle, studio lighting, '
        'entire vehicle in frame, no people.',
    ),
    (
        'Interior-From-Entrance',
        'Interior cabin view from the rear-view mirror under the roof, looking back into the cabin: the front '
        'seats face the camera (their cushions, backrest fronts and headrests in the foreground), and over and '
        'between them the rear bench, also facing the camera, the rear door panels and the rear window. The '
        'windshield and dashboard are behind the camera, not in frame; anything on the front seat backs faces away. '
        'No people.',
    ),
    (
        'Interior-To-Entrance',
        'Interior cabin view from behind the rear seat, just under the roof by the rear window, looking '
        'forward over the rear headrests: front seat backs and headrests, centre console, dashboard, steering '
        'wheel and the windshield. The rear window is behind the camera, not in frame. No people.',
    ),
]


_OUTDOOR_VIEWS = [
    (
        'View-Primary',
        'Wide establishing shot facing the primary direction as defined in the visual_desc layout. '
        'Show all foreground, midground, and background landmarks visible from this angle. '
        '28 mm wide lens, eye height, both sides of the location receding. '
        'Empty location, no people, landscape/architectural photography.',
    ),
    (
        'View-Opposite',
        'Wide establishing shot from three quarters of the way along the place, looking BACK across its middle '
        'toward the View-Primary camera (180-degree turn from View-Primary). A raised station (rooftop, balcony, '
        'bridge deck): from the station itself, turned 180 degrees. '
        'CRITICAL SPATIAL RULE — 180-degree turn: left and right sides are SWAPPED relative to View-Primary. '
        'What was on the LEFT in View-Primary is now on the RIGHT, and vice versa. '
        'Use the layout from visual_desc to determine the correct left/right placement of each landmark. '
        'All materials, lighting, and atmosphere must match View-Primary style reference. '
        '28 mm wide lens, eye height, both sides of the location receding. '
        'Empty location, no people, landscape/architectural photography.',
    ),
    (
        'View-Ortho-Primary',
        'Establishing shot from the LEFT side of the place at mid-depth, looking across at the RIGHT side (90 degrees '
        'right of View-Primary). What lined the RIGHT side of View-Primary (e.g. the near facade) is now straight '
        'ahead, seen head-on; the View-Primary distance runs off to the image-LEFT. Follow the RIGHT section of '
        'visual_desc. A raised station (rooftop, balcony, bridge deck): from the station itself, turned 90 degrees. '
        'All materials, lighting, and atmosphere must match View-Primary style reference. '
        '40 mm lens, eye height, the facing side square to the frame, verticals upright and parallel. '
        'Empty location, no people, landscape/architectural photography.',
    ),
    (
        'View-Ortho-Opposite',
        'Establishing shot from the RIGHT side of the place at mid-depth, looking across at the LEFT side (90 '
        'degrees left of View-Primary). What lined the LEFT side of View-Primary (e.g. the far side of the street) is '
        'now straight ahead, seen head-on; the View-Primary distance runs off to the image-RIGHT. Follow the LEFT '
        'section of visual_desc. A raised station (rooftop, balcony, bridge deck): from the station itself, turned '
        '90 degrees. '
        'All materials, lighting, and atmosphere must match View-Primary style reference. '
        '40 mm lens, eye height, the facing side square to the frame, verticals upright and parallel. '
        'Empty location, no people, landscape/architectural photography.',
    ),
    (
        'View-Primary-Ortho-Wide',
        'Wide hero-angle establishing shot from the curb of the LEFT side, near the View-Primary camera, turned about '
        '55 degrees right of View-Primary: the RIGHT side of View-Primary (e.g. the near facade) runs across the '
        'frame at a three-quarter angle, its stretch nearest the camera large at the image-RIGHT, receding to the '
        'image-LEFT into the View-Primary distance, with the roadway along it; show as long a run of that side as '
        'the lens holds, every landmark on it in order. Follow the RIGHT section of visual_desc. A raised station '
        '(rooftop, balcony, bridge deck): from the station itself, turned so. '
        'All materials, lighting, and atmosphere must match View-Primary style reference. '
        '24 mm lens, eye height, verticals upright and parallel, two-point perspective. '
        'Empty location, no people, landscape/architectural photography.',
    ),
    (
        'View-Primary-Opposite-Ortho-Wide',
        'Wide hero-angle establishing shot from the curb of the RIGHT side, three quarters of the way along, turned '
        'about 125 degrees left of View-Primary (looking back): the LEFT side of View-Primary (e.g. the far side of '
        'the street) runs across the frame at a three-quarter angle, its stretch nearest the camera large at the '
        'image-RIGHT, receding to the image-LEFT back toward the View-Primary camera, with the roadway along it; '
        'show as long a run of that side as the lens holds, every landmark on it in order. Follow the LEFT section '
        'of visual_desc. A raised station (rooftop, balcony, bridge deck): from the station itself, turned so. '
        'All materials, lighting, and atmosphere must match View-Primary style reference. '
        '24 mm lens, eye height, verticals upright and parallel, two-point perspective. '
        'Empty location, no people, landscape/architectural photography.',
    ),
]


def _edge_view(edge: str, way: str, heading: tuple[int, int]) -> str:
    where = (f"Elevated shot from just inside the roof's {edge.lower()} edge, 3 m above the roof deck, looking out "
             "over its parapet or rim and down past it at what lies beyond and below (the street, the facades "
             "across, neighbouring roofs); the edge crosses the lower frame, the rest of the roof is behind the "
             "camera. " if way == 'Out' else
             f"Elevated crane shot from outside the roof's {edge.lower()} edge, hovering 4 m out over the drop and "
             "5 m above the roof deck, looking back down across that edge onto the whole roof deck; the building's "
             "wall under that edge drops out of the bottom of the frame. ")
    return (f"{where}{_TURN[heading][0].upper()}{_TURN[heading][1:]}. All materials, lighting and atmosphere must "
            "match View-Primary style reference. 28 mm lens. Empty location, no people, architectural photography.")


_ROOFTOP_VIEWS = [
    (
        'View-Primary',
        'High oblique aerial establishing shot of the whole rooftop: from a crane or drone behind and above the '
        "roof's rear edge, as high above the deck as it stands back, looking down about 45 degrees across the roof "
        'toward its front edge and what lies beyond. The whole roof deck in frame with every edge, parapet, '
        "chimney, skylight and hatch at its true size; the building's walls dropping away below the edges; the "
        "street, the facades across and the neighbouring roofs around it. Image-left and image-right are the roof's "
        'left and right sides as the station sees them. 28 mm lens. Empty location, no people, landscape/'
        'architectural photography.',
    ),
    *((s, _edge_view(*v)) for s, v in ROOFTOP_EDGE_VIEWS.items()),
]


def outdoor_views(name: str) -> list[tuple[str, str]]:
    """An outdoor place's views: a rooftop's from above and its edges, any other place's four from the station."""
    return _ROOFTOP_VIEWS if rooftop(name) else _OUTDOOR_VIEWS


def _truth_ref_suffixes(view_suffix: str) -> list[str]:
    """Truth views a room view is built from and QA'd against."""
    if view_suffix == 'View-From-Entrance':
        return []
    if view_suffix == 'View-To-Entrance':
        return ['View-From-Entrance']
    return ['View-From-Entrance', 'View-To-Entrance']


def _ensure_view_metadata(data: dict) -> bool:
    """Backfill truth/QA metadata on an existing room-view JSON."""
    if data.get('type') != 'Room':
        return False
    suffix = next((s for s, _ in _ROOM_VIEWS if data.get('name', '').endswith(f'-{s}')), None)
    if not suffix:
        return False
    changed = False
    truth = _truth_ref_suffixes(suffix)
    if data.get('truth_refs') != truth:
        data['truth_refs'] = truth
        changed = True
    if 'qa_corrections' not in data:
        data['qa_corrections'] = []
        changed = True
    if suffix != 'View-From-Entrance' and 'qa' not in data:
        data['qa'] = {'status': 'pending'}
        changed = True
    return changed

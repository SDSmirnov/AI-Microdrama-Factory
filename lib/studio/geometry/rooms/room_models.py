"""Category metadata for procedural room-sketch models.

Pure Python: room_sketch.py uses it to classify anchor objects and to attach
size, placement and colour to the render spec. The renderer only
sees the resulting category and colour, so it needs no project imports.

Boxes and cylinders are the last resort: anything unmatched is `generic`.
"""
import functools
import re

from lib.core.prompts import CINEMA_RISE_M, RAKE_RISE_M, THEATRE_RISE_M

DEFAULT_CATEGORY = 'generic'

WALL_TOL_M = 0.2  # doors and windows within this of a wall are on it
# The wall an interior doorway stands in: built by code (partition_pieces), never named by an anchor.
PARTITION = 'partition'
_DOORWAY_MIN_H_M = 1.5
# Openings named for having no leaf: an unstated mechanism is 'none', not a closed door (the palazzo's portal drew one).
_LEAFLESS = ('doorway', 'archway', 'arch', 'opening', 'portal')  # an upright opening: a floor or ceiling hatch stands in no partition

# Not drawn: props under ~30 cm (room QA ignores them too) and parts of
# objects that are drawn anyway. A 0.6 m generic box would misplace them.
SKIP_CATEGORY = 'skip'
PROP_MAX_HEIGHT_M, PROP_MAX_SPAN_M = 0.3, 0.5  # below both: a prop, not furniture
# Surfaces and wall fittings are thin by nature: a stated low height is not a prop.
THIN = frozenset({'patch', 'batten', 'pipe', 'tray', 'panel', 'artwork', 'curb', 'sidewalk', 'pool'})

# Shelving and props match anywhere; otherwise the keyword ending last (the head noun) wins, on a tie the earlier rule. Matched against the id first and the
# label only when the id matches nothing: labels are prose ("Light wood work
# counter", "Floor-standing speaker") and their modifiers hit wrong rules.
# Free-text `notes` are never used: they mention neighbouring objects. Text
# after a linking preposition is dropped ("laptop-on-table" is a laptop, not a
# second table). Simple plural folding; keywords match as whole words/phrases.
# Structures people stand on; of them, the sloped ones put a person "on" them mid-flight, at half their height.
WALKABLE = ('staircase', 'stairway', 'stair', 'step', 'landing', 'platform', 'stage', 'terrace',
            'ramp', 'dais', 'podium', 'porch', 'stoop', 'veranda',
            'sidewalk', 'pavement', 'footpath', 'walkway', 'boardwalk', 'promenade', 'kerb', 'curb')
# a wire walked high over the floor (not its towers: 'high-wire tower'), from its stated z (`flights.flight_base_m`)
# walked on high up: 'High-wire overhead cable' (Sevens.07), never the 'high-wire tower' it hangs from
_AERIAL = re.compile(r' (?:tightrope|slackline) | high ?wire (?:\w+ ){0,2}?(?:cable|line|rope|wire) | high ?wire $')
_SLOPED = ('staircase', 'stairway', 'stair', 'step', 'ramp')
# Walkable structures that classify to a real model instead of the generic box:
# stairs stand mid-flight at half height, flat platforms and paving at their full height.
WALKABLE_CATEGORIES = frozenset({'staircase', 'platform', 'curb', 'sidewalk'})
# Long, directional objects: width/depth are the model's own axes, and facing_degrees_y turns the model.
FACING_ALIGNED = frozenset({'bed', 'sofa', 'staircase', 'ladder', 'bench', 'fence', 'gate', 'balustrade', 'parapet', 'pitched_roof',
                            'wheelchair', 'quadruped'})

# Swivel office seats: a pedestal chair whatever its head noun ('executive armchair' drew a two-seat sofa, Doppelganger).
SWIVEL_WORDS = ('office', 'executive', 'swivel', 'desk', 'computer', 'gaming', 'task', 'operator')
SWIVEL_ARMCHAIRS = tuple(f'{w} armchair' for w in SWIVEL_WORDS)

CATEGORY_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Shelving is furniture whatever it holds ("bottle-shelves", "back-bar shelf"); a prop *on* a shelf is cut above.
    ('shelf', ('shelving', 'shelf', 'bookshelf', 'bookcase')),
    (SKIP_CATEGORY, ('laptop', 'mug', 'cup', 'teacup', 'saucer', 'bottle', 'whiskey glass',
                     'wine glass', 'pen', 'pencil', 'phone', 'smartphone', 'keyboard',
                     'clipboard', 'paper', 'binder', 'bowl', 'pan', 'jar', 'blanket',
                     'pillow', 'cushion', 'detector', 'remote', 'pill', 'medicine',
                     'hook', 'text', 'lettering', 'slot', 'sign', 'garland', 'string', 'headboard',
                     'glassware', 'tumbler', 'jug')),
    ('extinguisher', ('extinguisher',)),
    ('spool', ('spool', 'reel', 'coil')),
    # Wall decor before the wall/door/floor rules its labels mention.
    ('artwork', ('artwork', 'art', 'painting', 'picture', 'canvas', 'photo', 'framed',
                 'schematic', 'poster', 'tapestry', 'mirror', 'whiteboard', 'sculpture',
                 'installation', 'crucifix', 'icon')),
    ('monitor', ('monitor', 'screen', 'viewscreen', 'display', 'television', 'tv',
                 'holographic')),
    # Ceiling fixtures: the lamp model is a floor lamp.
    ('batten', ('batten', 'fluorescent', 'light strip', 'ceiling tube', 'ceiling light',
                'ceiling lamp', 'ceiling fixture', 'tube fixture', 'overhead light',
                'track light', 'track lighting', 'spotlight', 'downlight')),
    # Street lighting before the generic "light" rule turns it into a floor lamp.
    ('lamppost', ('lamppost', 'lamp post', 'light post', 'streetlight', 'street light', 'street lamp')),
    ('lamp', ('lamp', 'lantern', 'sconce', 'chandelier', 'light')),
    # a glazed wall is a window, not a wall ('panoramic window wall' drew as a solid slab, Doppelganger)
    ('window', ('window', 'skylight', 'glass pane', 'window wall', 'glass wall', 'glazed wall')),
    # Trunking is often described as running "above hatch"; the cable run,
    # not the hatch, is the object.
    ('tray', ('trunking', 'cable tray', 'cable ladder', 'duct')),
    ('panel', ('feature wall', 'accent wall', 'flower wall', 'backdrop')),
    # Railings and outdoor gates are built from their own runs, not as hinged room doors.
    ('balustrade', ('balustrade', 'banister', 'handrail', 'railing')),
    # A parapet is a solid low wall; drawn as balusters, the render stood stone columns on the roof (Sniper S1P1).
    ('parapet', ('parapet', 'breastwork')),
    ('balcony', ('balcony', 'mezzanine', 'gallery')),
    ('gate', ('gate',)),
    ('fence', ('fence', 'palisade', 'picket')),
    ('door', ('door', 'doorway', 'hatch', 'gateway', 'archway', 'arch', 'opening', 'portal')),
    ('pipe', ('pipe', 'conduit', 'vent')),
    # Human-sized figures and stands share the plinth-and-shaft column model.
    ('column', ('column', 'pillar', 'post', 'beam', 'pedestal', 'statue', 'bust',
                'mannequin', 'spacesuit', 'android', 'skeleton', 'robot', 'coat rack',
                'coat stand', 'barrel', 'cauldron', 'reactor')),
    ('vehicle', ('car', 'truck', 'van', 'bus', 'motorcycle', 'vehicle')),
    # Kitchen and bedroom casework before "table"/"counter" claim it.
    ('cabinet', ('nightstand', 'dresser', 'sideboard', 'credenza', 'media console',
                 'tv stand', 'minibar', 'fridge', 'refrigerator', 'freezer', 'stove',
                 'oven', 'cooker', 'sink', 'dishwasher', 'cooking station', 'galley',
                 'fireplace', 'speaker', 'clock', 'server rack', 'ups', 'converter',
                 'generator', 'machine')),
    ('crate', ('crate', 'carton', 'pallet', 'container', 'box')),
    ('platform', ('ramp',)),  # a "wheelchair access ramp" is a ramp
    ('wheelchair', ('wheelchair', 'wheel chair')),
    ('bench', ('bench',)),
    ('chair', ('chair', 'stool', 'seat', 'ottoman', *SWIVEL_ARMCHAIRS)),
    ('ladder', ('ladder', 'step ladder', 'stepladder')),
    # "Step" is a stair tread; a step stool was already claimed by the chair rule above.
    ('staircase', ('staircase', 'stairway', 'stair', 'step')),
    # A counter is a solid block with a worktop: cover, and nothing to see under it.
    ('counter', ('counter', 'countertop', 'bar')),
    ('table', ('table', 'desk', 'island', 'workbench', 'console', 'terminal', 'workstation')),
    ('shelf', ('rack',)),
    ('cabinet', ('cabinet', 'cupboard', 'locker', 'wardrobe', 'drawer', 'filing')),
    # a flower bed is planting, not furniture ('azalea-flowerbed' drew a bed, Dahl)
    ('hedge', ('flowerbed', 'flower bed')),
    ('bed', ('bed', 'mattress', 'cot', 'hammock')),
    ('sofa', ('sofa', 'couch', 'armchair', 'booth', 'loveseat')),
    ('tree', ('tree', 'palm', 'oak', 'willow', 'birch', 'pine', 'fir', 'cypress')),
    # outdoor furniture drawn open: a parasol is a pole and a canopy, a pool is water at ground level, never a block
    ('parasol', ('parasol', 'umbrella', 'sunshade')),
    ('pool', ('pool', 'swimming pool', 'pond')),
    # a building is the generic block whatever it houses ('bar-pavilion-facade' drew a bar counter, Dahl)
    (DEFAULT_CATEGORY, ('facade', 'building', 'pavilion')),
    ('hedge', ('hedge', 'shrubbery', 'topiary')),
    ('plant', ('plant', 'houseplant', 'bush', 'fern', 'flower')),
    ('patch', ('floor', 'deck', 'patch', 'stain', 'mark', 'debris', 'rubble',
               'threshold', 'graffiti', 'rug', 'carpet', 'doormat', 'mat',
               'roadway', 'road', 'crossroad', 'carriageway', 'asphalt', 'tarmac', 'cobblestone', 'cobbled', 'macadam')),
    ('curb', ('curb', 'kerb', 'gutter')),
    ('sidewalk', ('sidewalk', 'pavement', 'footpath', 'walkway', 'boardwalk', 'promenade', 'path')),
    # A sloped roof is a gable, not a slab: Opposite-Rooftop's pitched roof stood as a 2.5 m block behind the station.
    ('pitched_roof', tuple(f'{w} {m}roof' for w in ('pitched', 'gable', 'gabled', 'sloping', 'sloped', 'hipped')
                           for m in ('', 'slate ', 'tile ', 'tiled '))),
    ('panel', ('wall', 'partition', 'panel', 'breach', 'roof', 'span', 'ceiling',
               'edge', 'curtain', 'drape', 'shower', 'enclosure')),
    # Animals and narrative crowd zones get silhouettes, not boxes.
    ('quadruped', ('dog', 'cat', 'horse', 'puppy', 'kitten', 'hound', 'pony', 'stallion', 'mare',
                   'foal', 'cow', 'sheep', 'goat', 'pig', 'deer', 'lion', 'tiger', 'wolf', 'fox', 'bull', 'ox',
                   'rhino', 'rhinoceros', 'buffalo', 'bison', 'elephant', 'camel', 'donkey', 'mule', 'leopard',
                   'panther', 'cheetah', 'hyena', 'boar')),
    ('crowd_cluster', ('crowd', 'audience', 'spectator', 'onlooker', 'congregation', 'throng',
                       'gathering')),
    # Flat structures people stand on (landing, stage, terrace): grounded slabs, never pushed off.
    ('platform', ('landing', 'platform', 'stage', 'terrace', 'ramp', 'dais', 'podium', 'porch',
                  'stoop', 'veranda')),
    (DEFAULT_CATEGORY, WALKABLE),
    # Bare "entrance" names an opening only when nothing else did.
    ('door', ('entrance', 'hole')),
)

# Keyword overrides of the category defaults, first match wins (longer phrases
# first): (height_m, span_m, depth_m), None keeps the category value. Span and
# depth apply only to zero-footprint anchors.
KEYWORD_DIMS_M: tuple[tuple[str, tuple[float | None, float | None, float | None]], ...] = (
    ('coffee table', (0.45, 1.1, 0.6)),
    ('side table', (0.55, 0.5, 0.5)),
    ('bedside table', (0.55, 0.5, 0.4)),
    ('nightstand', (0.55, 0.5, 0.4)),
    ('console table', (0.8, 1.2, 0.35)),
    ('media console', (0.55, 1.6, 0.45)),
    ('tv stand', (0.55, 1.6, 0.45)),
    ('dresser', (0.85, 1.4, 0.5)),
    ('sideboard', (0.85, 1.8, 0.5)),
    ('bar stool', (0.75, None, None)),
    ('stool', (0.45, 0.4, 0.4)),
    ('bench', (0.45, 1.4, 0.4)),
    *((k, (1.1, 0.65, 0.65)) for k in SWIVEL_ARMCHAIRS),
    ('armchair', (0.85, 0.9, 0.9)),
    ('bar', (1.05, None, None)),
    ('counter', (0.92, None, None)),
    ('island', (0.92, 1.8, 0.9)),
    ('wine fridge', (0.85, 0.6, 0.6)),
    ('fridge', (1.8, 0.8, 0.7)),
    ('refrigerator', (1.8, 0.8, 0.7)),
    ('sink', (0.9, 0.8, 0.6)),
    ('stove', (0.9, 0.8, 0.6)),
    ('oven', (0.9, 0.6, 0.6)),
    ('dishwasher', (0.9, 0.6, 0.6)),
    ('fireplace', (1.1, 1.6, 0.5)),
    ('speaker', (1.0, 0.3, 0.35)),
    ('clock', (2.0, 0.5, 0.35)),
    ('double door', (None, 1.6, None)),
    ('full length mirror', (1.9, 0.6, 0.05)),
    ('mirror', (0.9, 0.7, 0.05)),
    ('whiteboard', (1.0, 1.5, 0.05)),
    ('tapestry', (1.8, 1.4, 0.03)),
    ('bust', (1.5, 0.4, 0.4)),
    ('pedestal', (1.1, 0.4, 0.4)),
    ('coat rack', (1.8, 0.45, 0.45)),
    ('barrel', (0.9, 0.6, 0.6)),
    ('cauldron', (0.6, 0.6, 0.6)),
    ('mannequin', (1.75, 0.45, 0.35)),
    ('spacesuit', (1.8, 0.6, 0.4)),
    ('android', (1.8, 0.5, 0.3)),
    ('skeleton', (1.8, 0.5, 0.3)),
    ('bunk bed', (1.7, None, None)),
    ('floor lamp', (1.6, 0.4, 0.4)),
    ('table lamp', (0.5, 0.3, 0.3)),
    ('bedside lamp', (0.5, 0.3, 0.3)),
    # Quadrupeds: height, body width, body length. The builder keeps these proportions.
    ('horse', (1.6, 0.7, 2.4)),
    ('pony', (1.2, 0.55, 1.8)),
    ('stallion', (1.7, 0.7, 2.5)),
    ('dog', (0.6, 0.35, 0.9)),
    ('puppy', (0.35, 0.25, 0.5)),
    ('hound', (0.7, 0.35, 1.1)),
    ('cat', (0.3, 0.22, 0.55)),
    ('kitten', (0.2, 0.16, 0.35)),
    ('lion', (1.1, 0.5, 2.0)),
    ('tiger', (1.0, 0.5, 2.2)),
    ('bull', (1.5, 0.8, 2.6)),
    ('rhino', (1.7, 1.0, 3.6)),
    ('rhinoceros', (1.7, 1.0, 3.6)),
    ('elephant', (3.0, 1.6, 5.0)),
)

DEFAULT_HEIGHT_M: dict[str, float] = {
    'extinguisher': 0.55,
    'spool': 0.50,
    'monitor': 0.45,
    'batten': 0.10,
    'lamp': 0.60,
    'window': 1.20,
    'door': 2.10,
    'pipe': 0.15,
    'tray': 0.15,
    'column': 2.60,
    'vehicle': 1.50,
    'crate': 0.60,
    'chair': 0.90,
    'table': 0.75,
    'counter': 1.00,
    'shelf': 1.90,
    'cabinet': 1.80,
    'bed': 0.55,
    'sofa': 0.85,
    'plant': 1.00,
    'artwork': 0.80,
    'patch': 0.04,
    'panel': 2.40,
    'staircase': 2.70,
    'platform': 0.60,
    'ladder': 2.40,
    'balustrade': 1.05,
    'parapet': 1.0,
    'pitched_roof': 2.5,
    'balcony': 1.10,
    'tree': 5.00,
    'parasol': 2.40,
    'pool': 0.10,
    'hedge': 1.20,
    'lamppost': 4.00,
    'bench': 0.90,
    'fence': 1.20,
    'gate': 1.60,
    'wheelchair': 1.00,
    'curb': 0.15,
    'sidewalk': 0.15,
    'quadruped': 0.80,
    'crowd_cluster': 1.70,
    DEFAULT_CATEGORY: 0.60,
}

# Footprint (span, depth) in metres for anchors saved with width_x = depth_y = 0;
# literal sizes render as 5 cm posts. Span runs along the wall for WALL_MOUNTED.
DEFAULT_FOOTPRINT_M: dict[str, tuple[float, float]] = {
    'extinguisher': (0.2, 0.2), 'spool': (0.5, 0.5), 'monitor': (1.0, 0.08),
    'batten': (1.2, 0.3), 'lamp': (0.45, 0.45), 'window': (1.4, 0.1),
    'door': (0.9, 0.1), 'pipe': (0.15, 1.0), 'tray': (0.3, 1.0),
    'column': (0.45, 0.45), 'vehicle': (1.8, 4.5), 'crate': (0.6, 0.6),
    'chair': (0.55, 0.55), 'table': (1.2, 0.8), 'counter': (1.8, 0.6), 'shelf': (1.0, 0.4),
    'cabinet': (0.8, 0.5), 'bed': (1.6, 2.0), 'sofa': (2.0, 0.9),
    'plant': (0.5, 0.5), 'artwork': (1.2, 0.06), 'patch': (2.0, 1.4),
    'panel': (1.0, 0.1), 'staircase': (1.4, 3.0), 'platform': (1.6, 1.2), 'ladder': (0.5, 0.18),
    'balustrade': (2.0, 0.16), 'parapet': (3.0, 0.3), 'pitched_roof': (8.0, 6.0), 'balcony': (2.4, 1.2), 'tree': (1.6, 1.6),
    'parasol': (2.2, 2.2), 'pool': (4.0, 8.0), 'hedge': (2.0, 0.5), 'lamppost': (0.3, 0.3), 'bench': (1.6, 0.6),
    'fence': (3.0, 0.16), 'gate': (1.2, 0.16), 'wheelchair': (0.7, 1.1),
    'curb': (4.0, 0.4), 'sidewalk': (4.0, 1.6), 'quadruped': (0.35, 0.9),
    'crowd_cluster': (2.5, 2.5), DEFAULT_CATEGORY: (0.4, 0.4),
}

# A footprint below this share of the room on both axes counts as none: the sketch gives it the category's size.
ZERO_FOOTPRINT = 0.02

# Zero-footprint anchors of these sit on their nearest wall, span along it.
WALL_MOUNTED = frozenset({'door', 'window', 'artwork', 'panel', 'monitor', 'shelf'})

# Objects whose base sits on the floor; their anchor `z` is ignored because
# extraction often reports a visual height rather than a physical centre.
FLOOR_STANDING = frozenset({
    'vehicle', 'crate', 'chair', 'table', 'counter', 'shelf', 'cabinet', 'bed', 'sofa',
    'plant', 'column', 'spool', 'door', 'staircase', 'platform', 'ladder', 'balustrade', 'parapet',
    'tree', 'parasol', 'pool', 'hedge', 'lamppost', 'bench', 'fence', 'gate', 'wheelchair', 'curb',
    'sidewalk', 'quadruped', 'crowd_cluster',
})

CATEGORY_HEX: dict[str, str] = {
    'extinguisher': '#c0392b',
    'spool': '#d35400',
    'monitor': '#2c3e50',
    'batten': '#f1c40f',
    'lamp': '#f39c12',
    'window': '#aed6f1',
    'door': '#8d6e63',
    'pipe': '#7f8c8d',
    'tray': '#95a5a6',
    'column': '#6d7b86',
    'vehicle': '#a39b8f',  # neutral: a red car read as part of a mannequin of the scene's palette (Sevens S2)
    'crate': '#b9770e',
    'chair': '#16a085',
    'table': '#a0522d',
    'counter': '#7b4a2a',
    'shelf': '#5d6d7e',
    'cabinet': '#7d8c3a',
    'bed': '#8e6e95',
    'sofa': '#3b7a57',
    'plant': '#27ae60',
    'artwork': '#8e6bbf',
    'patch': '#aab2b8',
    'panel': '#bcc3c8',
    'partition': '#a8a29a',
    'staircase': '#8d7b68',
    'platform': '#b9a78d',
    'ladder': '#b08d57',
    'balustrade': '#c9b79c',
    'parapet': '#a5715a',
    'pitched_roof': '#6e7680',
    'balcony': '#a68a64',
    'tree': '#2f7d32',
    'parasol': '#d4a017',
    'pool': '#4fa3c7',
    'hedge': '#4f8a3d',
    'lamppost': '#4a4a4a',
    'bench': '#8b5a2b',
    'fence': '#9c8b7a',
    'gate': '#6f6f6f',
    'wheelchair': '#3f6f8f',
    'curb': '#b0b0a8',
    'sidewalk': '#c2c2ba',
    'quadruped': '#7a5c3e',
    'crowd_cluster': '#8a8f94',
    DEFAULT_CATEGORY: '#9aa0a6',
}

ANCHOR_CATEGORIES: tuple[str, ...] = tuple(
    sorted((set(DEFAULT_HEIGHT_M) & set(CATEGORY_HEX)) | {SKIP_CATEGORY})
)


_PLURAL_ES = ('ches', 'shes', 'sses', 'xes')
# "to" is not a link: "floor-to-ceiling window", "archway-to-living-room". "and" is: a group is
# named after its first member ("table-and-chairs" is a table).
_LINKS = frozenset({'on', 'over', 'above', 'under', 'below', 'near', 'by', 'beside',
                    'behind', 'beyond', 'with', 'and'})
# Where a thing is, unless it is the thing itself: "wall-crucifix" hangs on a wall, "back-wall" is one.
_PLACE_WORDS = frozenset({'wall', 'ceiling', 'floor'})


def _singular(token: str) -> str:
    if len(token) <= 3 or not token.endswith('s') or token.endswith('ss'):
        return token
    if token.endswith('ves'):
        return token[:-3] + 'f'
    return token[:-2] if token.endswith(_PLURAL_ES) else token[:-1]


@functools.lru_cache(maxsize=4096)
def _normalise(text: str) -> str:
    """Head phrase: singular tokens up to the first linking preposition."""
    tokens = [_singular(t) for t in re.findall(r'[a-z0-9]+', (text or '').lower())]
    cut = next((i for i, t in enumerate(tokens) if i and t in _LINKS), len(tokens))
    return ' ' + ' '.join(tokens[:cut]) + ' '


def _texts(obj: dict) -> list[str]:
    return [_normalise(str(obj.get(key) or '')) for key in ('id', 'label')]


def _match(text: str, keyword: str) -> bool:
    return text.endswith(f' {keyword} ') if keyword in _PLACE_WORDS else f' {keyword} ' in text


# Standing places named by their last word ("barman-behind-counter-spot") are zones, never furniture.
SPOT_WORDS = frozenset({'spot', 'stance', 'position', 'zone', 'area'})


# An outdoor edge camera stands in a facade, cut away as a room's wall (room_sketch._edge_cut)
FACADE = re.compile(r'\b(facades?|façades?|buildings?|storefronts?|shopfronts?)\b')


# a facade word after these places a thing by the facade: 'Janet's table against facade' is a table (Sevens S3P5 drew
# it as a 16 m slab on the building line, and Janet and Stanton sat at no table)
_BY_FACADE = re.compile(r'\b(?:against|by|beside|near|under|along|at|on|before|outside|in front of)\s+(?:the\s+|a\s+)?$')


def is_facade(obj: dict) -> bool:
    text = f"{obj.get('id', '')} {obj.get('label', '')}".lower()
    return any(not _BY_FACADE.search(text[:m.start()]) for m in FACADE.finditer(text))


def is_spot(obj: dict) -> bool:
    """A standing place, never furniture: its last word a spot word, or a view's camera ('view-primary', which
    Sevens.07's arena plan drew as a box in front of its own lens)."""
    words = re.findall(r'[a-z0-9]+', str(obj.get('id') or '').lower())
    return bool(words) and (words[-1] in SPOT_WORDS or words[0] == 'view' and len(words) > 1)


# A cabin people stand in: a plain 'booth' stays restaurant seating, a 'phone booth' is no phone, a 'lift car' no car
_CABIN_PHRASE = (r'(?:\b(?:(?:tele)?phone|ticket|toll|photo|voting|polling|sentry|guard|police|shower|changing|fitting)'
                 r'(?: [a-z]+)? (?:booth|box|cabin|cubicle|stall)|\bkiosk|\bconfessional|\b(?:lift|elevator) car)')
_CABIN = re.compile(_CABIN_PHRASE + r'(?: (?:row|bank|line|pair|block))? $')  # the head, a collective after it
_OF_CABIN = re.compile(_CABIN_PHRASE + r'(?= )')  # before the head: 'phone-booth-door' is a door, not a phone


def is_cabin(obj: dict) -> bool:
    """A booth, cubicle, kiosk or lift car people stand in (furnishing_rules.CABIN): its custom_shape draws its walls."""
    return any(_CABIN.search(t) for t in _texts(obj))


_NAMED_ANYWHERE = 2  # shelving, then props: anywhere in the name ('pepper-strings-curtain' is strings, not a curtain)


def classify_object(obj: dict) -> str:
    if is_spot(obj):
        return SKIP_CATEGORY
    explicit = obj.get('category')
    if isinstance(explicit, str) and explicit in ANCHOR_CATEGORIES:
        return explicit
    if is_cabin(obj):
        return DEFAULT_CATEGORY
    # a "passage" with a stated mechanism is a door
    return _named_category(*_texts(obj)) or ('door' if obj.get('opens') else DEFAULT_CATEGORY)


@functools.lru_cache(maxsize=4096)  # a sketch spec asks dozens of times per object
def _named_category(*texts: str) -> str | None:
    """The category the id, else the label, names (both normalised); None when neither names one."""
    for text in (_OF_CABIN.sub('cabin', t) for t in texts):
        # the head noun, the last keyword, names it ('light-leather-sofa' was a floor lamp, WWIMF); on a tie, the
        # earlier rule and its longer phrase ('light post' over 'post', 'ceiling light' over 'light')
        hits = [(text.rindex(f' {k} ') + len(k), -i, category) for i, (category, keywords) in enumerate(CATEGORY_RULES)
                for k in keywords if _match(text, k)]
        if first := [h for h in hits if -h[1] < _NAMED_ANYWHERE]:
            return max(first, key=lambda h: h[1])[2]
        if hits := [h for h in hits if -h[1] < len(CATEGORY_RULES) - 1] or hits:  # bare 'entrance': nothing else
            return max(hits)[2]
    return None


# a row's count in words: digits are sizes ("0.6 m wide chairs"), and a count past punctuation counts something else
_COUNT_WORDS = {'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8}


def count_before(noun: str, text: str) -> int:
    """How many the text counts before naming them: 'Three heavy ... swivel operator chairs' → 3; 0 if unsaid."""
    m = re.search(rf"\b({'|'.join(_COUNT_WORDS)})(?:\s+[\w-]+){{0,8}}?\s+{noun}\b", text or '', re.I)
    return _COUNT_WORDS[m[1].lower()] if m else 0


def row_count(obj: dict) -> int:
    """Chairs in one plural chair anchor ('operator-chairs', notes 'Three ... chairs' → 3); 0 for anything else."""
    noun = re.split(r'[^a-z0-9]+', str(obj.get('id') or '').lower())[-1]
    if _singular(noun) == noun or classify_object(obj) != 'chair':
        return 0
    return count_before(noun, ' '.join(str(obj.get(k) or '') for k in ('notes', 'description', 'label')))


# Seating in rows stepped up away from what it faces: 'eight raked tiers rising toward the entrance' (Eagan's lecture
# theatre was two flat 0.95 m boxes, Martin seated on the floor in the aisle)
_RAKED = re.compile(r'\b(?:raked|tiered|stepped|rising|amphitheat\w*|stadium)\b', re.I)
_TIER_COUNT = re.compile(r'\b(\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty)'
                         r'(?:\s+[\w-]+){0,2}?\s+(?:tiers|rows)\b', re.I)
# A block in rows stating no rise rises as its kind: the first match wins ('cinema auditorium', 'lecture theatre')
_KIND_RISES = ((re.compile(r'\b(?:cinema|movie)', re.I), CINEMA_RISE_M),
               (re.compile(r'\blecture', re.I), RAKE_RISE_M),
               (re.compile(r'\b(?:theat(?:re|er)|opera|concert)', re.I), THEATRE_RISE_M),
               (re.compile(rf'{_RAKED.pattern}|\bauditorium', re.I), RAKE_RISE_M))
_MORE_WORDS = {'nine': 9, 'ten': 10, 'eleven': 11, 'twelve': 12, 'fifteen': 15, 'twenty': 20}


def tiers(obj: dict) -> tuple[int, float]:
    """(rows, rise per row in metres) of a seating block: its `tiers` and `tier_rise_m`, else what its notes count
    ('eight raked tiers') and its kind's rise (_KIND_RISES; flat pews: 0); (0, 0.0) for anything not rows of seats."""
    if classify_object(obj) not in ('chair', 'bench', 'sofa'):
        return 0, 0.0
    text = ' '.join(str(obj.get(k) or '') for k in ('label', 'notes', 'description'))
    rows = obj.get('tiers')
    if not isinstance(rows, int) or rows < 2:
        m = _TIER_COUNT.search(text)
        word = m and m[1].lower()
        rows = int(word) if word and word.isdigit() else _COUNT_WORDS.get(word) or _MORE_WORDS.get(word) or 0
    steps = _shape_steps(obj)
    if rows < 2 and steps:
        return steps
    if rows < 2:
        return 0, 0.0
    rise = obj.get('tier_rise_m')
    if not (isinstance(rise, (int, float)) and rise >= 0):
        rise = steps[1] if steps else next((r for kind, r in _KIND_RISES if kind.search(text)), 0.0)
    return rows, float(rise)


def _shape_steps(obj: dict) -> tuple[int, float] | None:
    """(rows, rise) of a custom shape built as steps: a part repeated `count` times, each `dz` higher (Sevens S5: the
    arena's 'folding seats on concrete tiers', six 1.8 m steps, named no count, sat its pair inside the concrete)."""
    ops = ((obj.get('custom_shape') or {}).get('operations')) or []
    return next(((int(op['count']), float(op['dz'])) for op in ops
                 if isinstance(op.get('count'), int) and op['count'] >= 2
                 and isinstance(op.get('dz'), (int, float)) and op['dz'] >= _STEP_RISE_M), None)


_STEP_RISE_M = 0.15  # a step this high is a row one sits on; 2 cm steps are a chair's moulding


def is_ring(obj: dict) -> bool:
    """Stands all around an arena or ring: rows (`tiers`) facing inward (facing_degrees_y unset or < 0) around an
    opening `inner_x` x `inner_y`, shares of the block (raked_floor.ringed takes it from the arena floor)."""
    deg = obj.get('facing_degrees_y')
    return (bool(tiers(obj)[0]) and not (isinstance(deg, (int, float)) and deg >= 0)
            and all(isinstance(v := obj.get(k), (int, float)) and 0 < v < 1 for k in ('inner_x', 'inner_y'))
            and all(isinstance(v := obj.get(k), (int, float)) and v > 0 for k in ('width_x', 'depth_y')))


_OVAL = re.compile(r'\b(?:round|circular|oval|elliptical|circus|amphitheat(?:er|re)|colosseum|bullring|big top)\b')


def is_oval(obj: dict) -> bool:
    """A ring's rows run around an ellipse: its ring_shape, else its words (a boxing ring is square)."""
    if (shape := obj.get('ring_shape')) in ('rect', 'oval'):
        return shape == 'oval'
    return bool(_OVAL.search(' '.join(str(obj.get(k) or '') for k in ('label', 'notes', 'description')).lower()))


BACKLESS_WORDS = ('stool', 'ottoman', 'pouf', 'pouffe', 'hassock', 'footstool')


def is_backless(obj: dict) -> bool:
    """A seat with no back (a stool, an ottoman, a pouf): drawn as a padded block, and its sitter faces whom they look
    at rather than the way the seat is set (Learning S3: Father on the ottoman faced the window, not Martin)."""
    return classify_object(obj) == 'chair' and any(f' {w} ' in t for t in _texts(obj) for w in BACKLESS_WORDS)


def is_swivel(obj: dict) -> bool:
    """A chair named an office, desk or swivel one: the sketch draws it on a five-star pedestal."""
    return classify_object(obj) == 'chair' and any(f' {w} ' in t for t in _texts(obj) for w in SWIVEL_WORDS)


_ARMLESS_RE = re.compile(r'\b(?:no armrests?|without armrests?|armless)\b', re.I)
_ENCLOSED_DESK_RE = re.compile(r'\b(?:control (?:desk|console|panel)|console)\b', re.I)


def is_armless(obj: dict) -> bool:
    """An office or operator chair explicitly described without armrests."""
    blob = ' '.join(str(obj.get(k) or '') for k in ('id', 'label', 'notes', 'description'))
    return classify_object(obj) == 'chair' and bool(_ARMLESS_RE.search(blob))


def is_enclosed_desk(obj: dict) -> bool:
    """An industrial control desk/console with a solid housing to the floor (keeps 'table' category for plan reach)."""
    blob = f"{obj.get('id') or ''} {obj.get('label') or ''}".lower().replace('-', ' ')
    return classify_object(obj) == 'table' and 'console table' not in blob and bool(_ENCLOSED_DESK_RE.search(blob))


def _walkable_text(obj: dict) -> str | None:
    """The id or label naming a walkable structure; a generic object's only as its last word: 'centre-stage-microphone'
    and 'church-steps-post' stand on a stage and by steps, they are none."""
    kind = classify_object(obj)
    if kind in WALKABLE_CATEGORIES:
        return next((t for t in _texts(obj) if any(_match(t, k) for k in WALKABLE)), None)
    return next((t for t in _texts(obj) if t.endswith(tuple(f' {k} ' for k in WALKABLE))),
                None) if kind == DEFAULT_CATEGORY else None


_DECK_SHARE = 0.8  # a box this much of a custom platform's largest is its deck, not a post or a rail


def _deck_top_m(obj: dict, height: float) -> float:
    """Top of a platform's deck in its custom shape, under the rails its height counts (a tree house's 2.5 m deck in a
    3.1 m platform); its height without one."""
    boxes = [(float(op.get('w') or 0) * float(op.get('d') or 0), float(op.get('z') or 0) + float(op.get('h') or 0))
             for op in (obj.get('custom_shape') or {}).get('operations') or [] if op.get('type') == 'box']
    widest = max((area for area, _ in boxes), default=0)
    return min(height, max(top for area, top in boxes if area >= _DECK_SHARE * widest)) if widest else height


def is_sloped(obj: dict) -> bool:
    """Stairs or a ramp: what one stands on rises along it."""
    if classify_object(obj) == 'staircase':
        return True
    return any(_match(text, k) for k in _SLOPED) if (text := _walkable_text(obj)) else False


# actors only: a bird-bath is none; no word that is also a hero's name (Hawk, Colt)
_ANIMALS_M = {
    **dict.fromkeys(('squirrel', 'rat', 'rabbit', 'hare', 'bird', 'parrot', 'pigeon', 'chicken', 'turkey', 'turtle'),
                    (0.12, 0.35, 0.2)),
    **dict.fromkeys(('horse', 'mare', 'stallion', 'gelding'), (0.7, 2.4, 2.1)),  # to the top of the head
    'calf': (0.4, 1.3, 0.95), 'hog': (0.5, 1.6, 0.9),
}
BACK = 0.72  # share of an animal's height its back is at (`bodies._quadruped`)


def animal_size_m(name: str) -> tuple[float, float, float] | None:
    """(width, length, height) of an animal actor its name says ('Lion', 'Bull'): sketched four-legged, not as a
    mannequin (Sevens.07 S5P6 drew the Lion standing up); None for anyone else. Its last word names it: a Dog-Walker
    is a person."""
    item = {'id': re.split(r'[-\s]+', name.strip())[-1]}
    if size := _ANIMALS_M.get(item['id'].lower()):
        return size
    if classify_object(item) != 'quadruped':
        return None
    h, w, d = keyword_dims_m(item)
    (fw, fd), fh = DEFAULT_FOOTPRINT_M['quadruped'], DEFAULT_HEIGHT_M['quadruped']
    return w or fw, d or fd, h or fh


def is_aerial(obj: dict) -> bool:
    """A wire walked high up, whatever category the plan gave it (Sevens.07: its cable a 'pipe')."""
    return any(map(_AERIAL.search, _texts(obj)))


def walkable_floor_m(obj: dict, along: float = 0.5) -> float | None:
    """Height a person standing on this structure (stairs, landing, stage) stands at; None when it is not one.
    along: the share of a sloped flight climbed from its foot (mid-flight by default)."""
    if classify_object(obj) not in WALKABLE_CATEGORIES and _walkable_text(obj) is None and not is_aerial(obj):
        return None
    h = obj.get('height_m')
    height = float(h) if isinstance(h, (int, float)) and h > 0 else 0.0
    if is_sloped(obj):
        return height * min(1.0, max(0.0, along))
    return _deck_top_m(obj, height) if classify_object(obj) == 'platform' else height


# ground dug out: drawn as a dark hollow in the floor, never as a block on it
_SUNKEN = re.compile(r' (?:ravine|gully|ditch|trench|pit|grave|crater|hollow) ')


def is_sunken(obj: dict) -> bool:
    return classify_object(obj) == 'patch' and any(map(_SUNKEN.search, _texts(obj)))


_MOUND = re.compile(r'^(?!.* (?:roof|tent|house|hut|cabin|barn)).* (?:ridge|embankment|berm|dune|knoll|hillock|hill|hillside|hilltop|bluff|(?:earth|ravine|river|sand) bank) ')


def is_mound(obj: dict) -> bool:
    """Raised ground, stood on and never pushed off. Its custom shape says it, not its name: 'fallen-oak-trunk-right-ridge'
    is a log, 'Rear Left Embankment Facade' a house."""
    shape = obj.get('custom_shape')
    return isinstance(shape, dict) and classify_object(obj) == DEFAULT_CATEGORY \
        and bool(_MOUND.search(_normalise(shape.get('shape') or '')))


_PERCH = re.compile(r' (?:boulders?|rocks?|outcrops?|ledges?|haystacks?|hay ?bales?) ')


def is_perch(obj: dict) -> bool:
    """A solid people stand by or hide behind, and stand or sit on top of only when placed `on` it."""
    return (kind := classify_object(obj)) == 'crate' or kind == DEFAULT_CATEGORY and not is_mound(obj) \
        and any(map(_PERCH.search, _texts(obj)))


def keyword_dims_m(obj: dict) -> tuple[float | None, float | None, float | None]:
    """(height, span, depth) override for the first keyword the id, else label, names."""
    for text in _texts(obj):
        for keyword, dims in KEYWORD_DIMS_M:
            if _match(text, keyword):
                return dims
    return None, None, None


def srgb_hex_to_linear(hex_color: str) -> list[float]:
    value = hex_color.lstrip('#')
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            for c in channels]


def partition_pieces(center: list[float], size: list[float], width_m: float, depth_m: float,
                     room_h: float) -> list[tuple[list[float], list[float]]]:
    """(centre, size) in metres of the partition a door off every wall stands in: wall to wall along its run either
    side of it, and over it to the ceiling. An enfilade's portal mid-room was drawn as a solid block on the axis
    (Amontillado palazzo suites). None for a door on a wall or a hatch."""
    (x, y, z), (sx, sy, sz) = center, size
    if min(x, width_m - x, y, depth_m - y) <= WALL_TOL_M or sz < _DOORWAY_MIN_H_M:
        return []
    along_x = sx >= sy
    mid, run, span = (x, sx, width_m) if along_x else (y, sy, depth_m)
    thick, top = max(min(sx, sy), 0.1), z + sz / 2
    pieces = []
    for lo, hi, z0 in ((0.0, mid - run / 2, 0.0), (mid + run / 2, span, 0.0), (mid - run / 2, mid + run / 2, top)):
        if hi - lo < 0.05 or room_h - z0 < 0.05:
            continue
        c, length = (lo + hi) / 2, hi - lo
        pieces.append(([c, y, (z0 + room_h) / 2] if along_x else [x, c, (z0 + room_h) / 2],
                       [length, thick, room_h - z0] if along_x else [thick, length, room_h - z0]))
    return pieces


def door_opens(obj: dict) -> str:
    """The stated door mechanism; 'none' for an archway, portal or bare opening that states none."""
    return obj.get('opens') or ('none' if any(f' {w} ' in t for t in _texts(obj) for w in _LEAFLESS) else '')

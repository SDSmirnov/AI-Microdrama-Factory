"""Seat ids of a car, and the seat or kind of vehicle a text names."""
import re


SEATS = ('driver', 'front-passenger', 'rear-left', 'rear-center', 'rear-right',
         'third-left', 'third-center', 'third-right')
SIDE_SEATS = tuple(s for s in SEATS if not s.endswith('center'))
# The first vehicle noun a description names is the vehicle ('a sedan parked by the bus stop' is a sedan). 'walk-in':
# people walk an aisle between rows, so casting makes its inside a room; no car cabin either (a ship or
# spaceship is rooms of its own, a bulldozer one operator's seat): 'none'. Neither gets car blocking.
_BODY_WORDS = tuple((key, re.compile(rf'\b(?:{words})s?\b')) for key, words in (
    ('pickup', r'pick-?up'),
    ('truck', r'truck|lorry|semi-truck|semi-trailer|tractor[- ]trailer|big rig|18-wheeler|kamaz'),
    ('minivan', r'minivan|people carrier|van'),
    ('suv', r'suv|crossover|jeep|land cruiser|escalade|range rover|g-wagon'),
    ('sedan', r'sedan|saloon|hatchback|coupe|coupé|convertible|cabriolet|limousine|limo|taxi|station wagon|'
              r'estate car|(?:police|patrol|squad) cruiser|car|automobile|taxicab|'  # 'cab' a taxi, not a truck's or a pickup's
              r'(?<!single[- ])(?<!regular[- ])(?<!double[- ])(?<!crew[- ])(?<!extended[- ])cab(?! of|[- ]?over)'),
    # a phrase starts before the generic word inside it: 'route taxi' (a marshrutka) is no taxi, 'shuttle bus' no shuttle
    ('walk-in', r'(?:passenger|dining|sleeping|sleeper|rail|train|tram|trolley|subway|metro|baggage) car|train|'
                r'carriage|railcar|wagon|tram|tramcar|streetcar|trolleycar|trolleybus|subway|metro|bus|minibus|omnibus|'
                r'double-decker|marshrutka|(?:fixed-)?route taxi|shuttle bus|coach|airliner|(?:private|business|passenger|corporate) jet|aircraft|airplane|plane'),
    ('none', r'locomotive|ship|boat|yacht|ferry|freighter|tanker|submarine|spaceship|starship|battleship|cruiser|'
           r'space shuttle|helicopter|bulldozer|excavator|tractor|tank|motorcycle|motorbike|bike|scooter|cart|sled|sleigh|'
           # a cockpit's one or two seats, no aisle
           r'(?:single-seat|two-seat|single-engine|fighter|rocket(?:-powered)?|experimental|aerobatic|stunt|training|'
           r'trainer|spy|reconnaissance)(?: [\w-]+){0,2} (?:plane|airplane|aircraft|jet)|jet(?![- ](?:black|powered|engine))|'
           r'biplane|glider|spacecraft|spaceplane|space capsule|orbiter|'
           # a cabin or car on a rail, a cable or a rope
           r'roller ?coaster(?: car)?|cable car|gondola|(?:elevator|lift) car|'
           # drawn by animals, open or boarded by a step
           r'horse[- ]drawn [\w-]+|stagecoach|buckboard|buggy|chuckwagon|(?:mud|open|covered|farm|hay) wagon'),
))
# modifiers of the body a noun named
_BODY_VARIANTS = (('suv', 'suv3', re.compile(r'third[- ]row|three-row|3-row|7-seat|seven-seat|8-seat')),
                  ('pickup', 'pickup1', re.compile(r'single[- ]cab|regular[- ]cab|two-door')))
_OUTSIDE = re.compile(r'\b(outside|sidewalk|curb|street|on the road)\b')
_SEAT_PATTERNS = (
    ('third-center', r'third[- ]row.*(middle|cent(er|re))|(middle|cent(er|re)).*third[- ]row'),
    ('third-left', r'third[- ]row.*left|left.*third[- ]row'),
    ('third-right', r'third[- ]row.*right|right.*third[- ]row'),
    ('rear-center', r'(middle|cent(er|re)) of the (rear|back)|(rear|back)[- ](middle|cent(er|re))|(middle|cent(er|re)) (rear|back) seat'),
    ('rear-driver-side', r'(rear|back)\b[^.;]*driver|behind the driver'),
    ('rear-passenger-side', r'(rear|back)\b[^.;]*passenger|behind the (front )?passenger'),
    ('rear-left', r'(rear|back)[- ]left|left (rear|back)'),
    ('rear-right', r'(rear|back)[- ]right|right (rear|back)'),
    ('rear-kerb-side', r'\b(rear|back) (bench|seat)'),  # no side said: the kerb one, boarded from the sidewalk
    ('driver', r"driver'?s? seat|behind the wheel"),
    ('front-passenger', r'(front[- ])?passenger seat|shotgun|front[- ]passenger'),
)


def infer_seat(text: str | None, side: str = 'lhd') -> str | None:
    if not text:
        return None
    if text in SEATS:
        return text
    low = text.lower()
    if _OUTSIDE.search(low) and 'seat' not in low:
        return None
    return _seat_in(low, side)


def _seat_in(low: str, side: str) -> str | None:
    for seat, pattern in _SEAT_PATTERNS:
        if re.search(pattern, low):
            if seat == 'rear-driver-side':
                return 'rear-left' if side == 'lhd' else 'rear-right'
            if seat in ('rear-passenger-side', 'rear-kerb-side'):
                return 'rear-right' if side == 'lhd' else 'rear-left'
            return seat
    return None


def vehicle_kind(text: str) -> str | None:
    """What the first vehicle noun in text names: a BODIES key, 'walk-in', 'none' (no car cabin), or None (no
    vehicle named)."""
    text = text.lower()
    hits = [(m.start(), i, key) for i, (key, word) in enumerate(_BODY_WORDS) if (m := word.search(text))]
    if not hits:
        return None
    key = min(hits)[2]
    return next((variant for base, variant, words in _BODY_VARIANTS if key == base and words.search(text)), key)

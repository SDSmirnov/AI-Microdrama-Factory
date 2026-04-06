"""One mannequin colour per person, the same in a room and in a car."""
import zlib

# Distinct from the grey cabin; a person's colour is hashed from their name (palette).
MANNEQUIN_COLORS = (
    ('red', '#d62828'), ('blue', '#1d6fd6'), ('yellow', '#f2c400'), ('green', '#2a9d3f'),
    ('magenta', '#c2188f'), ('cyan', '#10a5b8'), ('orange', '#ef7d10'), ('purple', '#6a3fc1'),
)
_DISTINCT = [c for c in MANNEQUIN_COLORS if c[0] in ('red', 'blue', 'yellow', 'magenta')]  # no furniture green
_REST = [c for c in MANNEQUIN_COLORS if c not in _DISTINCT]


def palette(names, shown=()) -> dict[str, tuple[str, str]]:
    """Name → (colour, hex) hashed from the name; one set of names (a scene's cast) gives every panel the same colours,
    in a room and in a car alike. A cast past the 8 colours repeats them: of the people `shown` in one frame, a later
    one sharing a colour takes one the frame has free (Sevens.07 S5P11: Frelaine, the Woman-Spectator, both blue)."""
    out = {}
    for name in sorted(names):
        start = zlib.crc32(name.encode()) % len(_DISTINCT)
        probe = _DISTINCT[start:] + _DISTINCT[:start] + _REST
        out[name] = next((c for c in probe if c not in out.values()), probe[0])
    taken = []
    for name in sorted(n for n in shown if n in out):
        if out[name] in taken:
            out[name] = next((c for c in MANNEQUIN_COLORS if c not in taken), out[name])
        taken.append(out[name])
    return out

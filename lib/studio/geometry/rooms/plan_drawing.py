"""The floor plan drawn as a PNG."""
import math
import textwrap

from PIL import Image, ImageDraw, ImageFont

from lib.studio.geometry.rooms.floor_walk import NOT_OBSTACLES, _footprint
from lib.studio.geometry.rooms.plan_shapes import _leaves, _num
from lib.studio.geometry.rooms.room_models import CATEGORY_HEX

TURN = {'ajar': 30.0, 'open': 90.0, 'folded': 172.0}


def _font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def render_plan_png(spec: dict, anchors: dict, path, title: str = '', issues=()) -> None:
    """Top-down plan for people: far wall at the top, image-left on the left, ids as labels, camera wedge."""
    w, d, _ = spec['room_m']
    scale = 800 / max(w, d)
    m, chars = 60, round(w * scale / 7)  # the default font lacks dashes and Cyrillic; long issues wrap
    lines = [line for i in issues for line in textwrap.wrap('! ' + i.replace('–', '-').encode('ascii', 'replace')
                                                             .decode(), chars, subsequent_indent='  ')]
    footer = 22 * (len(lines) + 1)
    img = Image.new('RGB', (round(w * scale) + 2 * m, round(d * scale) + 2 * m + footer), 'white')
    draw = ImageDraw.Draw(img)
    small, big = _font(13), _font(16)

    def px(x, y):
        return m + x * scale, m + (d - y) * scale

    placed = []

    def label(x, y, text, colour, anchor):
        box = draw.textbbox((x, y), text, font=small, anchor=anchor)
        while any(box[0] < b[2] and b[0] < box[2] and box[1] < b[3] and b[1] < box[3] for b in placed):
            y += 15
            box = draw.textbbox((x, y), text, font=small, anchor=anchor)
        placed.append(box)
        labels.append(((x, y), text, colour, anchor))

    labels = []


    draw.rectangle([*px(0, d), *px(w, 0)], outline='black', width=4)
    for o in sorted(spec['objects'], key=lambda o: o['category'] in NOT_OBSTACLES):
        x0, y0, x1, y1 = _footprint(o)
        (ax, ay), (bx, by) = px(x0, y1), px(x1, y0)
        colour = CATEGORY_HEX.get(o['category'], '#999999')
        if o['category'] == 'door':
            draw.rectangle([ax, ay, bx, by], fill='white', outline=colour, width=3)
            _plan_door(draw, o, px, scale, colour)
        else:
            draw.rectangle([ax, ay, bx, by], fill=colour if o['category'] not in NOT_OBSTACLES else None,
                           outline=colour, width=2)
        label((ax + bx) / 2, (ay + by) / 2, o['id'], 'black', 'mm')
    for z in anchors.get('zones', []):
        cx, cy = px(_num(z.get('x')) * w, _num(z.get('y')) * d)
        draw.ellipse([cx - 6, cy - 6, cx + 6, cy + 6], fill='#d35400')
        label(cx, cy + 9, z.get('id', ''), '#a04000', 'ma')
    for view in spec['views']:
        (cx, cy), fx, fy = px(*view['position_m'][:2]), *view['forward']
        half = math.radians(view['hfov_degrees'] / 2)
        for s in (-1, 1):
            dx = fx * math.cos(half) - s * fy * math.sin(half)
            dy = fy * math.cos(half) + s * fx * math.sin(half)
            draw.line([cx, cy, cx + dx * 0.25 * d * scale, cy - dy * 0.25 * d * scale], fill='#2c3e50', width=2)
        draw.ellipse([cx - 5, cy - 5, cx + 5, cy + 5], fill='#2c3e50')
    for xy, text, colour, anchor in labels:  # last, so no shape paints over them
        draw.text(xy, text, fill=colour, font=small, anchor=anchor, stroke_width=2, stroke_fill='white')
    draw.line([m, m - 25, m + scale, m - 25], fill='black', width=3)
    draw.text((m + scale + 8, m - 25), '1 m', fill='black', font=small, anchor='lm')
    draw.text((m + 70 + scale, m - 25), f"{title}  {w:g} x {d:g} m, far wall at top", fill='black', font=big, anchor='lm')
    y = round(d * scale) + 2 * m - 10
    for line in lines or ['OK: plan checks passed']:
        draw.text((m, y), line, fill='#c0392b' if issues else '#1e8449', font=small)
        y += 22
    img.save(path)


def _plan_door(draw, o, px, scale, colour) -> None:
    """Swing arcs and leaves at their state for hinged doors; track, pocket, garage and revolving symbols otherwise."""
    opens, state = o.get('opens') or 'inward', o.get('leaf_state') or 'closed'
    for hinge, free, inward, width, out in _leaves(o):
        n = (-inward[0], -inward[1]) if out else inward
        (hx, hy), r = px(*hinge), width * scale
        a, b = (math.degrees(math.atan2(-v[1], v[0])) for v in (free, n))
        if round((b - a) % 360) != 90:
            a, b = b, a
        draw.arc([hx - r, hy - r, hx + r, hy + r], a, b, fill=colour, width=1)
        t = math.radians(min(TURN.get(state, 0.0), 85.0 if opens == 'bifold' else 180.0))
        lx, ly = free[0] * math.cos(t) + n[0] * math.sin(t), free[1] * math.cos(t) + n[1] * math.sin(t)
        draw.line([hx, hy, hx + lx * r, hy - ly * r], fill=colour, width=3)
    if _leaves(o) or opens == 'none':
        return
    (cx, cy, _), (sx, sy, _) = o['center_m'], o['size_m']
    n = tuple(o.get('inward') or ((0, 1) if sx >= sy else (1, 0)))
    u = (1.0, 0.0) if n[1] else (0.0, 1.0)
    run, hs = (sx if n[1] else sy), o.get('hinge_sign') or -1
    shown = {'ajar': 0.5, 'open': 0.0, 'folded': 0.0}.get(state, 1.0)

    def seg(u0, u1, v, **kw):
        draw.line([*px(cx + u0 * u[0] + v * n[0], cy + u0 * u[1] + v * n[1]),
                   *px(cx + u1 * u[0] + v * n[0], cy + u1 * u[1] + v * n[1])], fill=colour, **kw)

    if opens == 'sliding':
        shift = hs * run * (1 - shown)
        seg(shift - run / 2, shift + run / 2, 0.08, width=4)
    elif opens == 'pocket':
        seg(hs * run / 2, hs * run * 1.5, 0, width=1)              # the pocket in the wall
        if shown:
            seg(-hs * run / 2, -hs * run / 2 + hs * run * shown, 0, width=4)
    elif opens in ('roll-up', 'up-and-over'):
        for k in range(8):
            seg(-run / 2 + k * run / 8, -run / 2 + (k + 0.5) * run / 8, 0.06, width=2)
    elif opens == 'revolving':
        c, r = px(cx, cy), run / 2 * scale
        draw.ellipse([c[0] - r, c[1] - r, c[0] + r, c[1] + r], outline=colour, width=2)
        draw.line([c[0] - r * 0.7, c[1] - r * 0.7, c[0] + r * 0.7, c[1] + r * 0.7], fill=colour, width=2)
        draw.line([c[0] - r * 0.7, c[1] + r * 0.7, c[0] + r * 0.7, c[1] - r * 0.7], fill=colour, width=2)

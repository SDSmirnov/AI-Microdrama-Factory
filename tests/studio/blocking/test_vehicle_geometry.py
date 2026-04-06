"""Vehicle geometry: seats, doors, aspects and sketch cache."""
import math
import tempfile
import unittest
from pathlib import Path
import pytest
from lib.core.schemas import PANEL_STATE_SCHEMA, VEHICLE_POSITIONS
from lib.studio.geometry.vehicles import vehicle_geometry as vg, car_body, car_people, car_prompt, car_shots, seats
from lib.studio.geometry.blocking.blocking_sketch import render_blockings, sketch_path


SUV = {'name': 'Black-SUV-Exterior', 'type': 'Vehicle', 'visual_desc': 'A large black SUV.'}


def actor(name, position, in_frame=True, gaze=None, seat=None):
    return {'name': name, 'visual_ref': name, 'position': position, 'in_frame': in_frame,
            'gaze_target': gaze, 'vehicle_position': seat}


def panel(actors, scale='MS', camera_position='', **extra):
    return {'panel_index': 1, 'scale': scale, 'camera_position': camera_position,
            'location_references': ['Black-SUV-Interior-To-Entrance'],
            'references': [a['name'] for a in actors], 'state': {'actors': actors}, **extra}


# The mafia-scenes scene 2 blocking: kidnapper behind the driver, girl behind the passenger.
REAR_PAIR = [
    actor('Driver', "in the driver's seat", in_frame=False),
    actor('Kidnapper', 'in the rear driver-side seat', gaze='Girl'),
    actor('Girl', 'in the rear passenger-side seat', gaze='Kidnapper'),
]


def blocking(p, aspect='9:16', refs=None):
    refs = refs if refs is not None else {'Black-SUV-Exterior': SUV}
    return vg.panel_blocking(p, None, refs.get, aspect)


def place(b, name):
    occ = next(o for o in b.occupants if o.name == name)
    return vg._placement(b.camera, occ, b.body, b.side)


class SeatTests(unittest.TestCase):
    def test_legacy_free_text_maps_to_seats(self):
        cases = {
            "in the driver's seat of the Black-SUV": 'driver',
            'in the rear driver-side seat, 40cm from The-Girl': 'rear-left',
            'in the rear passenger-side seat of the moving SUV': 'rear-right',
            'in the middle of the back seat': 'rear-center',
            'front passenger seat': 'front-passenger',
            'on the sidewalk, 2m from the car': None,
            'rear-right': 'rear-right',
        }
        for text, seat in cases.items():
            self.assertEqual(seats.infer_seat(text), seat, text)

    def test_driver_side_follows_drive_side(self):
        self.assertEqual(seats.infer_seat('rear driver-side seat', 'rhd'), 'rear-right')
        self.assertGreater(car_body.seat_xy('driver', car_body.BODIES['sedan'], 'rhd')[0], 0)

    def test_schema_enum_covers_every_seat(self):
        self.assertTrue(set(vg.SEATS) <= set(VEHICLE_POSITIONS))
        self.assertIn('vehicle_position', PANEL_STATE_SCHEMA['properties']['actors']['items']['required'])

    def test_gaze_takes_the_first_named_occupant_and_doors(self):
        occ = car_people.occupants(panel([actor('Driver', 'driver'), actor('Kidnapper', 'rear-left'),
                                  actor('Girl', 'rear-right', gaze="The-Kidnapper, then The-Driver's head")]),
                           'lhd', car_body.BODIES['suv'])
        self.assertEqual(occ[-1].gaze_seat, 'rear-left')
        occ = car_people.occupants(panel([actor('Girl', 'rear-right', gaze='door handle')]), 'lhd', car_body.BODIES['suv'])
        self.assertEqual(occ[0].gaze, 'window')

    def test_a_person_keeps_one_colour_all_scene(self):
        """Shekley S9: Zhanet drew red alone in the back, then blue once Stenton took the red beside her."""
        alone = panel([actor('Stenton', 'by the rear right door', seat='outside'), actor('Zhanet', 'rear-right')])
        both = panel([actor('Stenton', 'rear-left'), actor('Zhanet', 'rear-right')])
        cast = car_people.scene_cast(alone, {'panels': [alone, both]})
        colours = [{o.name: o.color for o in car_people.occupants(p, 'lhd', car_body.BODIES['sedan'], cast)} for p in (alone, both)]
        self.assertEqual(colours[0]['Zhanet'], colours[1]['Zhanet'])
        self.assertNotEqual(colours[1]['Stenton'], colours[1]['Zhanet'])

    def test_explicit_non_seat_does_not_fall_back_to_position_text(self):
        standing = actor('Father', 'by the rear left door', seat='outside')
        legacy = actor('Kidnapper', 'in the rear left seat')
        names = [o.name for o in car_people.occupants(panel([standing, legacy]), 'lhd', car_body.BODIES['suv'])]
        self.assertEqual(names, ['Kidnapper'])

    def test_ambiguous_words_do_not_seat_anyone(self):
        self.assertIsNone(seats.infer_seat('in the back of the driving car, standing'))
        self.assertEqual(car_body.resolve_body([{'visual_desc': 'a grey sedan parked on a suburban street'}]), 'sedan')

    def test_third_row_seat_dropped_in_two_row_body(self):
        self.assertEqual(car_people.occupants(panel([actor('A', 'x', seat='third-left')]), 'lhd', car_body.BODIES['suv']), [])
        self.assertFalse(car_shots.valid_shot('lap-third-left', car_body.BODIES['suv']))
        self.assertTrue(car_shots.valid_shot('lap-third-left', car_body.BODIES['suv3']))

    def test_one_person_per_seat(self):
        occ = car_people.occupants(panel([actor('A', 'rear-left'), actor('B', 'rear left seat')]), 'lhd', car_body.BODIES['suv'])
        self.assertEqual([o.name for o in occ], ['A'])


class DoorTests(unittest.TestCase):
    """Shekley S9P4: the man at the open rear door was missing from the car sketch and its block."""

    def door_panel(self, where='outside the SUV at the open rear door, 0.5m from Girl', scale='MS'):
        return panel([actor('Father', where, gaze='Girl', seat='outside'), actor('Girl', 'rear-right', gaze='Father')],
                     scale=scale, camera_position='side-rear-right')

    def test_who_stands_at_a_door_is_drawn_there_and_the_door_opens(self):
        b = blocking(self.door_panel())
        self.assertEqual([(u.name, u.door) for u in b.outsiders], [('Father', 'rear-right')])
        self.assertNotIn('Father', b.hidden)
        text = car_prompt.blocking_block(b)
        self.assertIn('Father — standing outside the car at the open rear right door', text)
        self.assertIn('The rear right door stands open', text)
        spec = vg.sketch_spec(b)
        self.assertEqual(spec['open_doors'], ['rear right door'])
        father = next(o for o in spec['occupants'] if o['name'] == 'Father')
        self.assertEqual(father['posture'], 'standing')
        self.assertGreater(father['hip'][0], car_body.BODIES['suv'].half_width)

    def test_the_seated_one_looks_out_at_them(self):
        girl = next(o for o in blocking(self.door_panel()).occupants if o.name == 'Girl')
        self.assertEqual(girl.gaze, 'Father')
        self.assertLess(car_people.head_yaw(girl, car_body.BODIES['suv'], 'lhd')[0], -45)  # toward the vehicle's right

    def test_a_named_door_wins_and_a_passer_by_beyond_the_window_is_not_at_it(self):
        self.assertEqual(blocking(self.door_panel('by the rear left door')).outsiders[0].door, 'rear-left')
        self.assertEqual(blocking(self.door_panel('on the sidewalk, beyond the right rear window')).outsiders, ())


class AspectTests(unittest.TestCase):
    def test_wide_mounts_fix_horizontal_fov(self):
        p = panel(REAR_PAIR, scale='WS', vehicle_shot='front-center-back')
        tall, wide = blocking(p, '9:16').camera, blocking(p, '16:9').camera
        self.assertAlmostEqual(tall.hfov, wide.hfov)
        self.assertGreater(tall.vfov, tall.hfov)
        self.assertLess(wide.vfov, wide.hfov)
        # both rear passengers stay in frame either way
        for aspect in ('9:16', '16:9'):
            b = blocking(p, aspect)
            self.assertTrue(place(b, 'Kidnapper')[1] and place(b, 'Girl')[1], aspect)

    def test_tight_scales_fit_their_orientations_subject_size_on_the_short_side(self):
        """A portrait CU fits 0.32 m across its width, a landscape CU 0.6 m down its height: one table cut 16:9 CUs at
        the chin."""
        from lib.studio.geometry.blocking.blocking import scale_frame_m
        p = panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right')
        for aspect, ratio in (('9:16', (9, 16)), ('16:9', (16, 9))):
            cam = blocking(p, aspect).camera
            short = 2 * math.dist(cam.position, cam.target) * math.tan(math.radians(min(cam.hfov, cam.vfov)) / 2)
            self.assertAlmostEqual(short, scale_frame_m('CU', ratio), delta=0.02)

    def test_sketch_size_follows_aspect(self):
        p = panel(REAR_PAIR, vehicle_shot='mirror-back')
        tall = vg.sketch_spec(blocking(p, '9:16'))
        self.assertEqual((tall['frame_width_px'], tall['height_px']), (576, 1024))  # widened: the frame is its band
        self.assertEqual((vg.sketch_spec(blocking(p, '16:9'))['width_px'], vg.sketch_spec(blocking(p, '16:9'))['height_px']), (1024, 576))

    def test_portrait_sketch_shows_cabin_beside_the_frame_band(self):
        """A 9:16 car sketch is at least CAR_SKETCH_WIDTH frames wide (the 3:4 interior view alone gave thin side
        bands), wider still for a wider view, the 100° sketch lens capping both; the block says the dimmed sides are
        not the frame. Landscape keeps its frame unless the view is wider."""
        import dataclasses
        from lib.studio.geometry.blocking.blocking import SKETCH_HFOV_MAX
        b = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'))
        spec = vg.sketch_spec(b)
        self.assertEqual((spec['frame_width_px'], spec['height_px']), (576, 1024))
        self.assertAlmostEqual(spec['width_px'] / spec['frame_width_px'], vg.CAR_SKETCH_WIDTH, delta=0.01)
        self.assertGreater(spec['camera']['hfov'], b.camera.hfov)
        self.assertIn('dimmed sides only show the cabin', car_prompt.blocking_block(b, with_sketch=True))
        wide = vg.sketch_spec(dataclasses.replace(b, view_aspect=16 / 9))
        self.assertGreater(wide['width_px'], spec['width_px'])
        mirror = blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'))
        self.assertLessEqual(vg.sketch_spec(mirror)['camera']['hfov'], SKETCH_HFOV_MAX + 1e-6)
        landscape = blocking(panel(REAR_PAIR, scale='CU', vehicle_shot='ots:rear-left>rear-right'), '16:9')
        self.assertNotIn('frame_width_px', vg.sketch_spec(landscape))


class CacheTests(unittest.TestCase):
    def test_sketch_key_is_content_addressed(self):
        ref_dir = Path('/nonexistent')
        a = blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'))
        self.assertEqual(sketch_path(ref_dir, a), sketch_path(ref_dir, blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'))))
        self.assertNotEqual(sketch_path(ref_dir, a), sketch_path(ref_dir, blocking(panel(REAR_PAIR, vehicle_shot='mirror-back'), '16:9')))

    @pytest.mark.render3d
    def test_engine_renders_and_caches(self):
        b = blocking(panel(REAR_PAIR, vehicle_shot='front-center-back'))
        with tempfile.TemporaryDirectory() as tmp:
            path = render_blockings([b], Path(tmp))[b]
            self.assertGreater(path.stat().st_size, 1000)
            mtime = path.stat().st_mtime_ns
            render_blockings([b], Path(tmp))
            self.assertEqual(path.stat().st_mtime_ns, mtime)

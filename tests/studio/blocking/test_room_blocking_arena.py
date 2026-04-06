"""Room blocking arena behavior."""
import math
import types
import unittest

from lib.studio.geometry.blocking import camera_rig, view_choice
from lib.studio.geometry.positions import spatial_claims, spots


class ArenaAndRugTests(unittest.TestCase):
    """Sevens.07 S5 (stands, high wire, animals) and S7P20 (lying on the rug)."""

    def test_a_high_wire_is_walked_at_its_height_and_along_it(self):
        from lib.studio.geometry.positions import positions
        anchors = {'room_m': [45, 65], 'room_height_m': 18, 'zones': [], 'objects': [
            {'id': 'near-highwire-tower', 'x': 0.5, 'y': 0.05, 'z': 0, 'height_m': 15, 'width_x': 0.05, 'depth_y': 0.05},
            {'id': 'far-highwire-tower', 'x': 0.5, 'y': 0.9, 'z': 0, 'height_m': 15, 'width_x': 0.05, 'depth_y': 0.05},
            {'id': 'highwire-cable', 'label': 'Braided steel cable 12m above sand', 'x': 0.5, 'y': 0.475, 'z': 0.67,
             'height_m': 0.05, 'width_x': 0.01, 'depth_y': 0.85, 'category': 'generic'}]}
        duel = {'state': {'actors': [
            {'name': 'Duelist', 'in_frame': True,
             'position': 'on [highwire-cable], 10m from [near-highwire-tower] toward [far-highwire-tower]',
             'placement': {'anchor': 'highwire-cable', 'relation': 'on', 'posture': 'standing'}},
            {'name': 'Second', 'in_frame': True, 'position': 'on [highwire-cable], 20m from Duelist toward [far-highwire-tower]',
             'placement': {'target': 'Duelist', 'relation': 'behind', 'distance_m': 20, 'posture': 'standing'}}]}}
        poses = positions.resolve(duel, anchors)
        self.assertAlmostEqual(poses['Duelist'].y * 65, 13.25, delta=0.5)
        self.assertGreater(poses['Duelist'].floor_m, 11)
        self.assertGreater(poses['Second'].floor_m, 11)
        self.assertAlmostEqual(poses['Second'].x, 0.5, delta=0.01)  # on the wire, not beside it
        self.assertGreater(poses['Second'].y * 65 - poses['Duelist'].y * 65, 15)

    WIRE = {'room_m': [45, 65], 'room_height_m': 18, 'zones': [], 'objects': [
        {'id': 'highwire-cable', 'label': 'Braided steel cable 12m above sand', 'x': 0.5, 'y': 0.475, 'z': 0.67,
         'height_m': 0.05, 'width_x': 0.01, 'depth_y': 0.85, 'category': 'generic'}]}
    DUEL = {'drama_requirements': {'focus_priority': {'primary_target': 'Duelist and Second'}}, 'scale': 'MS',
            'camera_position': 'highwire-cable, the two duelists circling above the sand', 'state': {'actors': [
                {'name': 'Duelist', 'in_frame': True, 'position': 'on [highwire-cable]',
                 'placement': {'anchor': 'highwire-cable', 'relation': 'on', 'posture': 'standing'}},
                {'name': 'Second', 'in_frame': True, 'position': 'on [highwire-cable], facing Duelist',
                 'placement': {'anchor': 'highwire-cable', 'target': 'Duelist', 'relation': 'right-of',
                               'distance_m': 5, 'posture': 'standing'}}]}}

    def test_a_side_step_off_a_wire_goes_along_it(self):
        """S6P11: 'right-of' him 5 m on [high-wire-cable] dropped the second duelist 14 m to the sand."""
        from lib.studio.geometry.positions import positions
        poses = positions.resolve(self.DUEL, self.WIRE)
        self.assertGreater(poses['Second'].floor_m, 11)
        self.assertAlmostEqual(poses['Second'].x, 0.5, delta=0.01)
        self.assertAlmostEqual(abs(poses['Second'].y - poses['Duelist'].y) * 65, 5, delta=0.5)

    def test_a_two_shot_on_a_wire_is_shot_from_the_wire(self):
        """S6P11: the plural primary target is the group; its MS stood on the sand, looking 5 m up with an 84° lens."""
        from lib.studio.geometry.positions import positions
        poses = positions.resolve(self.DUEL, self.WIRE)
        self.assertEqual(sorted(view_choice._group(self.DUEL, poses, 'Duelist', (45, 65))), ['Duelist', 'Second'])
        cam = camera_rig.panel_camera(self.DUEL, 'View-Ortho-Primary', poses, (45, 65), 18, (16, 9), self.WIRE)[0]
        self.assertGreater(cam.position[2], 12)
        self.assertLess(cam.hfov, 70)

    def test_a_duelist_on_the_wire_is_drawn_on_it_high_up(self):
        """S6P11 drew the duelists standing on the stands behind them, no wire under their feet."""
        from lib.studio.geometry.positions.positions import Pose
        from lib.studio.geometry.blocking.people_lines import _aloft
        anchors = {'objects': [{'id': 'high-wire-cable', 'label': 'High wire cable', 'category': 'pipe'}]}
        b = types.SimpleNamespace(anchors=anchors)
        on = Pose(0.5, 0.5, 180, 'standing', 'high-wire-cable', 'placement', floor_m=14.1)
        self.assertIn('14 m above the ground: feet on the [high-wire-cable] cable', _aloft(b, on))
        self.assertEqual(_aloft(b, Pose(0.5, 0.5, 180, 'standing', 'high-wire-cable', 'placement')), '')

    def test_a_man_in_a_grave_is_below_the_ground_and_one_at_its_rim_is_not(self):
        """Prize S8P6-P12: the sketch's flat dark patch laid him on the grass."""
        from lib.studio.geometry.blocking.people_lines import _relief
        from lib.studio.geometry.positions.positions import Pose
        pit = {'id': 'open-grave', 'label': 'Open grave pit', 'category': 'patch', 'x': 0.5, 'y': 0.5, 'width_x': 0.1,
               'depth_y': 0.1}
        b = types.SimpleNamespace(anchors={'objects': [pit]}, room_m=(20, 20))
        self.assertIn('down inside [open-grave], below the ground', _relief(b, Pose(0.5, 0.52, 0, 'lying', 'open-grave', 'placement')))
        self.assertEqual(_relief(b, Pose(0.5, 0.57, 0, 'crouching', 'open-grave', 'placement')), '')

    def test_what_a_far_camera_aims_at_is_mid_ground(self):
        """S6P11: the duelists of a medium shot 5.4 m off were 'background', as the stands 34 m off."""
        from lib.studio.geometry.blocking.people_lines import depth_bands
        far = types.SimpleNamespace(position=(0, 0, 16.6), target=(5.4, 0, 15.6))
        near, top = depth_bands(far)
        self.assertLess(top, 33.6)
        self.assertGreater(top, 5.4)
        self.assertEqual(depth_bands(types.SimpleNamespace(position=(0, 0, 1.6), target=(1.2, 0, 1.6))), (1.5, 4.0))

    def test_a_far_deep_focus_partner_frames_no_shoulder_shot(self):
        """S6P10: a deep-focus MS of the archer stood the lens behind an attendant 40 m off."""
        from lib.studio.geometry.positions.positions import Pose
        poses = {'Archer': Pose(0.5, 0.5, 180, 'standing', None, 'placement'),
                 'Attendant': Pose(0.5, 0.0, 180, 'standing', None, 'placement')}
        self.assertIsNone(camera_rig._ots_partner('Archer', poses, (73, 93), (0.0, 1.0), frozenset({'Attendant'})))
        near = {**poses, 'Attendant': Pose(0.5, 0.45, 180, 'standing', None, 'placement')}
        self.assertEqual(camera_rig._ots_partner('Archer', near, (73, 93), (0.0, 1.0), frozenset({'Attendant'})),
                         'Attendant')

    def test_an_animal_medium_shot_stands_outside_its_body(self):
        """S6P8: a rhino's MS at a person's 1.6 m stood the lens in its flank."""
        from lib.studio.geometry.positions.positions import Pose
        poses = {'Rhino': Pose(0.5, 0.5, 90, 'standing', None, 'placement', animal=(1.0, 3.6, 1.7))}
        panel = {'scale': 'MS', 'state': {'actors': [{'name': 'Rhino', 'in_frame': True}]}}
        cam = camera_rig.panel_camera(panel, 'View-Primary', poses, (45, 65), 18, (16, 9), self.WIRE)[0]
        self.assertGreater(math.dist(cam.position[:2], poses['Rhino'].metres((45, 65))), 3.6 / 2 + 0.5)

    def test_a_seat_named_after_from_is_a_landmark(self):
        actor = {'position': 'lying on his back on the [area-rug] on the side of the [coffee-table] away from the [couch]'}
        anchors = {'objects': [{'id': 'couch', 'category': 'sofa'}, {'id': 'area-rug', 'category': 'patch'},
                               {'id': 'coffee-table', 'category': 'table'}], 'zones': []}
        placement = {'anchor': 'area-rug', 'relation': 'at', 'posture': 'lying'}
        self.assertEqual(spatial_claims._named_seat(actor, placement, anchors), placement)

    def test_an_animal_actor_is_sketched_four_legged(self):
        from lib.studio.geometry.rooms.room_models import animal_size_m, classify_object
        self.assertEqual(animal_size_m('Lion'), (0.5, 2.0, 1.1))
        self.assertIsNotNone(animal_size_m('Black-Bull'))
        self.assertIsNone(animal_size_m('Dog-Walker'))
        self.assertIsNone(animal_size_m('Swordsman'))
        self.assertEqual(classify_object({'id': 'bird-bath'}), 'generic')  # small animals are actors, never furniture

    def test_a_squirrel_is_the_size_of_one_to_the_sketch_and_to_the_lens(self):
        """Prize S2-S5: a full-grown mannequin sat by the hero, filled his close-ups and covered his head."""
        from lib.studio.geometry.blocking.lens_clearance import _parts
        from lib.studio.geometry.positions import positions
        ground = {'room_m': [30, 50], 'objects': [], 'zones': [{'id': 'leaves', 'x': 0.5, 'y': 0.5}]}
        placed = {'anchor': 'leaves', 'relation': 'at', 'posture': 'crouching'}
        pose = positions.resolve({'state': {'actors': [{'name': 'Squirrel', 'placement': placed}]}}, ground)['Squirrel']
        self.assertLess(pose.head_z, 0.3)
        self.assertLess(max(hi[2] for _, hi, _ in _parts(pose, (30, 50))), 0.3)

    def test_a_wall_inside_raked_stands_does_not_lift_a_seated_body_a_row(self):
        """S5P1: the announcer wall the plan stood in the stands pushed Janet two rows above Frelaine beside her."""
        anchors = {'room_m': [45, 65], 'zones': [], 'objects': [
            {'id': 'stands', 'label': 'folding seats', 'category': 'bench', 'tiers': 6, 'x': 0.03, 'y': 0.5,
             'height_m': 12, 'width_x': 0.1, 'depth_y': 0.2, 'facing_degrees_y': 90},
            {'id': 'announcer-wall', 'label': 'grandstand wall', 'category': 'panel', 'placement': 'floor', 'x': 0.043,
             'y': 0.5, 'height_m': 14, 'width_x': 0.007, 'depth_y': 0.06}]}
        points = {'Janet': [1.88, 33.3]}
        spots._settle(points, anchors, (45, 65), {'Janet': 'stands'})
        self.assertEqual(points['Janet'], [1.88, 33.3])

    def test_on_the_right_side_of_someone_is_their_own_right(self):
        """S5P4 'on the right side of Stanton Frelaine' sat Janet on his left; P11's "on Stanton-Frelaine's right" not."""
        from lib.studio.geometry.positions import seating
        names = ['Stanton-Frelaine', 'Janet']
        self.assertEqual(seating.person_side('on the right side of Stanton Frelaine, facing [sand]', 'Stanton-Frelaine',
                                             names), 1)
        self.assertEqual(seating.person_side("on Stanton-Frelaine's left", 'Stanton-Frelaine', names), -1)
        self.assertEqual(seating.person_side('to the left of the door', 'Stanton-Frelaine', names), 0)

    def test_a_gaze_at_nobody_placed_faces_the_stated_way(self):
        """S5P4: 'her own hands' turned Janet from the arena she was 'facing [sand-floor]'."""
        from lib.studio.geometry.positions import positions
        anchors = {'room_m': [10, 10], 'zones': [], 'objects': [
            {'id': 'sand-floor', 'category': 'patch', 'x': 0.9, 'y': 0.5, 'width_x': 0.1, 'depth_y': 0.5},
            {'id': 'pillar', 'category': 'column', 'placement': 'floor', 'x': 0.1, 'y': 0.5, 'width_x': 0.05,
             'depth_y': 0.05}]}
        janet = {'name': 'Janet', 'in_frame': True, 'gaze_target': 'her own hands',
                 'position': 'standing at [pillar], facing [sand-floor]',
                 'placement': {'anchor': 'pillar', 'relation': 'at', 'posture': 'standing'}}
        pose = positions.resolve({'state': {'actors': [janet]}}, anchors)['Janet']
        self.assertAlmostEqual(pose.facing_deg % 360, 90, delta=15)  # toward +x, the sand

    def test_no_two_people_in_one_frame_share_a_colour(self):
        """S5P11: twelve names over eight colours drew Frelaine and the Woman-Spectator both blue."""
        from lib.studio.geometry.vehicles.mannequin_colors import palette
        cast = ('Archer', 'Bull', 'Crowd', 'High-Wire-Duelist', 'Janet', 'Lion', 'Netman', 'Rhino', 'Second-Duelist',
                'Stanton-Frelaine', 'Swordsman', 'Woman-Spectator')
        shown = ['Stanton-Frelaine', 'Janet', 'Woman-Spectator']
        colours = palette(cast, shown)
        self.assertEqual(len({colours[n] for n in shown}), 3)
        self.assertEqual(colours['Stanton-Frelaine'], palette(cast)['Stanton-Frelaine'])  # the first keeps the scene's

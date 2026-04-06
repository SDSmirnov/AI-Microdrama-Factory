"""Passes staging behavior."""
import unittest


class StagingTests(unittest.TestCase):
    def test_venues_and_streets_get_their_staging_grammar(self):
        from lib.core.prompts import STREET_STAGING, VENUE_STAGING
        from lib.studio.screenwriter.passes import _staging, staging_block

        def card(kind, desc, *objects):
            return {'type': kind, 'visual_desc': desc,
                    'anchor_points': {'room_m': [20, 30], 'objects': list(objects), 'zones': []}}
        refs = {
            'Arena-View-Primary': card('Outdoor', 'LOCATION TYPE: large oval outdoor stadium arena, 65 m long'),
            'Hall-View-From-Entrance': card('Room', 'Lecture theatre', {
                'id': 'rows', 'label': 'raked rows of seats', 'tiers': 8, 'tier_rise_m': 0.5,
                'facing_degrees_y': 0, 'x': 0.5, 'y': 0.5, 'width_x': 0.8, 'depth_y': 0.5}),
            'Street-View-Primary': card('Outdoor', 'A side street', {
                'id': 'right-facade-01', 'label': 'brick facade', 'x': 0.9, 'y': 0.5}),
            'Park-View-Primary': card('Outdoor', 'An open meadow', {'id': 'oak', 'label': 'oak tree', 'x': 0.5, 'y': 0.5}),
            'Basement-View-From-Entrance': card('Room', 'A wide cinematic shot into a basement shelter'),
            'Roof-View-Primary': card('Outdoor', 'A flat roof', {'id': 'facade', 'label': 'facade', 'x': 0.9, 'y': 0.5}),
        }
        for place, want in (('Arena', VENUE_STAGING), ('Hall', VENUE_STAGING), ('Street', STREET_STAGING),
                            ('Park', ''), ('Basement', ''), ('Roof', '')):
            self.assertEqual(_staging(place, refs.get), want, place)
        both = {'location': 'Street', 'environment': {'kind': 'area', 'places': ['Arena', 'Street']}}
        self.assertEqual(staging_block(both, refs.get), f"{STREET_STAGING}\n\n{VENUE_STAGING}")

"""The driver registry depends on its world only through a seed and a change callback: setting a level reports the
driver's name, and each driver's stream is fixed by the seed alone."""
import unittest

import model_path  # noqa: F401
from tally.rt.drivers import Drivers


class DriversContract(unittest.TestCase):

    def test_setting_a_level_reports_the_driver_that_changed(self):
        seen = []
        drivers = Drivers(seed=3, on_change=seen.append)
        drivers.set('loss', 2)
        self.assertEqual(seen, ['loss'])
        self.assertEqual(drivers.params('loss'), {'p': 0.01})

    def test_a_stream_is_fixed_by_the_seed_and_its_key(self):
        def first(seed):
            return Drivers(seed=seed, on_change=lambda name: None).rng('loss', 'node-a').random()
        self.assertEqual(first(5), first(5))
        self.assertNotEqual(first(5), first(6))


if __name__ == '__main__':
    unittest.main()

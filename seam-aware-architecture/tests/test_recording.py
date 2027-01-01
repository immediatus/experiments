"""The long v6 runs keep only what their sections read: T11's lookback reads answers and acknowledgements, so its
world keeps no spans, metrics or keys, and T12's heavy queries read spans and metrics from 600 s on the nodes' wall
clocks, so its world keeps exactly those. Neither setting changes the run (test_record)."""
import unittest

import model_path  # noqa: F401
from incidence import decoupling, lookback


class Recording(unittest.TestCase):

    def test_the_lookback_world_keeps_only_calls_and_touches(self):
        w = lookback.quiet_world(3)
        self.assertEqual((w.seed, w.recorder.detail), (3, False))

    def test_the_heavy_query_world_keeps_spans_and_metrics_from_the_window_on(self):
        w = decoupling.window_world(4)
        self.assertEqual((w.seed, w.recorder.detail, w.recorder.since), (4, True, decoupling.WINDOW[0]))
        self.assertEqual(decoupling.WINDOW, (600.0, 900.0))


if __name__ == '__main__':
    unittest.main()

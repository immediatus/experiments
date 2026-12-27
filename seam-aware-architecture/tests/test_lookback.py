"""The copied lookback (Part 2, T11) and the heavy-query arms (Part 2, T12): the fixed facts of their set-ups, which
the long runs in test_v6_scenarios measure."""
import unittest

import model_path  # noqa: F401
from cairn.versions import v5, v6
from incidence.decoupling import CORES, cpu_cluster
from incidence.lookback import ARMS, SETTINGS, H


class LookbackArmsTest(unittest.TestCase):
    def test_the_arms_raise_the_seven_settings_one_group_at_a_time(self):
        raised = {arm: {k for k in SETTINGS if k in q or k in i or (k == 'downscale_delay' and d == 25)}
                  for arm, (q, i, d) in ARMS.items()}
        self.assertEqual(raised['defaults'], set())
        self.assertEqual(raised['all_raised'], set(SETTINGS))
        self.assertEqual(len(SETTINGS), 7)
        self.assertEqual(set(SETTINGS) - raised['all_but_idle_timeout'], {'close_idle_tsdb_timeout'})

    def test_every_raised_value_is_25_hours_but_the_store_cut_off(self):
        for q, i, d in ARMS.values():
            for k, v in dict(q, **i).items():
                self.assertEqual(v, (24 if k == 'query_store_after' else 25) * H, k)
            self.assertIn(d, (13, 25))


class HeavyQueryClusterTest(unittest.TestCase):
    def test_both_versions_load_32_tenants_and_only_v6_reads_strongly(self):
        for mod in (v5, v6):
            cfg = cpu_cluster(mod)
            writers = [n for n, node in cfg['nodes'].items() if node['role'] == 'writer']
            self.assertEqual(len(writers), 32)
            strong = cfg['overrides']['c01'].get('ingest_storage_read_consistency')
            self.assertEqual(strong, 'strong' if mod is v6 else None)
        self.assertEqual(CORES['ingester'], 4.0)


if __name__ == '__main__':
    unittest.main()

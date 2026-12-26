"""What the v1 components export, under the names Mimir 3.2.7 uses (Cortex 1.0 for the querier's own
bucket sync, which Mimir no longer has). Counters are exported as increments, gauges whenever they change.

- distributor (pkg/distributor/distributor.go): cortex_distributor_samples_in_total counts every sample
  that arrives, cortex_distributor_received_samples_total those that passed validation and the rate
  limit; cortex_discarded_samples_total{reason} (pkg/util/validation/discarded_metrics.go);
- ingester: cortex_ingester_memory_series (the TSDB's memory_series under the cortex_ingester_ prefix),
  cortex_ingester_memory_users, cortex_ingester_tsdb_head_max_timestamp_seconds,
  cortex_ingester_inflight_push_requests (pkg/ingester/metrics.go, ingester.go),
  cortex_ingester_shipper_uploads_total (pkg/ingester/shipper.go);
- querier (Cortex 1.0 pkg/querier/block_store_metrics.go): cortex_querier_bucket_store_blocks_meta_syncs_total
  and ..._meta_sync_failures_total.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
import test_distributor
import test_ingester
import test_querier
from test_media_metrics import last, samples


def total(w, name, node=None, **labels):
    return sum(v for _, v in samples(w, name, node, **labels))  # integer sum


class DistributorMetrics(unittest.TestCase):
    def test_samples_in_received_and_discarded(self):
        e = test_distributor.Env()
        now = e.now_ms()
        e.push([test_distributor.entry(0, n=3, t=now), test_distributor.entry(1, n=2, t=now + 3_600_000)])
        e.run(40)
        self.assertEqual(total(e.w, 'cortex_distributor_samples_in_total', 'dist', user='t1'), 5)
        self.assertEqual(total(e.w, 'cortex_distributor_received_samples_total', 'dist', user='t1'), 3)
        self.assertEqual(total(e.w, 'cortex_discarded_samples_total', 'dist', user='t1', reason='too_far_in_future'), 2)

    def test_rate_limited_samples_are_discarded_not_received(self):
        e = test_distributor.Env(ingestion_rate=1, ingestion_burst_size=1)
        e.push([test_distributor.entry(0, n=5, t=e.now_ms())])
        e.run(40)
        self.assertEqual(total(e.w, 'cortex_distributor_samples_in_total', 'dist', user='t1'), 5)
        self.assertEqual(total(e.w, 'cortex_distributor_received_samples_total', 'dist', user='t1'), 0)
        self.assertEqual(total(e.w, 'cortex_discarded_samples_total', 'dist', user='t1', reason='rate_limited'), 5)


class IngesterMetrics(unittest.TestCase):
    def test_memory_series_users_and_head_max_timestamp(self):
        e = test_ingester.Env()
        e.run(1)
        t = e.now_ms()
        e.push('t1', [test_ingester.entry(i, t=t) for i in range(3)])
        e.push('t2', [test_ingester.entry(i, t=t + 5000) for i in range(2)], at=2)
        e.run(5)
        self.assertEqual(last(e.w, 'cortex_ingester_memory_series', 'ing'), 5)
        self.assertEqual(last(e.w, 'cortex_ingester_memory_users', 'ing'), 2)
        self.assertEqual(last(e.w, 'cortex_ingester_tsdb_head_max_timestamp_seconds', 'ing'), (t + 5000) / 1000)

    def test_inflight_push_requests_rise_and_fall(self):
        e = test_ingester.Env(cores=1)
        e.run(1)
        e.push('t1', [test_ingester.entry(0, n=10 ** 5, t=e.now_ms())])
        e.run(120)
        self.assertEqual(e.answers, [200])
        values = [v for _, v in samples(e.w, 'cortex_ingester_inflight_push_requests', 'ing')]
        self.assertEqual(values, [1, 0])

    def test_shipper_uploads_count_blocks(self):
        e = test_ingester.Env(bucket=True)
        test_ingester.CompactionTest.series_over(None, e, 1000 * 2 * test_ingester.H, 14)
        e.run(200)
        self.assertEqual(total(e.w, 'cortex_ingester_shipper_uploads_total', 'ing'), len(e.ing.shipped('t1')))
        self.assertEqual(total(e.w, 'cortex_ingester_shipper_uploads_total', 'ing'), 1)


class QuerierMetrics(unittest.TestCase):
    def test_bucket_syncs_and_failures(self):
        e = test_querier.Env()
        e.run(60)
        self.assertEqual(total(e.w, 'cortex_querier_bucket_store_blocks_meta_syncs_total', 'q'), 1)
        self.assertEqual(total(e.w, 'cortex_querier_bucket_store_blocks_meta_sync_failures_total', 'q'), 0)
        e.w.crash('s3', host=True)
        e.run(12 + 900 + 10 * 120 + 60)  # the second sync's 10 attempts each time out after 120 s
        self.assertEqual(total(e.w, 'cortex_querier_bucket_store_blocks_meta_syncs_total', 'q'), 2)
        self.assertEqual(total(e.w, 'cortex_querier_bucket_store_blocks_meta_sync_failures_total', 'q'), 1)


if __name__ == '__main__':
    unittest.main()

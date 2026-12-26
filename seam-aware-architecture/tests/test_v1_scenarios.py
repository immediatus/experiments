"""Tally v1's acceptance scenarios: each states what its source says and what the model adds.

The numbers these runs produce are findings for the design note, not gates: the assertions pin the
mechanism, and `FINDINGS` collects the measured values (stop rule: a scenario that runs is done).

Run: python3 -m unittest discover -s tests -p test_v1_scenarios.py
"""
import json
import unittest

import model_path  # noqa: F401
from tally.rt.sim import World
from tally.versions import v1

FINDINGS: dict[str, dict] = {}
MB = 2 ** 20


def config(series=6000, churn=0.0, readers=True):
    cfg = v1.load()
    cfg['tenants'] = {'tenant-0001': {'active_series': series, 'churn_per_h': churn}}
    nodes = {n: node for n, node in cfg['nodes'].items() if node['role'] not in ('writer', 'reader')}
    nodes['writer1'] = {'role': 'writer', 'tenant': 'tenant-0001', 'params': {'record_acks': True}}
    if readers:
        for r in ('reader1', 'reader2'):
            nodes[r] = {'role': 'reader', 'tenant': 'tenant-0001', 'params': {'interval': 30.0, 'range_s': 600.0}}
    cfg['nodes'] = nodes
    return cfg


def ingesters(cfg):
    return sorted(n for n, node in cfg['nodes'].items() if node['role'] == 'ingester')


def query_all(w, nodes, at):
    """Every sample of the tenant, read through a querier, with the acknowledged set as it stood when the
    query was sent."""
    out = {}
    rt = w.node('auditor')

    async def go():
        await rt.sleep(at - rt.monotonic())
        out['acked'] = {k: (n, list(ts)) for k, (n, ts) in nodes['writer1'].acked.items()}
        now = int(rt.wall() * 1000)
        out['answer'] = await rt.rpc('q1', 'query', {'tenant': 'tenant-0001', 'matchers': {}, 'start': 0, 'end': now}, 300.0)
    rt.spawn(go(), 'audit')
    w.run(until=at + 60)
    got = {json.dumps(lab, separators=(',', ':')): set(ts) for lab, _, ts in out['answer']['series']}
    lost = {}
    for key, (n, ts) in out['acked'].items():
        missing = sorted(set(ts) - got.get(key, set()))
        if missing:
            lost[key] = (n, missing)
    return lost, sum(n * len(ts) for n, ts in out['acked'].values())  # integer sum


class Scenarios(unittest.TestCase):
    def test_series_churn_exhausts_ingester_memory_and_writes_lose_quorum(self):
        """GitLab production#20782 (28 Oct 2025): "OOM kill on multiple ingesters due to high numbers of
        in-memory series", then a "lack of quorum". The incident's root cause is unconfirmed; the model
        shows one mechanism that produces both: a rollout doubles the in-memory series (the old pods' series
        stay in the head until they age out of it), every ingester's heap passes its limit together, and a
        restarted ingester replays a WAL that holds both generations again."""
        cfg = config(series=24_000)
        w = World(seed=1)
        # baseline: 12,000 series per ingester (RF 3 over 6), 50 MB live, a 100 MB heap goal at GOGC 100
        for name in ingesters(cfg):
            w.configure_memory(name, limit=160 * MB)
        nodes = v1.deploy_sim(w, cfg)
        w.run(until=1200)
        self.assertEqual(w.ooms, [])  # the baseline fits
        retries_before = nodes['writer1'].stats['retries']
        nodes['writer1'].rollout(1.0)  # every pod replaced: a new generation of series
        w.run(until=1200 + 1800)
        killed = sorted({name for _, name in w.ooms})
        self.assertGreaterEqual(len(killed), 2)
        first = min(t for t, _ in w.ooms)
        two = sorted(t for t, _ in w.ooms)[1]
        retries = nodes['writer1'].stats['retries'] - retries_before
        self.assertGreater(retries, 0)  # writes answered 5xx: no quorum
        failed_reads = sum(sum(nodes[r].stats['failed'].values()) for r in ('reader1', 'reader2'))
        FINDINGS['churn'] = {'ingesters_oom_killed': len(killed), 'oom_kills': len(w.ooms),
                             'first_oom_after_rollout_s': round(first - 1200, 1),
                             'second_oom_after_first_s': round(two - first, 1),
                             'writer_retries_in_30_min': retries, 'failed_reads_in_30_min': failed_reads}

    def test_reads_fail_cluster_wide_once_two_ingesters_are_unhealthy(self):
        """The read-path arithmetic behind "all queries and alerting to fail" (GitLab production#20782):
        a querier needs max(6, 3) - 3/2 = 5 healthy ingesters of 6, so any two out fail every read that
        touches the last 13 hours, whatever tenant or series it asks for."""
        cfg = config(series=6000)
        w = World(seed=2)
        nodes = v1.deploy_sim(w, cfg)
        w.run(until=600)
        ok_before = sum(nodes[r].stats['ok'] for r in ('reader1', 'reader2'))
        self.assertGreater(ok_before, 0)
        w.crash('ing2', host=True)
        w.crash('ing5', host=True)
        w.run(until=600 + 76)  # past the 60 s heartbeat timeout and the next 15 s heartbeat
        ok_mid = sum(nodes[r].stats['ok'] for r in ('reader1', 'reader2'))
        failed_mid = sum(sum(nodes[r].stats['failed'].values()) for r in ('reader1', 'reader2'))
        w.run(until=600 + 76 + 600)
        ok_after = sum(nodes[r].stats['ok'] for r in ('reader1', 'reader2'))
        failed = sum(sum(nodes[r].stats['failed'].values()) for r in ('reader1', 'reader2')) - failed_mid
        self.assertEqual(ok_after, ok_mid)  # not one read succeeded in ten minutes
        self.assertGreater(failed, 30)
        sent_mid = nodes['writer1'].stats['sent_samples']
        FINDINGS['reads'] = {'reads_failed_in_10_min': failed, 'reads_ok_in_10_min': ok_after - ok_mid,
                             'writer_retries': nodes['writer1'].stats['retries'], 'writer_sent_by_end': sent_mid}

    def test_one_host_loss_loses_no_acknowledged_sample(self):
        """RF 3 with a write quorum of 2: an acknowledged sample is in at least two ingesters' WALs, and in
        practice in three, so one lost host, page cache and all, loses nothing a reader can see."""
        cfg = config(series=6000, readers=False)
        w = World(seed=3)
        nodes = v1.deploy_sim(w, cfg)
        w.run(until=600)
        w.crash('ing3', host=True)
        w.run(until=900)

        async def main(rt):
            nodes['ing3'] = v1.start(rt, 'ing3', cfg)
        w.restart('ing3', main)  # the host comes back with what its disk kept
        lost, acked = query_all(w, nodes, at=1200)
        self.assertGreater(acked, 0)
        self.assertEqual(lost, {})
        FINDINGS['one_host'] = {'acked_samples': acked, 'lost_samples': 0,
                                'ing3_torn_bytes': nodes['ing3'].stats['torn_bytes']}

    def test_two_host_losses_inside_the_unsynced_window_lose_samples(self):
        """A finding, from the WAL's durability (Prometheus hands each record to the OS and fsyncs a segment
        only when it cuts the next; ext4 writes data back after about 30 s) and the write quorum: while one
        ingester is restarting, the series it owns are acknowledged by their two other owners alone, in
        page cache; if both of those hosts are lost within half a minute, those samples are gone, though
        every write was acknowledged and no single failure was outside the design."""
        cfg = config(series=6000, readers=False)
        w = World(seed=4)
        nodes = v1.deploy_sim(w, cfg)
        w.run(until=600)
        w.crash('ing1')  # a process restart, as a rollout does; back after the kubelet's 10 s
        w.run(until=615)
        w.crash('ing2', host=True)
        w.crash('ing3', host=True)
        w.run(until=700)
        for name in ('ing2', 'ing3'):
            async def main(rt, name=name):
                nodes[name] = v1.start(rt, name, cfg)
            w.restart(name, main)
        lost, acked = query_all(w, nodes, at=1000)
        lost_samples = sum(n * len(ts) for n, ts in lost.values())  # integer sum
        self.assertGreater(lost_samples, 0)
        stamps = [t for _, ts in lost.values() for t in ts]
        self.assertGreaterEqual(min(stamps), 600 * 1000 - 30_000)  # only from the window around the restart
        self.assertLessEqual(max(stamps), 615 * 1000)
        FINDINGS['two_hosts'] = {'acked_samples': acked, 'lost_samples': lost_samples, 'series_hit': len(lost),
                                 'window_s': [min(stamps) / 1000, max(stamps) / 1000]}

    @classmethod
    def tearDownClass(cls):
        if FINDINGS:
            print('\nFINDINGS ' + json.dumps(FINDINGS, sort_keys=True))


if __name__ == '__main__':
    unittest.main()

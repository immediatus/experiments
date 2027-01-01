"""The key-value medium on a consensus store: a Consul-like server and dskit's Consul client.

Server behaviour is Consul's, as its API documents it:
- every write is a Raft log entry, durable before it applies, and concurrent writes share one fsync;
- a check-and-set with index 0 creates only, and with any other index must match the key's ModifyIndex;
- a blocking read returns once the key's index passes the caller's, or after the wait plus up to 1/16 of
  it as jitter;
- a restarted server replays its log and serves nothing until it has elected itself leader.

Client behaviour is dskit's, read from its source:
- CAS makes up to 10 attempts, sleeping between them for one random delay under `cas-retry-delay` (1 s),
  drawn once per CAS;
- a watch long-polls with a 10 s wait, at most one request a second, and backs off on errors from a
  [1 s, 2 s) window doubling up to a minute;
- a watch delivers only the latest value, so it may skip versions but never goes back.

Run: python3 -m unittest discover -s tests
"""
import random
import tempfile
import unittest

import model_path  # noqa: F401
from cairn.media.kv import Backoff, CasFailed, ConsensusClient, ConsensusServer
from cairn.rt.real import RealCluster
from cairn.rt.sim import World

LEADER = 10.0  # the longest a fresh server takes to elect itself, with a 5 s heartbeat timeout


class Env:
    def __init__(self, seed=1, latency=0.001, **server_kw):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: latency)
        self.kv_rt = self.w.node('consul')
        self.server_kw = server_kw
        self.server = ConsensusServer(self.kv_rt, **server_kw)
        self.out = []

    def client(self, name, **kw):
        rt = self.w.nodes.get(name) or self.w.node(name)
        return rt, ConsensusClient(rt, 'consul', **kw)

    def restart(self):
        def main(rt):
            async def run():
                self.server = ConsensusServer(rt, **self.server_kw)
            return run()
        self.w.restart('consul', main)

    def run(self, until):
        self.w.run(until=until)
        self.w.end()  # a failed task is reported only at the end of a run
        assert not self.w.errors, self.w.errors


def append(name):
    return lambda value: (value or []) + [name]


class Consensus(unittest.TestCase):
    def test_concurrent_cas_writers_all_land(self):
        e = Env()
        rt0, c0 = e.client('creator')

        async def create():
            await rt0.sleep(LEADER - 1)
            await c0.cas('ring', lambda v: [])
        rt0.spawn(create(), 'create')
        for name in ('w1', 'w2', 'w3'):
            rt, c = e.client(name)

            async def write(c=c, name=name):
                await c.rt.sleep(LEADER)
                await c.cas('ring', append(name))
            rt.spawn(write(), 'write')
        e.run(LEADER + 30)
        rt, c = e.client('reader')

        async def read():
            e.out.append(await c.get('ring'))
        rt.spawn(read(), 'read')
        e.run(LEADER + 31)
        self.assertEqual(sorted(e.out[0]), ['w1', 'w2', 'w3'])
        self.assertGreater(e.server.stats['cas_failed'], 0)  # they did collide

    def test_index_zero_creates_only_once(self):
        e = Env()
        results = []
        for name in ('a', 'b'):
            rt = e.w.node(name)

            async def create(rt=rt, name=name):
                await rt.sleep(LEADER)
                out = await rt.rpc('consul', 'kv_cas', {'key': 'k', 'value': name, 'index': 0}, 5.0)
                results.append(out['ok'])
            rt.spawn(create(), 'create')
        e.run(LEADER + 5)
        self.assertEqual(sorted(results), [False, True])

    def test_acknowledged_writes_survive_a_crash_and_the_server_waits_for_leadership(self):
        e = Env()
        rt, c = e.client('w')

        async def write():
            await rt.sleep(LEADER)
            await c.cas('k', lambda v: 'kept')
        rt.spawn(write(), 'write')
        e.run(LEADER + 5)
        e.w.crash('consul', host=True)
        e.restart()
        early = []

        async def probe():
            await rt.sleep(4.0)  # inside the shortest election, 5 s
            try:
                await rt.rpc('consul', 'kv_get', {'key': 'k', 'index': 0, 'wait': 0}, 1.0)
                early.append('served')
            except Exception as err:  # noqa: BLE001 - which error is the point
                early.append(type(err).__name__)
            await rt.sleep(LEADER + 1)
            early.append(await c.get('k'))
        rt.spawn(probe(), 'probe')
        e.run(2 * LEADER + 20)
        self.assertEqual(early, ['RpcError', 'kept'])

    def test_concurrent_writes_share_one_fsync(self):
        # a slow device: 20 ms per sync. Ten writes one after another would take 200 ms; grouped, ~40
        e = Env()
        e.w.disk_profile({'latency': 0.020, 'iops': 1e6, 'bandwidth': 1e12}, host='consul')
        done = []
        for i in range(10):
            rt = e.w.node('c%d' % i)

            async def write(rt=rt, i=i):
                await rt.sleep(LEADER)
                await rt.rpc('consul', 'kv_cas', {'key': 'k%d' % i, 'value': i, 'index': 0}, 5.0)
                done.append(rt.monotonic() - LEADER)
            rt.spawn(write(), 'write')
        e.run(LEADER + 5)
        self.assertEqual(len(done), 10)
        self.assertLess(max(done), 0.050)


class Cas(unittest.TestCase):
    def test_cas_against_a_crashed_server_raises_after_ten_attempts(self):
        took = []
        for seed in range(40):
            e = Env(seed=seed)
            e.w.crash('consul')
            rt, c = e.client('w')

            async def write(rt=rt, c=c, e=e):
                try:
                    await c.cas('k', lambda v: 'x')
                    e.out.append('ok')
                except CasFailed:
                    e.out.append('failed')
                    took.append(rt.monotonic())
            rt.spawn(write(), 'write')
            e.run(60)
            self.assertEqual(e.out, ['failed'])
            self.assertEqual(c.attempts, 10)
        # nine sleeps of one delay drawn once per CAS from U(0, 1 s): mean 4.5 s, and a spread of
        # 9 x 0.29 = 2.6 s (a fresh draw per retry would give 0.87 s)
        mean = sum(took) / len(took)
        sd = (sum((t - mean) ** 2 for t in took) / (len(took) - 1)) ** 0.5
        self.assertTrue(3.5 < mean < 5.5, mean)
        self.assertTrue(1.8 < sd < 3.4, sd)
        self.assertLess(max(took), 9.0 + 0.1)

    def test_a_callback_returning_none_writes_nothing(self):
        e = Env()
        rt, c = e.client('w')

        async def write():
            await rt.sleep(LEADER)
            await c.cas('k', lambda v: None)
            e.out.append(await c.get('k'))
        rt.spawn(write(), 'write')
        e.run(LEADER + 5)
        self.assertEqual(e.out, [None])
        self.assertEqual(e.server.stats['writes'], 0)


class Watch(unittest.TestCase):
    def test_a_watch_never_goes_back_and_the_rate_limit_skips_versions(self):
        e = Env()
        rt, writer = e.client('w')
        wrt, watcher = e.client('watcher')
        seen = []

        async def write():
            await rt.sleep(LEADER)
            for _ in range(20):
                await writer.cas('n', lambda v: (v or 0) + 1)
                await rt.sleep(0.2)

        async def watch():
            await wrt.sleep(LEADER)

            def got(value):
                seen.append(value)
                return value < 20
            await watcher.watch_key('n', got)
        rt.spawn(write(), 'write')
        wrt.spawn(watch(), 'watch')
        e.run(LEADER + 30)
        self.assertEqual(seen[-1], 20)
        self.assertEqual(seen, sorted(set(seen)))  # strictly increasing
        self.assertLess(len(seen), 10)  # about one a second over four seconds of writes

    def test_an_idle_watch_polls_once_per_wait(self):
        e = Env()
        rt, writer = e.client('w')
        wrt, watcher = e.client('watcher')
        seen = []

        async def setup():
            await rt.sleep(LEADER)
            await writer.cas('k', lambda v: 'v')

        async def watch():
            await wrt.sleep(LEADER + 1)
            await watcher.watch_key('k', lambda v: seen.append(v) or True)
        rt.spawn(setup(), 'setup')
        wrt.spawn(watch(), 'watch')
        e.run(LEADER + 1 + 106)
        self.assertEqual(seen, ['v'])  # timeouts return the same index: no callback
        # the writer's read and the watch's first read; then, one rate-limited second later (t = 12),
        # a long poll every 10 to 10.625 s: 10 or 11 of them start before the run ends at t = 117
        self.assertIn(e.server.stats['reads'], range(12, 14))

    def test_a_watch_backs_off_while_the_server_is_down_and_resumes(self):
        e = Env()
        rt, writer = e.client('w')
        wrt, watcher = e.client('watcher')
        seen = []

        async def watch():
            await wrt.sleep(LEADER)
            await watcher.watch_key('k', lambda v: seen.append(v) or v != 'after')

        async def write():
            await rt.sleep(LEADER)
            await writer.cas('k', lambda v: 'before')
            await rt.sleep(1.0)
            e.w.crash('consul')
            await rt.sleep(30.0)
            e.restart()
            await rt.sleep(LEADER + 1)
            await writer.cas('k', lambda v: 'after')
        rt.spawn(write(), 'write')
        wrt.spawn(watch(), 'watch')
        e.run(LEADER + 120)
        self.assertEqual(seen, ['before', 'after'])
        # 30 s down and up to 10 s electing: backoff windows [1,2), [2,4), ..., [16,32) give about six
        # errors; without backoff the rate limit alone would allow about forty
        self.assertIn(watcher.errors, range(4, 10))


class BackoffTest(unittest.TestCase):
    def test_backoff_windows_double_up_to_the_maximum(self):
        b = Backoff(random.Random(1), 1.0, 60.0)
        delays = [b.next_delay() for _ in range(10)]
        windows = [(1, 2), (2, 4), (4, 8), (8, 16), (16, 32), (32, 60), (32, 60), (32, 60)]
        for d, (lo, hi) in zip(delays, windows):
            self.assertTrue(lo <= d < hi, (d, lo, hi))
        b.reset()
        self.assertLess(b.next_delay(), 2.0)


class RealMode(unittest.TestCase):
    def test_same_client_and_server_in_real_mode(self):
        with tempfile.TemporaryDirectory(prefix='cairn-kv-') as base:
            cluster = RealCluster(base, seed=1)
            srv = cluster.node('consul')

            async def main():
                ConsensusServer(srv, election_timeout=0.05)
            cluster.spawn(srv, main(), 'main')
            c = cluster.node('c')
            client = ConsensusClient(c, 'consul', cas_retry_delay=0.05)
            out = []

            async def run():
                await c.sleep(0.3)
                await client.cas('k', lambda v: (v or 0) + 1)
                await client.cas('k', lambda v: (v or 0) + 1)
                out.append(await client.get('k'))
            cluster.spawn(c, run(), 'run')
            cluster.run(30.0, until=lambda: out)
            cluster.close()
            self.assertEqual(cluster.errors, [])
            self.assertEqual(out, [2])


if __name__ == '__main__':
    unittest.main()

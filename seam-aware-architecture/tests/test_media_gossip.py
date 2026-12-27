"""The gossip medium: hashicorp/memberlist with dskit's memberlist KV, at Mimir's defaults.

See the module docstring of cairn.media.gossip for the rules, each from the programs' source. These tests
pin the timing the medium's inside is made of: the loops' ticker, dissemination, failure detection,
anti-entropy, and the split that only a rejoin repairs (Mimir issue #16254).

Run: python3 -m unittest discover -s tests
"""
import math
import os
import subprocess
import sys
import unittest

import model_path  # noqa: F401
from cairn.media.gossip import GossipNode, Ticker
from cairn.media.kv import CasFailed
from cairn.rt.sim import World


class Lww:
    """A last-writer-wins map: field -> [timestamp, value]. Merge is commutative, associative and
    idempotent, and the change is the fields that won."""

    def __init__(self):
        self.local_cas = []

    def merge(self, local, incoming, local_cas=False):
        self.local_cas.append(local_cas)
        local = dict(local or {})
        change = {f: v for f, v in sorted(incoming.items()) if f not in local or v > local[f]}
        if not change:
            return local, None
        local.update(change)
        return local, change

    def content(self, change):
        return set(change)


class CasTest(unittest.TestCase):
    def setUp(self):
        self.w = World(seed=1)
        self.codec = Lww()
        self.node = GossipNode(self.w.node('a'), [], {'k': self.codec})
        self.out = []

    def go(self, coro):
        self.w.nodes['a'].spawn(coro, 'test')
        self.w.run(until=30)
        self.assertEqual(self.w.errors, [])

    def test_a_cas_over_a_value_is_merged_as_local(self):
        # the first value is stored without a merge; later CASes merge with localCAS set, which lets a
        # codec turn an entry missing from the new value into a tombstone
        async def run():
            await self.node.cas('k', lambda v: {'a': [1, 'x']})
            await self.node.cas('k', lambda v: {'b': [1, 'y']})
        self.go(run())
        self.assertEqual(self.codec.local_cas, [True])

    def test_a_cas_the_merge_cannot_see_is_retried_a_second_later(self):
        # the ring stamps entries in whole seconds; a write in the same second as the last one is no
        # change to the merge, so dskit sleeps 1 s and runs the update function again
        rt = self.w.nodes['a']

        async def run():
            await self.node.cas('k', lambda v: {'a': [int(rt.wall()), 'x']})
            t0 = rt.monotonic()
            await self.node.cas('k', lambda v: {'a': [int(rt.wall()), 'a']})
            self.out.append(rt.monotonic() - t0)
            self.out.append(await self.node.get('k'))
        self.go(run())
        self.assertAlmostEqual(self.out[0], 1.0, delta=0.01)
        self.assertEqual(self.out[1]['a'][1], 'a')

    def test_a_cas_that_never_changes_anything_fails_after_ten_attempts(self):
        async def run():
            await self.node.cas('k', lambda v: {'a': [5, 'x']})
            try:
                await self.node.cas('k', lambda v: {'a': [5, 'x']})
            except CasFailed:
                self.out.append(self.w.nodes['a'].monotonic())
        self.go(run())
        self.assertEqual(len(self.out), 1)
        self.assertAlmostEqual(self.out[0], 9.0, delta=0.01)  # nine sleeps between ten attempts

    def test_readers_get_copies(self):
        async def run():
            await self.node.cas('k', lambda v: {'a': [1, 'x']})
            v = await self.node.get('k')
            v['a'] = 'mutated'
            self.out.append(await self.node.get('k'))
        self.go(run())
        self.assertEqual(self.out, [{'a': [1, 'x']}])


class TickerTest(unittest.TestCase):
    def test_a_long_job_leaves_one_tick_pending_and_drops_the_rest(self):
        # Go's time.Ticker: its channel holds one tick, so after a job that spans 8 ticks the loop runs
        # again at once, then returns to the original grid
        w = World(seed=1)
        rt = w.node('a')
        starts = []

        async def loop():
            ticker = Ticker(rt, 5.0, first=5.0)
            for job in (40.0, 1.0, 1.0):
                await ticker.wait()
                starts.append(w.now())
                await rt.sleep(job)
        rt.spawn(loop(), 'loop')
        w.run()
        self.assertEqual(starts, [5.0, 45.0, 50.0])
        self.assertEqual(w.errors, [])


def cluster(seed, n=20, **params):
    w = World(seed=seed)
    w.net.latency(lambda rng, src, dst: 0.0005)
    names = ['n%d' % i for i in range(n)]
    nodes = {name: GossipNode(w.node(name), names[:3], {'k': Lww()}, **params) for name in names}
    return w, names, nodes


def isolate(w, names, who, cut=True):
    for other in names:
        if other != who:
            for a, b in ((who, other), (other, who)):
                (w.net.block if cut else w.net.unblock)(a, b)


def split(nodes, names, who):
    """Both sides have forgotten each other: the isolated node knows only itself, and nobody knows it."""
    return set(nodes[who].members) == {who} and all(nodes[o].state_of(who) is None for o in names if o != who)


def merged(nodes, names, who):
    return len(nodes[who].alive()) == len(names) and all(nodes[o].state_of(who) == 'alive' for o in names)


class CutTest(unittest.TestCase):
    """A scenario partitions gossip through the node's public cut: packets across it fail as send errors without
    taking a writer, push-pulls across it fail after the stream timeout, and heal restores both."""

    def test_a_cut_isolates_a_node_and_heal_lets_its_packets_through_again(self):
        w, names, nodes = cluster(3)
        w.run(until=40)
        zone = {'n7'}
        for name, node in nodes.items():
            node.cut(lambda target, name=name: (name in zone) != (target in zone))
        errors, sent = nodes['n7'].stats['send_errors'], nodes['n7'].stats['sent']
        w.run(until=40 + 200)
        self.assertGreater(nodes['n7'].stats['send_errors'], errors)
        self.assertEqual(nodes['n7'].stats['sent'], sent)
        self.assertTrue(all(nodes[o].state_of('n7') in ('dead', None) for o in names if o != 'n7'))
        for node in nodes.values():
            node.heal()
        errors = nodes['n7'].stats['send_errors']
        w.run(until=40 + 260)
        self.assertGreater(nodes['n7'].stats['sent'], sent)
        self.assertEqual(nodes['n7'].stats['send_errors'], errors)


class DisseminationTest(unittest.TestCase):
    def test_an_update_reaches_every_node_in_a_few_gossip_rounds(self):
        # epidemic bound: log_{1+f} N rounds to reach most nodes plus ln(N) / f to reach the last ones,
        # with f = gossip_nodes = 3 and N = 20, plus two rounds for the ticker's phase and the first hop
        rounds = math.log(20, 4) + math.log(20) / 3 + 2
        worst = []
        for seed in range(30):
            w, names, nodes = cluster(seed)
            w.run(until=40)
            seen = {}
            for name in names:
                async def watch(name=name):
                    await nodes[name].watch_key('k', lambda v: seen.setdefault(name, w.now()) and False)
                w.nodes[name].spawn(watch(), 'watch')

            async def update():
                await nodes['n5'].cas('k', lambda v: {'a': [1, 'x']})
            w.nodes['n5'].spawn(update(), 'update')
            w.run(until=45)
            self.assertEqual(len(seen), 20, seed)
            worst.append(max(seen.values()) - 40)
            self.assertEqual(w.errors, [])
        self.assertLess(max(worst), rounds * 0.2)
        self.assertGreater(min(worst), 0.2)  # more than one round: it is an epidemic, not a broadcast

    def test_every_node_learns_every_member_after_joining_three_seeds(self):
        w, names, nodes = cluster(3)
        w.run(until=40)
        self.assertEqual({len(nodes[n].alive()) for n in names}, {20})


class FailureDetectionTest(unittest.TestCase):
    def test_a_crashed_node_is_declared_dead_once_confirmations_shorten_the_suspicion(self):
        # n = 20: the suspicion runs from 6 * 26.0 s down to 4 * log10(20) * 5 s = 26.0 s after
        # k = 2 confirmations; the probes that find the crash and confirm it add up to a few intervals
        lo = 4 * math.log10(20) * 5.0
        hi = 6 * lo
        times = []
        for seed in range(30):
            w, names, nodes = cluster(seed)
            w.run(until=40)
            w.crash('n7')
            t0, first = w.now(), {}
            while len(first) < 19 and w.now() < t0 + hi + 20:
                w.run(until=w.now() + 0.5)
                for name in names:
                    if name != 'n7' and name not in first and nodes[name].state_of('n7') in ('dead', None):
                        first[name] = w.now() - t0
            self.assertEqual(len(first), 19, seed)
            times.append(max(first.values()))
        times.sort()
        median = times[len(times) // 2]
        self.assertGreater(times[0], lo)
        self.assertLess(median, lo + 3 * 5.0)
        self.assertLess(times[-1], hi + 2 * 5.0)

    def test_a_partition_shorter_than_the_suspicion_ends_with_everyone_alive(self):
        # 15 s isolation under 10% loss: n9 is suspected, then refutes with a higher incarnation. Loss
        # alone raises false suspicions of other members too (a fifth of dials miss the 0.5 s timeout),
        # and each is refuted in time. n9's own suspicion began during the cut, so it can run out
        # before a refutation gets through the loss: n9 is then declared dead, hears it, and comes back
        late = 0
        for seed in range(10):
            w, names, nodes = cluster(seed)
            w.net.drop_rate(0.1)
            w.run(until=40)
            isolate(w, names, 'n9')
            seen = set()
            while w.now() < 55 + 60:
                if abs(w.now() - 55) < 1e-9:
                    isolate(w, names, 'n9', cut=False)
                w.run(until=round(w.now() + 0.5, 6))
                seen |= {(m, nodes[o].state_of(m)) for o in names for m in names}
            self.assertEqual({m for m, state in seen if state == 'dead'} - {'n9'}, set(), seed)
            self.assertIn('suspect', {state for m, state in seen if m != 'n9'}, seed)
            late += ('n9', 'dead') in seen
            self.assertEqual({nodes[o].state_of('n9') for o in names}, {'alive'}, seed)
            self.assertGreaterEqual(nodes['n9'].stats['refutes'], 1, seed)
            self.assertGreater(nodes['n9'].members['n9'].inc, 1, seed)
        self.assertLess(late, 5)

    def test_a_minute_long_partition_under_loss_converges_within_two_push_pull_intervals(self):
        # past the 26 s suspicion the peers declare n9 dead, but n9, slowed by its own failed probes,
        # still knows them; its gossip and pings reach them after the heal, and it refutes
        for seed in range(10):
            w, names, nodes = cluster(seed)
            w.net.drop_rate(0.1)
            w.run(until=40)
            isolate(w, names, 'n9')
            w.run(until=100)
            self.assertEqual({nodes[o].state_of('n9') for o in names if o != 'n9'} - {'dead', None}, set())
            isolate(w, names, 'n9', cut=False)
            back = None
            while back is None and w.now() < 100 + 2 * 30.0:
                w.run(until=round(w.now() + 0.5, 6))
                if (all(nodes[o].state_of('n9') == 'alive' for o in names)
                        and all(nodes['n9'].state_of(o) in ('alive', 'suspect') for o in names)):
                    back = w.now() - 100
            self.assertIsNotNone(back, seed)

    def test_an_isolated_node_slows_its_own_probing_and_forgets_its_peers_last(self):
        # Lifeguard: every probe n9 sends fails, so its awareness climbs to 7 and each probe takes
        # 8 x 5 s; its peers drop n9 within a suspicion and a gossip-to-the-dead window
        w, names, nodes = cluster(2, n=10)
        w.run(until=40)
        isolate(w, names, 'n9')
        t, others_done, own_done = 40, None, None
        while own_done is None and t < 3000:
            t += 5
            w.run(until=t)
            if others_done is None and all(nodes[o].state_of('n9') is None for o in names if o != 'n9'):
                others_done = t - 40
            if set(nodes['n9'].members) == {'n9'}:
                own_done = t - 40
        self.assertEqual(nodes['n9'].awareness, 7)
        self.assertLess(others_done, 6 * 20.0 + 30 + 2 * 5.0)
        # unscaled it would take 9 probes of 5 s plus the 120 s suspicion; scaled, most probes take 40 s
        self.assertGreater(own_done, 6 * 20.0 + 9 * 5.0 * 4)

    def test_a_ping_to_a_suspect_carries_the_suspicion_so_it_is_refuted_at_once(self):
        # after a 20 s cut, n9 learns it is suspected from the next probe it answers, not from gossip
        # whose retransmissions ran out during the cut
        delays = []
        for seed in range(20):
            w, names, nodes = cluster(seed)
            w.run(until=40)
            isolate(w, names, 'n9')
            w.run(until=60)
            isolate(w, names, 'n9', cut=False)
            while w.now() < 120 and nodes['n9'].stats['refutes'] == 0:
                w.run(until=round(w.now() + 0.1, 6))
            delays.append(w.now() - 60)
        delays.sort()
        self.assertLess(delays[len(delays) // 2], 5.0)  # one probe interval

    def test_dead_members_get_gossip_for_thirty_seconds_and_nothing_after(self):
        # probes skip the dead, push-pull picks only the alive, and gossip reaches the dead only within
        # gossip_to_dead_nodes_time of the death; the crashed process's host refuses every dial. A key
        # written every second keeps the gossip queues from running empty
        w, names, nodes = cluster(4)

        async def writer():
            for i in range(400):
                await nodes['n0'].cas('k', lambda v, i=i: {'f%d' % i: [i, 'x']})
                await w.nodes['n0'].sleep(1.0)
        w.nodes['n0'].spawn(writer(), 'writer')
        w.run(until=40)
        w.crash('n7')
        dead_at = {}
        while w.now() < 400:
            w.run(until=round(w.now() + 0.1, 6))
            for name in names:
                m = nodes[name].members.get('n7')
                if name != 'n7' and name not in dead_at and m is not None and m.state == 'dead':
                    dead_at[name] = m.changed
        self.assertEqual(len(dead_at), 19)
        after = [(t, src, method) for t, src, dst, method in w.recorder.calls
                 if dst == 'n7' and src in dead_at and t > dead_at[src]]
        self.assertEqual({method for t, src, method in after}, {'ml_packet'})
        self.assertLessEqual(max(t - dead_at[src] for t, src, method in after), 30.0 + 0.2)
        self.assertGreater(len(after), 19 * 5)

    def test_a_packet_waits_at_most_a_second_for_one_of_five_writers(self):
        # dials into a cut hold all five writers for their 2 s timeout; of 20 packets sent at once, 5 are
        # written and 15 are dropped after the 1 s acquire timeout
        w = World(seed=1)
        w.net.latency(lambda rng, src, dst: 0.0005)
        node = GossipNode(w.node('a'), [], {}, packet_dial_timeout=2.0)
        w.node('b')
        w.net.block('a', 'b')
        done = []

        async def burst():
            for i in range(20):
                w.nodes['a'].spawn(node._send('b', [{'type': 'ping', 'seq': i, 'target': 'b'}]), 'send')
            await w.nodes['a'].sleep(3.0)
            done.append(w.now())
        w.nodes['a'].spawn(burst(), 'burst')
        w.run(until=4.0)
        self.assertEqual(node.stats['dropped'], 15)
        self.assertEqual(node.stats['send_errors'], 5)


class SplitBrainTest(unittest.TestCase):
    """Mimir issue #16254: once both sides have forgotten each other, only a rejoin brings them back."""

    def run_split(self, seed, rejoin):
        w, names, nodes = cluster(seed, n=10, rejoin_interval=rejoin)
        w.run(until=40)
        isolate(w, names, 'n9')
        t = 40
        while not split(nodes, names, 'n9'):
            t += 5
            w.run(until=t)
            self.assertLess(t, 3000)

        async def update():
            await nodes['n0'].cas('k', lambda v: {'b': [t, 'during the split']})
        w.nodes['n0'].spawn(update(), 'update')
        w.run(until=t + 1)
        isolate(w, names, 'n9', cut=False)
        heal, back = w.now(), None
        while w.now() < heal + 600:
            w.run(until=w.now() + 5)
            if back is None and merged(nodes, names, 'n9'):
                back = w.now() - heal
        self.assertEqual(w.errors, [])
        return nodes, back

    def test_without_rejoin_the_split_outlives_the_partition(self):
        for seed in range(3):
            nodes, back = self.run_split(seed, 0.0)
            self.assertIsNone(back, seed)
            self.assertEqual(nodes['n9'].alive(), ['n9'])
            self.assertIsNone(nodes['n9'].kv.get('k'))  # the update made during the split never arrives

    def test_a_rejoin_interval_repairs_the_split(self):
        for seed in range(3):
            nodes, back = self.run_split(seed, 60.0)
            self.assertIsNotNone(back, seed)
            self.assertLessEqual(back, 60.0 + 30.0)  # the next rejoin, then one round of gossip
            self.assertIn('b', nodes['n9'].kv['k'])  # push-pull carried the missed update


class FastJoinTest(unittest.TestCase):
    """dskit's fastJoinMembersOnStartup: a starting process exchanges state with a few members, one at a time, before
    anything that reads the store starts, and joins the whole list afterwards."""

    def join(self, seeds, up=20):
        w, names, nodes = cluster(1, n=20)

        async def write():
            await nodes['n0'].cas('k', lambda v: {'a': 1})
        nodes['n0'].rt.spawn(write(), 'write')
        for name in names[up:]:
            w.crash(name)
        w.run(until=60)
        rt, out = w.node('late'), []
        node = GossipNode(rt, seeds or names, {'k': Lww()}, defer_join=True)

        async def main():
            before = await node.get('k')
            out.append((before, await node.fast_join(), await node.get('k'), node.stats['joins'], w.now()))
        rt.spawn(main(), 'main')
        w.run(until=80)
        self.assertEqual(w.errors, [])
        return node, out[0]

    def test_a_starting_process_holds_the_store_after_exchanging_state_with_eight_of_twenty(self):
        node, (before, reached, value, joins, _) = self.join(None)
        self.assertEqual((before, reached, value, joins), (None, 8, {'a': 1}, 8))  # 4 x ceil(log10(21))
        self.assertEqual(node.stats['joins'], 28)  # then the whole list, in the background

    def test_members_that_do_not_answer_are_skipped(self):
        _, (_, reached, value, _, _) = self.join(None, up=3)
        self.assertEqual((reached, value), (3, {'a': 1}))

    def test_with_nobody_there_it_reaches_none(self):
        _, (_, reached, value, _, at) = self.join(['n19', 'n18'], up=3)
        self.assertEqual((reached, value), (0, None))


class DiscoveryTest(unittest.TestCase):
    """Seeds given as a function are looked up at every join: a headless service lists the pods ready then."""

    def test_a_process_that_finds_nobody_at_first_joins_once_somebody_is_listed(self):
        w, names, nodes = cluster(1, n=5)
        listed = []
        node = GossipNode(w.node('late'), lambda: list(listed), {'k': Lww()}, defer_join=True)
        reached = []

        async def main():
            reached.append(await node.fast_join())
        node.rt.spawn(main(), 'main')
        w.run(until=5)
        self.assertEqual((reached, node.alive()), ([0], ['late']))
        listed.extend(['late', 'n1'])  # itself too, as the service lists every ready member
        w.run(until=40)
        self.assertEqual(node.alive(), sorted(names + ['late']))
        self.assertEqual(node.stats['joins'], 1)


class LeaveTest(unittest.TestCase):
    """dskit's stopping: send out what this process wrote, then tell the members it is leaving."""

    def leave(self, graceful):
        w, names, nodes = cluster(1, n=10)
        w.run(until=60)
        gone = nodes['n7']

        async def stop():
            await gone.cas('k', lambda v: {'last': 7})
            if graceful:
                await gone.leave()
            w.after(0.0, lambda: w.crash('n7'))
        gone.rt.spawn(stop(), 'stop')
        w.run(until=64)
        self.assertEqual(w.errors, [])
        others = [nodes[n] for n in names if n != 'n7']
        return [n.kv.get('k') for n in others], {n.state_of('n7') for n in others}, w.nodes['n7'].alive

    def test_a_leaving_members_last_write_and_its_departure_reach_everybody(self):
        values, states, alive = self.leave(True)
        self.assertEqual((values, states, alive), ([{'last': 7}] * 9, {'dead'}, False))

    def test_its_own_updates_are_out_before_it_says_that_it_leaves(self):
        w, names, nodes = cluster(1, n=10)
        w.run(until=60)
        gone, queued, broadcast = nodes['n7'], [], nodes['n7']._broadcast

        def watch(msg):
            if msg['type'] == 'dead':
                queued.append(len(gone.kv_local))
            broadcast(msg)
        gone._broadcast = watch

        async def stop():
            await gone.cas('k', lambda v: {'last': 7})
            await gone.leave()
        gone.rt.spawn(stop(), 'stop')
        w.run(until=64)
        self.assertEqual(queued, [0])

    def test_a_process_that_dies_at_once_takes_its_last_write_with_it(self):
        values, states, _ = self.leave(False)
        self.assertEqual((values, states), ([None] * 9, {'alive'}))

    def test_a_member_started_again_under_its_name_is_alive_to_all(self):
        w, names, nodes = cluster(1, n=10)
        w.run(until=60)
        gone = nodes['n7']

        async def stop():
            await gone.leave()
            w.after(0.0, lambda: w.crash('n7'))

        async def again(rt):
            nodes['n7'] = GossipNode(rt, names[:3], {'k': Lww()}, defer_join=True)
            await nodes['n7'].fast_join()
        gone.rt.spawn(stop(), 'stop')
        w.run(until=64)
        w.restart('n7', again)
        w.run(until=70)
        self.assertEqual({nodes[n].state_of('n7') for n in names if n != 'n7'}, {'alive'})
        self.assertEqual(nodes['n7'].alive(), sorted(names))


class DeterminismTest(unittest.TestCase):
    def test_a_gossip_run_is_identical_under_hash_seeds(self):
        out = []
        for hash_seed in ('0', '1'):
            env = dict(os.environ, PYTHONHASHSEED=hash_seed)
            out.append(subprocess.run([sys.executable, '-c', RUN], env=env, capture_output=True, text=True,
                                      check=True, cwd=HERE).stdout.split())
        self.assertEqual(out[0], out[1])
        self.assertGreater(int(out[0][0]), 1000)


HERE = os.path.dirname(os.path.abspath(__file__))
RUN = '''
import test_media_gossip as t
w, names, nodes = t.cluster(5, n=12)
w.net.drop_rate(0.05)
w.run(until=30)
w.crash('n4')
t.isolate(w, names, 'n7')
w.run(until=60)
t.isolate(w, names, 'n7', cut=False)
w.run(until=200)
print(len(w.recorder.calls), w.trace_hash())
'''

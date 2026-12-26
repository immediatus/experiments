"""The partition ring: tokens, key lookup, shuffle shards with lookback, and the gossip merge.

Run: python3 -m unittest discover -s tests -p test_media_partition_ring.py
"""
import unittest

import model_path  # noqa: F401
from tally.media.partition_ring import (
    ACTIVE,
    DELETED,
    INACTIVE,
    OWNER_ACTIVE,
    OWNER_DELETED,
    PENDING,
    PartitionCodec,
    PartitionRing,
    spread_minimizing_tokens,
)

UINT32 = 2 ** 32


def desc(states: dict, ts: dict | None = None, owners: dict | None = None) -> dict:
    """A descriptor with the given partition states, state timestamps and owners {owner: partition}."""
    ts = ts or {}
    return {'partitions': {str(p): {'id': p, 'tokens': spread_minimizing_tokens(p), 'state': s,
                                    'state_timestamp': ts.get(p, 0)} for p, s in states.items()},
            'owners': {o: {'partition': p, 'state': OWNER_ACTIVE, 'updated_timestamp': 0}
                       for o, p in (owners or {}).items()}}


def shares(n: int) -> list[float]:
    """The share of the token space each of partitions 0..n-1 owns (a token owns the range ending at it)."""
    owner = sorted((t, p) for p in range(n) for t in spread_minimizing_tokens(p))
    got = [0] * n
    for k, (t, p) in enumerate(owner):
        prev = owner[k - 1][0]
        got[p] += (t - prev) % UINT32
    return [g / UINT32 for g in got]


class Tokens(unittest.TestCase):
    def test_tokens_are_deterministic_unique_sorted_and_multiples_of_eight(self):
        for p in range(8):
            t = spread_minimizing_tokens(p)
            self.assertEqual(t, spread_minimizing_tokens(p))
            self.assertEqual(len(t), 512)
            self.assertEqual(t, sorted(set(t)))
            self.assertTrue(all(x % 8 == 0 for x in t))
        everyone = [x for p in range(8) for x in spread_minimizing_tokens(p)]
        self.assertEqual(len(everyone), len(set(everyone)))

    def test_n_partitions_own_equal_shares_within_two_percent(self):
        for n in range(1, 9):
            with self.subTest(n=n):
                for s in shares(n):
                    self.assertAlmostEqual(s, 1 / n, delta=0.02 / n)


class Lookup(unittest.TestCase):
    def test_a_key_goes_to_the_next_active_partition(self):
        ring = PartitionRing(desc({0: ACTIVE, 1: PENDING, 2: INACTIVE, 3: ACTIVE}))
        for key in range(0, UINT32, UINT32 // 997):
            self.assertIn(ring.active_partition_for_key(key), (0, 3))
        # a key just after a token of partition 1 walks on past 1 and 2
        t1 = spread_minimizing_tokens(1)[5]
        self.assertIn(ring.active_partition_for_key(t1), (0, 3))

    def test_a_key_equal_to_a_token_goes_to_the_next_token(self):
        # dskit's searchToken takes the first token strictly greater than the key
        ring = PartitionRing(desc({0: ACTIVE, 1: ACTIVE}))
        tokens = sorted((t, p) for p in (0, 1) for t in spread_minimizing_tokens(p))
        for k in (0, 7, 300, len(tokens) - 1):
            key = tokens[k][0]
            nxt = tokens[(k + 1) % len(tokens)][1]
            self.assertEqual(ring.active_partition_for_key(key), nxt)
            self.assertEqual(ring.active_partition_for_key(key - 1 if key else UINT32 - 1), tokens[k][1])

    def test_no_active_partition_is_an_error(self):
        with self.assertRaises(LookupError):
            PartitionRing(desc({0: PENDING})).active_partition_for_key(5)


class Shards(unittest.TestCase):
    def test_a_shard_larger_than_the_partitions_is_every_active_partition(self):
        ring = PartitionRing(desc({0: ACTIVE, 1: ACTIVE, 2: ACTIVE, 3: PENDING, 4: INACTIVE}))
        for size in (0, 3, 4, 9):
            with self.subTest(size=size):
                self.assertEqual(ring.shuffle_shard('t', size).partition_ids(), [0, 1, 2])
                self.assertEqual(ring.shuffle_shard_size(size), 3)

    def test_a_shard_is_stable_and_has_the_size_asked(self):
        ring = PartitionRing(desc({p: ACTIVE for p in range(8)}))
        a = ring.shuffle_shard('tenant-1', 3).partition_ids()
        self.assertEqual(a, ring.shuffle_shard('tenant-1', 3).partition_ids())
        self.assertEqual(len(a), 3)
        self.assertEqual(ring.shuffle_shard_size(3), 3)

    def test_the_shard_changes_by_at_most_one_when_a_partition_is_added(self):
        for tenant in ('a', 'b', 'c', 'd', 'e', 'f'):
            with self.subTest(tenant=tenant):
                before = set(PartitionRing(desc({p: ACTIVE for p in range(4)})).shuffle_shard(tenant, 2).partition_ids())
                after = set(PartitionRing(desc({p: ACTIVE for p in range(5)})).shuffle_shard(tenant, 2).partition_ids())
                self.assertLessEqual(len(before - after), 1)

    def test_lookback_keeps_partitions_that_changed_state_within_it(self):
        now, lookback = 100_000, 13 * 3600
        states = {p: ACTIVE for p in range(6)}
        states[4] = INACTIVE
        recent = {4: now - 600}
        ring = PartitionRing(desc(states, recent))
        plain = set(ring.shuffle_shard('t', 6).partition_ids())
        back = set(ring.shuffle_shard_with_lookback('t', 6, lookback, now).partition_ids())
        self.assertNotIn(4, plain)
        self.assertIn(4, back)
        old = PartitionRing(desc(states, {4: now - lookback - 60}))
        self.assertNotIn(4, set(old.shuffle_shard_with_lookback('t', 6, lookback, now).partition_ids()))

    def test_a_partition_activated_within_the_lookback_extends_the_shard(self):
        # the read shard keeps the partition that held the place before the new one came, for every tenant
        now, lookback = 100_000, 13 * 3600
        old = PartitionRing(desc({p: ACTIVE for p in range(4)}))
        grown = PartitionRing(desc({p: ACTIVE for p in range(5)}, {4: now - 60}))
        for size in (1, 2):
            took_the_new_one = 0
            for k in range(40):
                tenant = 'tenant-%d' % k
                before = set(old.shuffle_shard(tenant, size).partition_ids())
                plain = set(grown.shuffle_shard(tenant, size).partition_ids())
                got = set(grown.shuffle_shard_with_lookback(tenant, size, lookback, now).partition_ids())
                self.assertTrue(before <= got, (size, tenant))
                if 4 in plain:
                    took_the_new_one += 1
                    self.assertEqual(got, before | {4}, (size, tenant))
                    self.assertEqual(len(got), size + 1, (size, tenant))
            self.assertGreater(took_the_new_one, 0, size)

    def test_pending_partitions_are_never_in_a_shard(self):
        ring = PartitionRing(desc({0: ACTIVE, 1: PENDING}, {1: 99_990}))
        self.assertEqual(ring.shuffle_shard_with_lookback('t', 0, 3600, 100_000).partition_ids(), [0])

    def test_owners_and_states_are_read_from_the_descriptor(self):
        ring = PartitionRing(desc({0: ACTIVE, 1: PENDING}, owners={'ingester-zone-a-0': 0, 'ingester-zone-b-0': 0}))
        self.assertEqual(ring.owners(0), ['ingester-zone-a-0', 'ingester-zone-b-0'])
        self.assertEqual(ring.owners(1), [])
        self.assertEqual(ring.state(1), PENDING)


class Merge(unittest.TestCase):
    def setUp(self):
        self.codec = PartitionCodec(now=lambda: 500.0)

    def test_merge_keeps_the_newer_state(self):
        local = desc({0: PENDING}, {0: 10})
        incoming = desc({0: ACTIVE}, {0: 20})
        merged, change = self.codec.merge(local, incoming)
        self.assertEqual(merged['partitions']['0']['state'], ACTIVE)
        self.assertEqual(change['partitions']['0']['state'], ACTIVE)
        merged, change = self.codec.merge(incoming, local)
        self.assertEqual(merged['partitions']['0']['state'], ACTIVE)
        self.assertIsNone(change)

    def test_deleted_wins_a_tie(self):
        merged, _ = self.codec.merge(desc({0: ACTIVE}, {0: 30}), desc({0: DELETED}, {0: 30}))
        self.assertEqual(merged['partitions']['0']['state'], DELETED)
        merged, change = self.codec.merge(desc({0: DELETED}, {0: 30}), desc({0: ACTIVE}, {0: 30}))
        self.assertEqual(merged['partitions']['0']['state'], DELETED)
        self.assertIsNone(change)

    def test_a_local_cas_marks_what_the_update_left_out_as_deleted(self):
        local = desc({0: ACTIVE, 1: ACTIVE}, owners={'a': 0, 'b': 1})
        incoming = desc({0: ACTIVE}, owners={'a': 0})
        merged, change = self.codec.merge(local, incoming, local_cas=True)
        self.assertEqual(merged['partitions']['1']['state'], DELETED)
        self.assertEqual(merged['partitions']['1']['state_timestamp'], 500)
        self.assertEqual(merged['owners']['b']['state'], OWNER_DELETED)
        self.assertEqual(self.codec.content(change), {'1', 'b'})

    def test_gossip_without_a_local_cas_deletes_nothing(self):
        merged, change = self.codec.merge(desc({0: ACTIVE, 1: ACTIVE}), desc({0: ACTIVE}))
        self.assertEqual(merged['partitions']['1']['state'], ACTIVE)
        self.assertIsNone(change)

    def test_owner_updates_follow_the_newer_timestamp(self):
        local = desc({0: ACTIVE}, owners={'a': 0})
        incoming = desc({0: ACTIVE}, owners={'a': 0})
        incoming['owners']['a'].update(state=OWNER_DELETED, updated_timestamp=40)
        merged, _ = self.codec.merge(local, incoming)
        self.assertEqual(merged['owners']['a']['state'], OWNER_DELETED)

    def test_tombstones_older_than_the_limit_are_dropped(self):
        value = desc({0: ACTIVE, 1: DELETED}, {1: 100}, owners={'a': 0})
        value['owners']['a'].update(state=OWNER_DELETED, updated_timestamp=300)
        kept = self.codec.remove_tombstones(value, limit=200)
        self.assertNotIn('1', kept['partitions'])
        self.assertIn('a', kept['owners'])
        self.assertEqual(self.codec.remove_tombstones(value, limit=None)['owners'], {})

    def test_readers_never_see_deleted_partitions_or_owners(self):
        value = desc({0: ACTIVE, 1: DELETED}, owners={'a': 0})
        value['owners']['a']['state'] = OWNER_DELETED
        ring = PartitionRing(value)
        self.assertEqual(ring.partition_ids(), [0])
        self.assertEqual(ring.owners(0), [])


if __name__ == '__main__':
    unittest.main()

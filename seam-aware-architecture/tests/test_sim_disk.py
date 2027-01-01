"""The simulated disk and node crashes: POSIX-like durability, and a crash that runs no cleanup code.

Two disciplines. `DiskTest` pins what POSIX alone promises (World.writeback(None)): data is durable only
after fsync, names only after fsync of the directory. `Ext4Writeback` pins what a Linux host on ext4 does
by default, which is what a World uses unless told otherwise:
- the kernel's flusher wakes every `dirty_writeback_centisecs` (5 s) and writes back every page first
  dirtied at least `dirty_expire_centisecs` (30 s) before; a page carries whatever bytes it holds then;
- ext4 commits its journal every `commit` seconds (5 s), which makes names, and the sizes of written-back
  data, durable (data=ordered: a size is committed only after its data is written);
- fsync of any file commits the whole running transaction, so every pending name with it;
- a rename over an existing name writes the renamed file's data with the commit (auto_da_alloc).
The flusher's device time is not charged.

Run: python3 -m unittest discover -s tests
"""
import unittest

import model_path  # noqa: F401
from cairn.rt.api import DiskError, RpcUnavailable
from cairn.rt.sim import World


class DiskTest(unittest.TestCase):
    def setUp(self):
        self.world = World(seed=5)
        self.world.writeback(None)
        self.rt = self.world.node('a')
        self.log = []

    def do(self, coro_fn, rt=None):
        rt = rt or self.world.nodes['a']
        rt.spawn(coro_fn(rt), 'op')
        self.world.run()

    def read(self, path):
        out = []

        async def op(rt):
            try:
                out.append(await rt.disk.read(path))
            except DiskError:
                out.append(None)
        self.do(op)
        return out[0]

    def restart_empty(self):
        async def main(rt):
            return None
        self.world.restart('a', main)
        self.world.run()

    def at(self, t, coro_fn):
        async def op(rt):
            await rt.sleep(t - rt.monotonic())
            await coro_fn(rt)
        self.world.nodes['a'].spawn(op(self.world.nodes['a']), 'op')

    def crash_at(self, t):
        self.world.run(until=t)
        self.world.crash('a', host=True)
        self.restart_empty()

    def test_a_process_crash_leaves_the_page_cache_to_the_kernel(self):
        # a killed or OOM-killed process loses nothing it wrote: the host's kernel still holds the dirty
        # pages and the new names, and writes them back on its own schedule
        async def op(rt):
            await rt.disk.write('f', b'unsynced')
            await rt.disk.append('f', b' tail')
        self.do(op)
        self.world.crash('a')
        self.restart_empty()
        self.assertEqual(self.read('f'), b'unsynced tail')

    def test_unsynced_write_lost_on_crash(self):
        async def op(rt):
            await rt.disk.write('f', b'x')
            await rt.disk.fsync_dir()
        self.do(op)
        self.world.crash('a', host=True)
        self.restart_empty()
        # the name was made durable, the contents never were: none or part of them may survive
        self.assertIn(self.read('f'), (b'', b'x'))

    def test_new_name_lost_without_dir_fsync(self):
        async def op(rt):
            await rt.disk.write('f', b'x')
            await rt.disk.fsync('f')
        self.do(op)
        self.world.crash('a', host=True)
        self.restart_empty()
        self.assertIsNone(self.read('f'))

    def test_synced_write_survives_crash(self):
        async def op(rt):
            await rt.disk.write('f', b'x')
            await rt.disk.fsync('f')
            await rt.disk.fsync_dir()
        self.do(op)
        self.world.crash('a', host=True)
        self.restart_empty()
        self.assertEqual(self.read('f'), b'x')

    def test_append_then_partial_sync(self):
        async def op(rt):
            await rt.disk.write('wal', b'a')
            await rt.disk.fsync('wal')
            await rt.disk.fsync_dir()
            await rt.disk.append('wal', b'b')
        self.do(op)
        self.assertEqual(self.read('wal'), b'ab')
        self.world.crash('a', host=True)
        self.restart_empty()
        self.assertIn(self.read('wal'), (b'a', b'ab'))  # the synced prefix always survives

    def test_rename_durable_only_after_fsync_dir(self):
        async def setup(rt):
            await rt.disk.write('tmp', b'new')
            await rt.disk.fsync('tmp')
            await rt.disk.fsync_dir()
            await rt.disk.rename('tmp', 'final')
        self.do(setup)
        self.assertEqual(self.read('final'), b'new')
        self.world.crash('a', host=True)
        self.restart_empty()
        self.assertIsNone(self.read('final'))
        self.assertEqual(self.read('tmp'), b'new')

    def test_list_is_sorted_and_prefixed(self):
        async def op(rt):
            for name in ('d/b', 'd/a', 'e/z', 'd/c'):
                await rt.disk.write(name, b'')
        self.do(op)
        out = []

        async def ls(rt):
            out.append(await rt.disk.list('d/'))
        self.do(ls)
        self.assertEqual(out, [['d/a', 'd/b', 'd/c']])

    def test_read_missing_and_delete(self):
        async def op(rt):
            await rt.disk.write('f', b'x')
            await rt.disk.delete('f')
            self.log.append(await rt.disk.exists('f'))
        self.do(op)
        self.assertEqual(self.log, [False])
        self.assertIsNone(self.read('f'))

    def test_crash_stops_tasks_without_running_cleanup(self):
        async def ticker(rt):
            try:
                while True:
                    await rt.sleep(1)
                    self.log.append(('tick', rt.monotonic()))
            finally:
                self.log.append('cleanup ran')
        self.rt.spawn(ticker(self.rt), 'ticker')
        self.world.run(until=2.5)
        self.world.crash('a')
        self.world.run(until=10)
        self.assertEqual(self.log, [('tick', 1.0), ('tick', 2.0)])
        self.assertEqual(self.world.errors, [])

    def test_rpc_to_crashed_process_is_reset_after_a_round_trip(self):
        b = self.world.node('b')

        async def echo(caller, payload):
            return payload
        self.rt.serve('echo', echo)
        self.world.crash('a')
        out = []

        async def caller(rt):
            try:
                await rt.rpc('a', 'echo', {}, 1.0)
            except RpcUnavailable:
                out.append(rt.monotonic())
        b.spawn(caller(b), 'c')
        self.world.run()
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0], 0.002, places=6)  # the request reaches a's host; the reset comes back

    def test_inflight_request_to_crashing_process_is_reset(self):
        b = self.world.node('b')

        async def slow(caller, payload):
            await self.world.nodes['a'].sleep(2)
            return payload
        self.rt.serve('slow', slow)
        out = []

        async def caller(rt):
            try:
                out.append(await rt.rpc('a', 'slow', {}, 5.0))
            except RpcUnavailable:
                out.append(('reset', rt.monotonic()))
        b.spawn(caller(b), 'c')
        self.world.run(until=1)
        self.world.crash('a')
        self.world.run()
        self.assertEqual(out, [('reset', 1.001)])

    def test_restart_new_incarnation_has_fresh_handlers_and_rng(self):
        first = self.rt.rng('x').random()
        self.world.crash('a')
        seen = []

        async def main(rt):
            seen.append((rt.incarnation, rt.rng('x').random()))
        self.world.restart('a', main)
        self.world.run()
        self.assertEqual(seen[0][0], 1)
        self.assertNotEqual(seen[0][1], first)



class Ext4Writeback(unittest.TestCase):
    """Linux and ext4 defaults, with the flusher and the journal both ticking at whole multiples of 5 s."""

    do, read, restart_empty, at, crash_at = DiskTest.do, DiskTest.read, DiskTest.restart_empty, DiskTest.at, DiskTest.crash_at

    def setUp(self):
        self.world = World(seed=5)
        self.world.writeback(expire=30.0, interval=5.0, commit=5.0, phase=0.0)
        self.rt = self.world.node('a')

    def test_appends_older_than_the_expiry_survive_without_fsync(self):
        self.at(1.0, lambda rt: rt.disk.write('wal', b'a' * 100))
        self.at(2.0, lambda rt: rt.disk.append('wal', b'b' * 100))
        self.crash_at(36.0)  # the 35 s flush wrote both pages back, the 35 s commit made them durable
        self.assertEqual(self.read('wal'), b'a' * 100 + b'b' * 100)

    def test_appends_younger_than_the_expiry_are_lost(self):
        self.at(1.0, lambda rt: rt.disk.write('wal', b'a' * 5000))
        self.at(10.0, lambda rt: rt.disk.append('wal', b'b' * 5000))
        self.crash_at(36.0)
        # page one was dirtied at 1 s and written at 35 s with its 4,096 bytes; page two, first dirtied at
        # 1 s too, holds bytes 4,096 to 8,191, so it went out at 35 s with part of the second append
        self.assertEqual(self.read('wal'), b'a' * 5000 + b'b' * 3192)

    def test_a_page_written_back_can_tear_a_later_record(self):
        self.at(1.0, lambda rt: rt.disk.write('wal', b'a' * 3000))
        self.at(33.0, lambda rt: rt.disk.append('wal', b'b' * 3000))
        self.crash_at(37.0)
        self.assertEqual(self.read('wal'), b'a' * 3000 + b'b' * 1096)

    def test_a_page_written_back_and_dirtied_again_keeps_only_what_it_held_then(self):
        self.at(1.0, lambda rt: rt.disk.write('wal', b'a' * 100))
        self.at(36.0, lambda rt: rt.disk.append('wal', b'b' * 100))
        self.crash_at(41.0)  # written at 35 s with 100 bytes; dirtied again at 36 s, due at 70 s
        self.assertEqual(self.read('wal'), b'a' * 100)

    def test_a_page_dirtied_again_before_the_commit_keeps_what_it_held_at_writeback(self):
        self.world = World(seed=5)
        self.world.writeback(expire=30.0, interval=5.0, commit=10.0, phase=0.0)
        self.rt = self.world.node('a')
        self.at(1.0, lambda rt: rt.disk.write('wal', b'a' * 100))
        self.at(36.0, lambda rt: rt.disk.append('wal', b'b' * 100))
        self.crash_at(41.0)  # written at 35 s with 100 bytes, dirtied again at 36 s, committed at 40 s
        self.assertEqual(self.read('wal'), b'a' * 100)

    def test_data_written_back_after_the_last_commit_has_no_committed_size(self):
        self.world = World(seed=5)
        self.world.writeback(expire=30.0, interval=5.0, commit=10.0, phase=0.0)
        self.rt = self.world.node('a')
        self.at(1.0, lambda rt: rt.disk.write('wal', b'a' * 100))
        self.crash_at(37.0)  # written back at 35 s, but the last commit was at 30 s
        self.assertEqual(self.read('wal'), b'')

    def test_nothing_is_written_back_before_its_expiry(self):
        self.at(1.0, lambda rt: rt.disk.write('wal', b'a' * 100))
        self.crash_at(30.5)
        self.assertEqual(self.read('wal'), b'')  # the name committed at 5 s, the data never went out

    def test_a_name_survives_once_the_journal_commits(self):
        self.at(1.0, lambda rt: rt.disk.write('f', b'x'))
        self.at(6.0, lambda rt: rt.disk.write('g', b'y'))
        self.crash_at(7.0)
        self.assertEqual(self.read('f'), b'')
        self.assertIsNone(self.read('g'))

    def test_an_fsync_commits_every_pending_name(self):
        async def op(rt):
            await rt.disk.write('other', b'o')
            await rt.disk.write('f', b'x')
            await rt.disk.fsync('f')
        self.at(1.0, op)
        self.crash_at(2.0)
        self.assertEqual(self.read('f'), b'x')
        self.assertEqual(self.read('other'), b'')

    def test_a_delete_is_undone_until_the_journal_commits(self):
        async def make(rt):
            await rt.disk.write('f', b'x')
            await rt.disk.fsync('f')
        self.at(1.0, make)
        self.at(6.0, lambda rt: rt.disk.delete('f'))
        self.crash_at(7.0)
        self.assertEqual(self.read('f'), b'x')

    def test_a_rename_over_a_name_writes_the_new_data_with_the_commit(self):
        async def make(rt):
            await rt.disk.write('final', b'old')
            await rt.disk.fsync('final')
        self.at(1.0, make)
        self.at(2.0, lambda rt: rt.disk.write('tmp', b'new'))
        self.at(3.0, lambda rt: rt.disk.rename('tmp', 'final'))
        self.crash_at(6.0)
        self.assertEqual(self.read('final'), b'new')
        self.assertIsNone(self.read('tmp'))

    def test_the_flusher_phase_differs_between_hosts(self):
        w = World(seed=5)
        for n in ('a', 'b', 'c'):
            w.node(n)
        phases = {w.disk_phase(n) for n in ('a', 'b', 'c')}
        self.assertEqual(len(phases), 3)


if __name__ == '__main__':
    unittest.main()

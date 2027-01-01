"""A node's simulated local disk, durable across restarts: what fsync promises under POSIX, or with a clock what
Linux's writeback on ext4 does, and what a crash keeps of each.
"""
from __future__ import annotations

import collections
import math
import random
from typing import Callable

from .api import DiskError


class _Inode:
    """One file's contents. `dur` is the buffer object holding the durable bytes, `dur[:dur_len]`. An
    overwrite installs a new buffer and an append extends the current one in place, so while
    `buf is dur` the file has only grown since its last fsync, and an fsync costs no copy."""
    __slots__ = ('buf', 'dur', 'dur_len')

    def __init__(self, content: bytes = b'') -> None:
        self.buf = bytearray(content)
        self.dur: bytearray | None = None
        self.dur_len = 0

    def after_crash(self, rng: random.Random) -> '_Inode':
        """What a crash leaves. Synced bytes always survive. Unsynced appends survive as any prefix (a
        torn tail). An unsynced overwrite leaves the old contents, an empty file, or a prefix of the new
        contents, as delayed allocation can."""
        if self.buf is self.dur or self.dur is None and not self.buf:
            tail = len(self.buf) - self.dur_len
            content = bytes(self.buf[:self.dur_len + (rng.randint(0, tail) if tail else 0)])
        else:
            old = bytes(self.dur[:self.dur_len]) if self.dur is not None else b''
            choice = rng.randrange(3)
            content = old if choice == 0 else b'' if choice == 1 else bytes(self.buf[:rng.randint(0, len(self.buf))])
        fresh = _Inode(content)
        fresh.dur, fresh.dur_len = fresh.buf, len(content)
        return fresh


class SimDisk:
    """A node's local disk, durable across restarts, with the durability of a Linux host.

    Names map to inodes. A crash keeps what has reached the device and rolls the rest back.

    Without a clock the disk keeps only what POSIX promises: file contents become durable on
    fsync(path), the set of names (creations, renames, deletions) on fsync_dir(), and each file's unsynced
    changes survive a crash whole, in part or not at all, drawn from the given random stream (see
    _Inode.after_crash).

    With a clock and `writeback` parameters it is a Linux host on ext4 with default settings, which a
    World gives every node unless told otherwise:
    - the kernel's flusher wakes every `interval` seconds (dirty_writeback_centisecs, 5 s) at the host's
      `phase` and writes back every page first dirtied at least `expire` seconds before
      (dirty_expire_centisecs, 30 s), with whatever bytes the page holds then; a page is 4,096 bytes;
    - ext4 commits its journal every `commit` seconds (5 s) at `commit_phase`, which makes the names and
      the written-back sizes durable (data=ordered: a size is committed after its data);
    - fsync of a file commits the whole running transaction, so every pending name goes with it;
    - a rename over an existing name writes the renamed file's data with its commit (auto_da_alloc).
    History is folded into the durable state lazily, at each operation and at a crash, from the
    times of the writes; nothing runs in between. The flusher's device time is not charged.
    """

    PAGE = 4096

    def __init__(self, clock: Callable[[], float] | None = None, writeback: dict | None = None) -> None:
        self._names: dict[str, int] = {}
        self._durable_names: dict[str, int] = {}
        self._inodes: dict[int, _Inode] = {}
        self._next_inode = 0
        self._clock = clock if writeback is not None else None
        self._wb = writeback
        self._ops: collections.deque = collections.deque()  # (t, op, path, ino) not yet committed
        self._refs: dict[int, int] = {}  # names, durable names and pending ops that reach an inode
        self._appends: dict[int, collections.deque] = {}  # ino -> (t first dirtied, end) not written back
        self._rewritten: dict[int, float] = {}  # ino -> time of its last change, for overwritten files

    # -- references, so an inode lives as long as some name, now or after a crash, can reach it

    def _ref(self, ino: int, k: int = 1) -> None:
        self._refs[ino] = self._refs.get(ino, 0) + k
        if self._refs[ino] <= 0:
            del self._refs[ino]
            self._inodes.pop(ino, None)
            self._appends.pop(ino, None)
            self._rewritten.pop(ino, None)

    def _set_name(self, names: dict[str, int], path: str, ino: int | None) -> None:
        old = names.get(path)
        if old == ino:
            return
        if ino is None:
            del names[path]
        else:
            names[path] = ino
            self._ref(ino)
        if old is not None:
            self._ref(old, -1)

    def _log(self, op: str, path: str, ino: int | None) -> None:
        if self._clock is None:
            return
        if ino is not None:
            self._ref(ino)
        self._ops.append((self._clock(), op, path, ino))

    # -- the flusher and the journal

    def _last(self, t: float, period: float, phase: float) -> float | None:
        if t < phase:
            return None
        return phase + math.floor((t - phase) / period) * period

    def _commit_ops(self, upto: float) -> None:
        while self._ops and self._ops[0][0] <= upto:
            _, op, path, ino = self._ops.popleft()
            if op == 'set':
                self._set_name(self._durable_names, path, ino)
            elif op == 'del':
                if path in self._durable_names:
                    self._set_name(self._durable_names, path, None)
            elif op == 'flush':
                self._make_durable(ino)
            if ino is not None:
                self._ref(ino, -1)

    def _make_durable(self, ino: int) -> None:
        node = self._inodes.get(ino)
        if node is None:
            return
        node.dur, node.dur_len = node.buf, len(node.buf)
        self._appends.pop(ino, None)
        self._rewritten.pop(ino, None)

    def _fold(self) -> None:
        if self._clock is None:
            return
        wb, now = self._wb, self._clock()
        commit = self._last(now, wb['commit'], wb['commit_phase'])
        if commit is None:
            return
        tick = self._last(commit, wb['interval'], wb['phase'])
        if tick is not None:
            expired = tick - wb['expire']
            for ino in sorted(self._rewritten):
                if self._rewritten[ino] <= expired:
                    self._make_durable(ino)
            for ino in sorted(self._appends):
                hist, node = self._appends[ino], self._inodes[ino]
                last = None
                for t, end in hist:
                    if t <= expired:
                        last = (t, end)
                if last is None:
                    continue
                # the page holding the last expired byte went out at the first flush after it expired,
                # with what the file held then; bytes after that flush dirty the page again
                first = wb['phase'] + math.ceil((last[0] + wb['expire'] - wb['phase']) / wb['interval']) * wb['interval']
                length = max([node.dur_len] + [end for t, end in hist if t <= first])
                durable = min(length, -(-last[1] // self.PAGE) * self.PAGE)
                if durable > node.dur_len:
                    node.dur, node.dur_len = node.buf, durable
                while hist and (hist[0][0] <= expired or hist[0][1] <= node.dur_len):
                    hist.popleft()
                if not hist:
                    del self._appends[ino]
        self._commit_ops(commit)

    # -- crash

    def crash(self, rng: random.Random) -> None:
        """Lose everything not yet on the device. With a clock, the writeback state is folded up to now, pending
        journal operations are dropped, the names return to their last committed state and every file keeps only its
        durable bytes. Without one, the names return to the last fsync_dir and each file's unsynced changes survive
        whole, in part or not at all, drawn from `rng`."""
        if self._clock is not None:
            self._fold()
            for _, _, _, ino in self._ops:
                if ino is not None:
                    self._ref(ino, -1)
            self._ops.clear()
            self._appends.clear()
            self._rewritten.clear()
            for path in sorted(self._names):
                self._set_name(self._names, path, None)
            for path, ino in sorted(self._durable_names.items()):
                self._set_name(self._names, path, ino)
            fresh = {}
            for ino in sorted(set(self._names.values())):
                node = self._inodes[ino]
                content = bytes(node.dur[:node.dur_len]) if node.dur is not None else b''
                fresh[ino] = _Inode(content)
                fresh[ino].dur, fresh[ino].dur_len = fresh[ino].buf, len(content)
            for ino in sorted(self._inodes):
                if ino not in fresh:
                    self._refs.pop(ino, None)
            self._inodes = fresh
            return
        self._names = dict(self._durable_names)
        self._inodes = {ino: self._inodes[ino].after_crash(rng) for _, ino in sorted(self._names.items())}

    def inode_count(self) -> int:
        return len(self._inodes)

    def _inode(self, path: str) -> int:
        if path not in self._names:
            raise DiskError('no such file: %s' % path)
        return self._names[path]

    def _release(self, ino: int) -> None:
        if ino not in set(self._durable_names.values()):
            self._inodes.pop(ino, None)

    # -- operations

    def write(self, path: str, data: bytes) -> None:
        """Replace the contents of `path` with `data`, creating the file if needed. The bytes are volatile: with a
        clock a new file's bytes wait for writeback from now, and a rewritten file is marked rewritten so that only
        an fsync makes it durable."""
        self._fold()
        if path not in self._names:
            self._next_inode += 1
            ino = self._next_inode
            self._inodes[ino] = _Inode()
            if self._clock is not None:
                self._set_name(self._names, path, ino)
                self._log('set', path, ino)
            else:
                self._names[path] = ino
            node = self._inodes[ino]
            node.buf = bytearray(data)
            if self._clock is not None:
                node.dur, node.dur_len = node.buf, 0
                if data:
                    self._appends[ino] = collections.deque([(self._clock(), len(data))])
            return
        ino = self._names[path]
        self._inodes[ino].buf = bytearray(data)
        if self._clock is not None:
            self._appends.pop(ino, None)
            self._rewritten[ino] = self._clock()

    def append(self, path: str, data: bytes) -> None:
        """Append `data` to `path`, creating it if needed. With a clock, appended bytes join the file's writeback
        history at the current time, unless the file was rewritten since its last sync, in which case only an fsync
        makes them durable."""
        if path not in self._names:
            self.write(path, data)
            return
        self._fold()
        ino = self._names[path]
        node = self._inodes[ino]
        node.buf += data
        if self._clock is None or not data:
            return
        t = self._clock()
        if ino in self._rewritten or node.buf is not node.dur:
            self._rewritten[ino] = t
            return
        hist = self._appends.setdefault(ino, collections.deque())
        if hist and hist[-1][0] == t:
            hist[-1] = (t, len(node.buf))
        else:
            # bytes landing in a page an earlier append left dirty join that page, which keeps its first
            # dirtying time; _fold rounds the written-back end up to the page for that reason
            hist.append((t, len(node.buf)))

    def read(self, path: str, offset: int = 0, length: int | None = None) -> bytes:
        buf = self._inodes[self._inode(path)].buf
        return bytes(buf[offset:] if length is None else buf[offset:offset + length])

    def fsync(self, path: str) -> None:
        self.fsync_end(self.fsync_begin(path))

    def fsync_begin(self, path: str) -> tuple[int, bytearray, int, int]:
        """What an fsync called now covers: the inode, its current buffer and length, and the bytes it
        must write (the dirty bytes). The sync follows the inode, so a rename before it completes does
        not matter, and bytes written after the call stay volatile."""
        ino = self._inode(path)
        node = self._inodes[ino]
        dirty = len(node.buf) - node.dur_len if node.buf is node.dur else len(node.buf)
        return ino, node.buf, len(node.buf), dirty

    def fsync_end(self, covered: tuple[int, bytearray, int, int]) -> None:
        """Complete an fsync begun with `fsync_begin`: the covered bytes of the inode become durable and, with a clock,
        the running journal transaction commits, as on ext4. A file unlinked and released in the meantime, or one a
        later sync already covered, is left as it is."""
        ino, buf, length, _ = covered
        self._fold()
        node = self._inodes.get(ino)
        if node is None:
            return  # unlinked and released: nothing left to make durable
        if self._clock is not None:
            self._commit_ops(math.inf)  # ext4: an fsync commits the running transaction
        if node.dur is buf and node.dur_len >= length:
            return  # a later sync already covered it
        node.dur, node.dur_len = buf, length
        if self._clock is not None and node.buf is buf:
            hist = self._appends.get(ino)
            while hist and hist[0][1] <= length:
                hist.popleft()
            if hist is not None and not hist:
                del self._appends[ino]
            if len(buf) == length:
                self._rewritten.pop(ino, None)

    def size(self, path: str) -> int:
        return len(self._inodes[self._inode(path)].buf)

    def fsync_dir(self) -> None:
        if self._clock is not None:
            self._fold()
            self._commit_ops(math.inf)
            return
        self._durable_names = dict(self._names)
        durable = set(self._names.values())
        self._inodes = {ino: self._inodes[ino] for ino in sorted(self._inodes) if ino in durable}

    def rename(self, src: str, dst: str) -> None:
        """Rename `src` to `dst`, replacing any file at `dst`. With a clock, the change goes into the journal, with a
        flush of the renamed file's data when it replaces one (ext4's auto_da_alloc). Without one, the rename is
        durable only after fsync_dir."""
        self._fold()
        ino = self._inode(src)
        if src == dst:
            return
        old = self._names.get(dst)
        if self._clock is not None:
            self._set_name(self._names, dst, ino)
            self._set_name(self._names, src, None)
            self._log('set', dst, ino)
            self._log('del', src, None)
            if old is not None:
                self._log('flush', dst, ino)  # auto_da_alloc
            return
        self._names[dst] = ino
        del self._names[src]
        if old is not None:
            self._release(old)

    def delete(self, path: str) -> None:
        self._fold()
        ino = self._inode(path)
        if self._clock is not None:
            self._set_name(self._names, path, None)
            self._log('del', path, None)
            return
        del self._names[path]
        self._release(ino)

    def exists(self, path: str) -> bool:
        return path in self._names

    def list(self, prefix: str) -> list[str]:
        return sorted(p for p in self._names if p.startswith(prefix))

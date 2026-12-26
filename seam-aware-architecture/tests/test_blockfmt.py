"""A block's index and chunks objects, laid out so that range reads return bytes that parse.

Prometheus TSDB's layout (index format v2, chunks segment format), as Mimir's store-gateway reads it:
- the index starts with a 5-byte header and ends with a fixed table of contents (6 offsets of 8 bytes
  and a 4-byte checksum); between them come the symbols, the series entries (16-byte aligned, a
  series' reference is its offset), the postings lists and the postings offset table;
- the chunks object starts with an 8-byte segment header, followed by one record per chunk of at most
  120 samples.
Each record is JSON, padded with spaces to an estimate of its encoded size, and starts
with its length, as a uvarint prefix does in Prometheus. A stripe of n series is one record standing for
n contiguous ones, so the reader's per-series estimates scale by n (`chunk_range`).

Run: python3 -m unittest discover -s tests -p test_blockfmt.py
"""
import hashlib
import os
import subprocess
import sys
import unittest

import model_path  # noqa: F401
from tally import blockfmt

HERE = os.path.dirname(os.path.abspath(__file__))


def stripes():
    ts = list(range(0, 480 * 15000, 15000))  # 2 h at a 15 s scrape
    return [
        [[['__name__', 'up'], ['instance', 'i0'], ['pod', 'p0']], 200, ts],
        [[['__name__', 'up'], ['instance', 'i1'], ['pod', 'p1']], 200, ts[:130]],
        [[['__name__', 'cpu'], ['instance', 'i0'], ['pod', 'p0']], 1, ts[:3]],
    ]


class Layout(unittest.TestCase):
    def setUp(self):
        self.series = stripes()
        self.index, self.chunks = blockfmt.write(self.series)
        self.toc = blockfmt.toc(self.index[-blockfmt.TOC_LEN:])

    def test_the_header_and_toc_are_fixed_size_at_the_ends(self):
        self.assertEqual(self.index[:blockfmt.HEADER_LEN], blockfmt.HEADER)
        self.assertEqual(blockfmt.HEADER_LEN, 5)
        self.assertEqual(blockfmt.TOC_LEN, 52)
        self.assertLess(self.toc['symbols'], self.toc['series'])
        self.assertLess(self.toc['series'], self.toc['postings'])
        self.assertLess(self.toc['postings'], self.toc['postings_table'])
        self.assertEqual(self.chunks[:8], blockfmt.SEGMENT_HEADER)

    def test_every_record_parses_from_its_range(self):
        i, toc = self.index, self.toc
        symbols = blockfmt.symbols(i[toc['symbols']:toc['series']])
        self.assertEqual(symbols, sorted({s for labels, _, _ in self.series for pair in labels for s in pair}))
        table = blockfmt.postings_table(i[toc['postings_table']:len(i) - blockfmt.TOC_LEN])
        off, length = table[('instance', 'i0')]
        refs = blockfmt.postings(i[off:off + length])
        self.assertEqual(len(refs), 2)
        everything = blockfmt.postings(i[slice(*_span(table[blockfmt.ALL_POSTINGS]))])
        self.assertEqual(len(everything), 3)
        got = []
        for ref in everything:
            self.assertEqual(ref % 16, 0)
            entry, length = blockfmt.series_entry(i[ref:ref + blockfmt.MAX_SERIES_SIZE])
            self.assertIsNotNone(entry)
            ts = []
            for k in range(len(entry['chunks'])):
                start, length = blockfmt.chunk_range(entry, k)
                record, full = blockfmt.chunk(self.chunks[start:start + length])
                if record is None:  # underestimated: refetched with its length, as Mimir does
                    record, _ = blockfmt.chunk(self.chunks[start:start + full])
                ts.extend(record['ts'])
            got.append([entry['labels'], entry['n'], ts])
        self.assertEqual(sorted(got), sorted(self.series))

    def test_a_series_day_at_fifteen_seconds_holds_forty_eight_head_chunks(self):
        """Prometheus cuts a head chunk at 120 samples and at every 2-hour block boundary."""
        day = 86_400_000
        ts = list(range(0, day, 15_000))
        self.assertEqual(blockfmt.chunks_in_range(ts, 0, day - 1, window=2 * 3600 * 1000), 48)

    def test_only_chunks_holding_a_sample_in_range_count(self):
        ts = list(range(0, 480 * 15_000, 15_000))  # one 2-hour block: chunks of samples 0-119, 120-239, ...
        self.assertEqual(blockfmt.chunks_in_range(ts, 130 * 15_000, 480 * 15_000), 3)
        self.assertEqual(blockfmt.chunks_in_range(ts, 0, 0), 1)
        self.assertEqual(blockfmt.chunks_in_range(ts, -10, -1), 0)

    def test_chunks_hold_at_most_120_samples_and_carry_their_time_range(self):
        entry, _ = blockfmt.series_entry(self.index[self._ref('i0', 'up'):])
        self.assertEqual(len(entry['chunks']), 4)
        self.assertEqual([c[1:] for c in entry['chunks']][:2], [[0, 119 * 15000], [120 * 15000, 239 * 15000]])

    def test_chunk_ranges_follow_mimirs_inference_scaled_by_the_stripe(self):
        # the next chunk's offset minus this one's, capped at EstimatedMaxChunkSize per series; a series'
        # last chunk gets EstimatedMaxChunkSize per series
        entry, _ = blockfmt.series_entry(self.index[self._ref('i0', 'up'):])
        starts = [c[0] for c in entry['chunks']]
        self.assertEqual(blockfmt.chunk_range(entry, 0), (starts[0], starts[1] - starts[0]))
        self.assertEqual(blockfmt.chunk_range(entry, 3), (starts[3], 200 * blockfmt.EST_MAX_CHUNK))
        self.assertEqual(blockfmt.EST_MAX_CHUNK, 16000)

    def test_an_inferred_chunk_length_is_capped_at_the_estimate_per_series(self):
        entry = {'n': 2, 'chunks': [[100, 0, 1], [100 + 50000, 2, 3]]}
        self.assertEqual(blockfmt.chunk_range(entry, 0), (100, 2 * blockfmt.EST_MAX_CHUNK))

    def test_series_are_laid_out_in_label_order(self):
        table = blockfmt.postings_table(self.index[self.toc['postings_table']:-blockfmt.TOC_LEN])
        refs = blockfmt.postings(self.index[slice(*_span(table[blockfmt.ALL_POSTINGS]))])
        labels = [blockfmt.series_entry(self.index[r:])[0]['labels'] for r in refs]
        self.assertEqual(refs, sorted(refs))
        self.assertEqual(labels, sorted(labels))

    def test_records_are_padded_to_their_encoded_estimate(self):
        entry, length = blockfmt.series_entry(self.index[self._ref('i0', 'up'):])
        # a series entry: 16 + 4 per label pair + 12 per chunk, for each of the stripe's 200 series
        self.assertEqual(length, 200 * (16 + 4 * 3 + 12 * 4))
        first, second = entry['chunks'][0][0], entry['chunks'][1][0]
        # a chunk: 1.5 bytes per sample plus 7 (length, encoding, checksum), for each series
        self.assertEqual(second - first, 200 * (int(120 * 1.5) + 7))
        table = blockfmt.postings_table(self.index[self.toc['postings_table']:-blockfmt.TOC_LEN])
        # a postings list: 12 bytes (length, count, checksum) plus 4 per series
        self.assertEqual(table[('__name__', 'up')][1], 12 + 4 * 400)

    def test_a_record_whose_json_is_longer_than_its_estimate_keeps_its_json(self):
        entry, _ = blockfmt.series_entry(self.index[self._ref('i0', 'cpu'):])
        start, length = blockfmt.chunk_range(entry, 0)
        record, full = blockfmt.chunk(self.chunks[start:start + length])
        self.assertEqual(record['ts'], self.series[2][2])
        self.assertGreater(full, int(3 * 1.5) + 7)

    def test_a_truncated_series_entry_reports_its_full_length(self):
        ref = self._ref('i0', 'up')
        entry, length = blockfmt.series_entry(self.index[ref:ref + 100])
        self.assertIsNone(entry)
        self.assertEqual(length, 200 * (16 + 4 * 3 + 12 * 4))

    def test_whole_objects_read_back_for_the_readers_that_take_them_whole(self):
        self.assertEqual(sorted(blockfmt.read_chunks(self.chunks)), sorted(self.series))

    def test_an_object_that_is_not_a_chunks_segment_is_refused(self):
        for data in (b'{}', self.index, self.chunks[:-3]):
            with self.assertRaises(ValueError):
                blockfmt.read_chunks(data)

    def test_layout_is_identical_under_both_hash_seeds(self):
        code = ('import sys,hashlib; sys.path.insert(0, %r); sys.path.insert(0, %r); import test_blockfmt as t; '
                'from tally import blockfmt; i, c = blockfmt.write(t.stripes()); '
                'print(hashlib.sha256(i + c).hexdigest())' % (os.path.join(HERE, '..', 'model'), HERE))
        outs = {subprocess.run([sys.executable, '-c', code], env=dict(os.environ, PYTHONHASHSEED=seed),
                               capture_output=True, text=True, check=True).stdout for seed in ('0', '1')}
        self.assertEqual(len(outs), 1)
        self.assertEqual(outs.pop().strip(), hashlib.sha256(self.index + self.chunks).hexdigest())

    def _ref(self, instance, name):
        table = blockfmt.postings_table(self.index[self.toc['postings_table']:-blockfmt.TOC_LEN])
        a = set(blockfmt.postings(self.index[slice(*_span(table[('instance', instance)]))]))
        b = set(blockfmt.postings(self.index[slice(*_span(table[('__name__', name)]))]))
        (ref,) = a & b
        return ref


def _span(entry):
    off, length = entry
    return off, off + length


if __name__ == '__main__':
    unittest.main()

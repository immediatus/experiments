"""The instruments of Milestone 9: what configuration, two trace profiles and placement draw of a run, as drawings in
Part 1's transcription format, so that Part 1's comparison scores them.

Run: python3 -m unittest discover -s tests -p test_instruments.py
"""
import inspect
import unittest

import model_path  # noqa: F401
from incidence.instruments import config_drawing, merge, placement_drawing, trace_drawing
from tally.versions import v6

ROLES = {'d1': 'distributor', 'i1': 'ingester', 'i2': 'ingester', 'q1': 'querier', 'qf1': 'query-frontend',
         'qs1': 'query-scheduler', 's3': 'bucket', 'mc1': 'metadata-cache', 'mc2': 'metadata-cache',
         'sg1': 'store-gateway', 'kafka-0': 'log-broker', 'c1': 'compactor'}


def span(node, kind, peer, name, end=1.0, sid=None, parent=None):
    return {'trace': 't', 'span': sid or '%s-%s-%s-%s' % (node, kind, peer, name), 'parent': parent, 'node': node,
            'name': name, 'kind': kind, 'start': 0.0, 'end': end, 'attrs': {'peer': peer, 'method': name}}


def call(src, dst, name):
    """A paired call: a client span in the caller and a server span in the callee."""
    return [span(src, 'client', dst, name), span(dst, 'server', src, name)]


SPANS = (call('q1', 'i1', 'ingester_query') + call('qf1', 'qs1', 'enqueue') + call('q1', 'qs1', 'querier_loop')
         + call('qs1', 'q1', 'process') + call('sg1', 's3', 'get') + call('sg1', 'mc1', 'get_multi')
         + call('q1', 'mc2', 'get_multi') + call('d1', 'kafka-0', 'log_produce') + call('i1', 'kafka-0', 'log_fetch')
         + call('i1', 'i2', 'ml_packet') + call('c1', 's3', 'list'))


def media(drawing):
    return {n['medium'] for n in drawing['nodes'] if n.get('medium')}


def joined(drawing, medium):
    ids = {n['id'] for n in drawing['nodes'] if n.get('medium') == medium}
    comp = {n['id']: n.get('component') for n in drawing['nodes']}
    out = set()
    for e in drawing['edges']:
        if e['to'] in ids:
            out.add(comp[e['from']])
        if e['from'] in ids:
            out.add(comp[e['to']])
    return out - {None}


def stands_for(drawing):
    return {e.get('stands_for') for e in drawing['edges']} - {None}


class TraceTest(unittest.TestCase):
    def test_the_mimir_profile_draws_no_medium_node_but_the_schedulers(self):
        d = trace_drawing(SPANS, ROLES, 'mimir')
        self.assertEqual(media(d), {'queue:query-scheduler'})
        self.assertEqual(joined(d, 'queue:query-scheduler'), {'querier', 'query-frontend'})
        self.assertEqual(stands_for(d), {'topic:ingest'})  # the topic as an edge from writer to reader
        comps = {n['component'] for n in d['nodes'] if n.get('component')}
        self.assertNotIn('bucket', comps)
        self.assertFalse(any(c.endswith('-cache') for c in comps))

    def test_the_ebpf_profile_draws_the_bucket_and_caches_and_no_gossip(self):
        d = trace_drawing(SPANS, ROLES, 'ebpf')
        self.assertEqual(media(d), {'queue:query-scheduler', 'bucket:s3', 'cache:metadata-cache', 'topic:ingest'})
        self.assertEqual(joined(d, 'bucket:s3'), {'store-gateway', 'compactor'})
        self.assertEqual(joined(d, 'cache:metadata-cache'), {'store-gateway', 'querier'})
        self.assertEqual(joined(d, 'topic:ingest'), {'distributor', 'ingester'})
        self.assertNotIn('gossip:memberlist', media(d))
        self.assertFalse(any(e['from'] == e['to'] for e in d['edges']))  # ingester to ingester gossip draws nothing

    def test_internal_and_unclosed_spans_draw_nothing(self):
        extra = [span('d1', 'internal', 's3', 'objstore.get'), span('q1', 'internal', 'sg1', 'series'),
                 span('sg1', 'server', 'q1', 'series', end=None), span('q1', 'client', 'i2', 'ingester_query', end=None),
                 span('i2', 'server', 'q1', 'ingester_query', end=None)]
        for profile in ('mimir', 'ebpf'):
            self.assertEqual(trace_drawing(SPANS + extra, ROLES, profile), trace_drawing(SPANS, ROLES, profile))

    def test_an_unpaired_client_span_draws_no_edge_in_the_mimir_profile(self):
        d = trace_drawing([span('q1', 'client', 'i1', 'ingester_query')], ROLES, 'mimir')
        self.assertEqual(d['edges'], [])

    def test_instruments_never_read_calls_or_touches(self):
        allowed = {'spans', 'roles', 'profile', 'cfg', 'hosts'}
        for fn in (trace_drawing, config_drawing, placement_drawing):
            self.assertLessEqual(set(inspect.signature(fn).parameters), allowed, fn.__name__)


class MergeTest(unittest.TestCase):
    def test_merging_hourly_drawings_is_the_drawing_of_all_their_spans(self):
        half = len(SPANS) // 2 // 2 * 2  # keep each call's two spans together
        for profile in ('mimir', 'ebpf'):
            parts = [trace_drawing(SPANS[:half], ROLES, profile), trace_drawing(SPANS[half:], ROLES, profile)]
            whole = trace_drawing(SPANS, ROLES, profile)
            self.assertEqual({n['id'] for n in merge(parts)['nodes']}, {n['id'] for n in whole['nodes']})
            self.assertEqual(sorted(map(str, merge(parts)['edges'])), sorted(map(str, whole['edges'])))


class ConfigTest(unittest.TestCase):
    def test_config_names_every_configured_medium(self):
        d = config_drawing(v6.load())
        for m in ('bucket:s3', 'bucket:s3-rules', 'cache:chunks-cache', 'cache:index-cache', 'cache:metadata-cache',
                  'cache:results-cache', 'queue:query-scheduler', 'queue:ruler-query-scheduler', 'topic:ingest',
                  'gossip:memberlist', 'overrides:/etc/mimir/runtime.json', 'ring:collectors/ring',
                  'ring:ingester-partitions', 'ring:store-gateway', 'ring:distributor', 'ring:compactor', 'ring:ruler'):
            self.assertIn(m, media(d), m)
        self.assertEqual(joined(d, 'cache:index-cache'), {'store-gateway'})
        self.assertNotIn('query-scheduler', joined(d, 'overrides:/etc/mimir/runtime.json'))


class PlacementTest(unittest.TestCase):
    def test_two_processes_on_one_host_share_a_substrate_medium(self):
        d = placement_drawing({'a': 'h1', 'b': 'h1', 'c': 'h2'}, {'a': 'ingester', 'b': 'querier', 'c': 'querier'})
        self.assertEqual(media(d), {'host:h1'})
        self.assertEqual(joined(d, 'host:h1'), {'ingester', 'querier'})


if __name__ == '__main__':
    unittest.main()

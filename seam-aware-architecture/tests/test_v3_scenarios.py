"""Cairn v3's acceptance scenarios: each states what its source says and what the model adds.

The numbers these runs produce are findings for the design note, not gates: the assertions pin the
mechanism, and `FINDINGS` collects the measured values (stop rule: a scenario that runs is done).

Two harnesses. `Fleet` runs the query path only: real query-frontends, query-schedulers, results caches and
querier workers on 5-core hosts (the jsonnet's GOMAXPROCS for a querier), with the data path replaced by
its cost: 100 ns of CPU per sample, the querier's estimated `query_cpu_per_sample`, over the tenant's series and
the range at a 15 s scrape. A query whose caller leaves is abandoned, as Go's request context does. The
other scenarios run the v2 and v3 deployments themselves, with their ingesters, store-gateways and bucket.

Run: python3 -m unittest discover -s tests -p test_v3_scenarios.py
"""
import json
import unittest

import model_path  # noqa: F401
from cairn.components.frontend import Frontend
from cairn.components.querier import Querier, Reader
from cairn.components.scheduler import Scheduler
from cairn.media.bucket import BucketServer
from cairn.media.cache import CacheServer
from cairn.media.kv import ConsensusServer
from cairn.rt.api import Cancelled, RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import World
from cairn.series import HttpError, http_status
from cairn.versions import v2, v3
from cairn.workload import pareto

FINDINGS: dict[str, dict] = {}
H = 3600 * 1000
DAY = 24 * H
CPU_PER_SAMPLE = 1e-7
SCRAPE_MS = 15_000
CARDINALITY_ALPHA = 1.5  # Estimate: an ad-hoc selector's series count is heavy-tailed, as tenant sizes are
MAX_CHUNKS = 2_000_000   # -querier.max-fetched-chunks-per-query; MQE, the default engine, ignores max-samples
CHUNK_MS = 120 * SCRAPE_MS  # a chunk holds 120 samples, cut at 2-hour boundaries: 30-minute slices at 15 s
INGESTERS_WITHIN_MS, STORE_AFTER_MS = 13 * H, 12 * H
REPLICAS_COUNTED = 3 * 5 / 6  # RF 3 over 6 ingesters, 5 asked: a series' chunks arrive 2.5 times
GRAFANA_TIMEOUT = 30.0   # Grafana [dataproxy] timeout, which its core backend data sources use
SEEDS = range(1, 31)     # 30 seeds for every published figure


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 3)


class Fleet:
    """The query path of v2 (clients to queriers) or v3 (clients to frontends, schedulers, pulling queriers)."""

    def __init__(self, version, seed=1, series=None, queriers=2, cores=5.0, frontends=2, schedulers=2,
                 sched_params=None):
        self.w = World(seed=seed)
        self.w.net.latency(lambda rng, src, dst: 0.001)
        ConsensusServer(self.w.node('consul'))
        BucketServer(self.w.node('s3'))
        self.w.run(until=12.0)
        self.series = dict(series or {})
        self.selector_series: dict[tuple[str, str], int] = {}  # (tenant, selector) -> series it matches
        self.cpu: dict[str, float] = {}
        self.refused: dict[str, int] = {}  # split requests the chunk limit refused, per tenant
        qs = ['qs%d' % (i + 1) for i in range(schedulers)] if version == 3 else []
        self.schedulers = {}
        for n in qs:
            async def start(rt, n=n):
                self.schedulers[n] = Scheduler(rt, **(sched_params or {}))
            self.w.restart_policy(n, start)
            self.schedulers[n] = Scheduler(self.w.node(n), **(sched_params or {}))
        self.queriers = {}
        for i in range(queriers):
            n = 'q%d' % (i + 1)
            self.w.configure_cpu(n, cores)
            q = Querier(self.w.node(n), 'consul', 's3', store_gateways=True, schedulers=qs or None)
            q.query = self._cost(q.rt)
            self.queriers[n] = q
        self.frontends = {}
        if version == 3:
            caches = ['results-cache%d' % (i + 1) for i in range(3)]
            for n in caches:
                CacheServer(self.w.node(n), memory=64 * 1024 * 1024, item_size_max=25 * 1024 * 1024)
            for i in range(frontends):
                n = 'qf%d' % (i + 1)
                self.frontends[n] = Frontend(self.w.node(n), qs, results_cache=caches, results_cache_timeout=0.5,
                                             results_cache_max_item_size=25 * 1024 * 1024)
        self.targets = sorted(self.frontends) if version == 3 else sorted(self.queriers)
        self.w.run(until=15.0)

    @staticmethod
    def chunks(n, start, end, now_ms):
        """The chunks the querier's limiter counts for one request: each 30-minute slice the range touches,
        from the ingesters for the last 13 h (each replica counted) and from the store before now - 12 h."""
        def slices(a, b):
            return 0 if b < a else b // CHUNK_MS - a // CHUNK_MS + 1
        ingester = slices(max(start, now_ms - INGESTERS_WITHIN_MS), end)
        store = slices(start, min(end, now_ms - STORE_AFTER_MS))
        return n * (store + REPLICAS_COUNTED * ingester)

    def _cost(self, rt):
        async def cost(caller, req):
            key = (req['tenant'], json.dumps(req['matchers'], sort_keys=True))
            n = self.selector_series.get(key, self.series[req['tenant']])
            if self.chunks(n, req['start'], req['end'], int(rt.wall() * 1000)) > MAX_CHUNKS:
                self.refused[req['tenant']] = self.refused.get(req['tenant'], 0) + 1
                raise HttpError(422, 'the query exceeded the maximum number of chunks (limit: %d chunks)' % MAX_CHUNKS)
            samples = n * ((req['end'] - req['start']) // SCRAPE_MS + 1)
            cpu = samples * CPU_PER_SAMPLE
            self.cpu[req['tenant']] = self.cpu.get(req['tenant'], 0.0) + cpu
            work = rt.spawn(self._compute(rt, cpu), 'query.compute')
            try:
                gone = rt.caller_gone()
            except RuntimeError:
                gone = None  # a worker's request: its stream's Canceled cancels it

            async def watch():
                await gone.wait()
                work.cancel()
            watcher = rt.spawn(watch(), 'query.caller') if gone is not None else None
            try:
                await work
            finally:
                if watcher is not None:
                    watcher.cancel()
            return {'series': []}
        return cost

    @staticmethod
    async def _compute(rt, cpu):
        await rt.compute(cpu)

    def client(self, name):
        return self.w.node(name)

    def run(self, until):
        self.w.run(until=until)


class Heavy:
    """An analyst's ad-hoc long-range queries: Poisson arrivals, each a new selector over the last `days`.
    A selector matches a Pareto number of series with mean `series` (registered with the fleet's cost)."""

    def __init__(self, rt, targets, tenant, mean_gap, fleet, series, days=7, timeout=GRAFANA_TIMEOUT):
        self.rt, self.targets, self.tenant = rt, targets, tenant
        self.fleet, self.mean_series = fleet, series
        self.cardinality = rt.rng('heavy.cardinality')
        self.mean_gap, self.days, self.timeout = mean_gap, days, timeout
        self.rng = rt.rng('heavy.arrivals')
        self.lb = rt.rng('heavy.lb')
        self.out = []  # (sent, latency or None, outcome)
        self.k = 0
        rt.spawn(self._loop(), 'heavy')

    async def _loop(self):
        while True:
            await self.rt.sleep(self.rng.expovariate(1.0 / self.mean_gap))
            self.k += 1
            self.rt.spawn(self._one(self.k), 'heavy.query')

    async def _one(self, k):
        now = int(self.rt.wall() * 1000)
        matchers = {'__name__': 'm%d' % k}
        mean_draw = CARDINALITY_ALPHA / (CARDINALITY_ALPHA - 1)
        n = max(1, round(self.mean_series * pareto(self.cardinality, CARDINALITY_ALPHA) / mean_draw))
        self.fleet.selector_series[(self.tenant, json.dumps(matchers, sort_keys=True))] = n
        req = {'tenant': self.tenant, 'matchers': matchers, 'start': now - self.days * DAY, 'end': now}
        t0 = self.rt.monotonic()
        try:
            await self.rt.rpc(self.lb.choice(self.targets), 'query', req, self.timeout)
            self.out.append((t0, self.rt.monotonic() - t0, 'ok'))
        except Cancelled:
            raise
        except RpcError as e:
            self.out.append((t0, None, str(http_status(e) or 'error')))
        except (RpcTimeout, RpcUnavailable):
            self.out.append((t0, None, 'timeout'))


def deployment(version_module, seed=1, series=40, panels=None):
    cfg = version_module.load()
    for t in cfg['tenants'].values():
        t['active_series'], t['churn_per_h'] = series, 0.0
    for node in cfg['nodes'].values():
        if node['role'] == 'writer':
            node['params'] = dict(node.get('params', {}), record_acks=True)
    for name in [n for n, node in cfg['nodes'].items() if node['role'] == 'reader']:
        del cfg['nodes'][name]
    for k, matchers in enumerate(panels or []):
        cfg['nodes']['panel%d' % (k + 1)] = {'role': 'reader', 'tenant': 'tenant-0001',
                                             'params': {'interval': 30.0, 'range_s': 24 * 3600.0, 'matchers': matchers}}
    w = World(seed=seed)
    return w, cfg, version_module.deploy_sim(w, cfg)


class ScenarioTest(unittest.TestCase):
    def test_a_heavy_tenant_under_processor_sharing_and_under_the_fair_queue(self):
        """Source: the query-scheduler's design (Cortex 1.6, 2020) and DESIGN.md: per-tenant queues served in
        turn so one tenant cannot starve the others; the querier's chunk limit, 2e6 per query and enforced on
        each request it receives (A6 source read, section 1); Grafana's 30 s data-source timeout (section 5).
        Model adds: what reaches the queriers. v2 sends the analyst's 7-day queries whole, and the chunk limit
        refuses every one. v3's frontend splits them by day, each split passes the limit, and the admitted work
        then shares the queriers with the dashboards through the fair queue. The cost model charges CPU only."""
        series = {'tenant-heavy': 20000, 'tenant-a': 5000, 'tenant-b': 5000}
        out = {}
        for version in (2, 3):
            by_seed = []
            for seed in SEEDS:
                f = Fleet(version, seed=seed, series=series)
                c = f.client('clients')
                readers = {t: Reader(c, f.targets, t, interval=30.0, range_s=3600.0, timeout=GRAFANA_TIMEOUT)
                           for t in ('tenant-a', 'tenant-b')}
                heavy = Heavy(f.client('analyst'), f.targets, 'tenant-heavy', 6.0, f, 20000)
                f.run(15.0 + 1800.0)
                lat = [x for r in readers.values() for x in r.stats['latency']]
                failed = sum(sum(r.stats['failed'].values()) for r in readers.values())
                outcomes = {}
                for _, _, o in heavy.out:
                    outcomes[o] = outcomes.get(o, 0) + 1
                row = {'seed': seed, 'dashboard_p50_s': pct(lat, 0.5), 'dashboard_p99_s': pct(lat, 0.99),
                       'dashboard_failed': failed, 'dashboard_ok': len(lat), 'heavy': outcomes,
                       'cpu_share_heavy': round(f.cpu.get('tenant-heavy', 0.0) / sum(f.cpu.values()), 3)}
                if version == 3:
                    waits = {}
                    for m in f.w.recorder.metrics:
                        if m[2] == 'cortex_query_scheduler_queue_duration_seconds':
                            waits.setdefault(m[3]['user'], []).append(m[4])
                    row['queue_wait_p99_s'] = {u: pct(v, 0.99) for u, v in sorted(waits.items())}
                by_seed.append(row)
            out['v%d' % version] = by_seed
        p99 = {v: sorted(r['dashboard_p99_s'] for r in out[v]) for v in out}
        out['summary'] = {v: {'dashboard_p99_s_median': p99[v][len(p99[v]) // 2], 'dashboard_p99_s_min': p99[v][0],
                              'dashboard_p99_s_max': p99[v][-1],
                              'heavy': {o: sum(r['heavy'].get(o, 0) for r in out[v])
                                        for o in sorted({o for r in out[v] for o in r['heavy']})}}
                          for v in ('v2', 'v3')}
        out['caller_timeout_s'] = GRAFANA_TIMEOUT
        FINDINGS['heavy_tenant'] = out
        for two, three in zip(out['v2'], out['v3']):
            # v2: a whole 7-day query of at least 20000 / 3 series fetches past the chunk limit, so none runs
            self.assertEqual(two['heavy'].get('ok', 0), 0)
            self.assertGreater(two['heavy'].get('422', 0), 0)
            # v3: the day splits pass the limit, and the admitted work is served
            self.assertGreater(three['heavy'].get('ok', 0), 0)
            # the fair queue orders turns: the heavy tenant waits longest
            self.assertLess(three['queue_wait_p99_s']['tenant-a'], three['queue_wait_p99_s']['tenant-heavy'])
            self.assertLess(three['queue_wait_p99_s']['tenant-b'], three['queue_wait_p99_s']['tenant-heavy'])
            # and the dashboards wait behind work that v2 never admitted
            self.assertGreater(three['dashboard_p99_s'], two['dashboard_p99_s'])

    def test_repeated_dashboards_cost_one_execution_per_split_in_v3(self):
        """Source: the results cache's purpose in Cortex's query-frontend (2019): repeated dashboard queries
        are answered from cached splits. Model adds: the work per refresh on every component behind it."""
        panels = [{'instance': 'i%d' % k} for k in range(8)]
        out = {}
        for name, module in (('v2', v2), ('v3', v3)):
            w, cfg, nodes = deployment(module, panels=panels)
            w.run(until=14 * 3600)
            qs = [n for n, node in cfg['nodes'].items() if node['role'] == 'querier']

            def count():
                q = {k: sum(nodes[n].stats[k] for n in qs) for k in ('ingester_queries', 'store_queries',
                                                                     'store_gateway_requests')}
                q['bucket_requests'] = sum(m[4] for m in w.recorder.metrics if m[2] == 'bucket_requests'
                                           and m[3].get('op') in ('get', 'head', 'list'))
                q['panel_queries'] = sum(nodes['panel%d' % (k + 1)].stats['ok'] for k in range(8))
                return q
            before = count()
            w.run(until=15 * 3600)
            after = count()
            refreshes = 3600 / 30.0
            out[name] = {k: round((after[k] - before[k]) / refreshes, 2) for k in after}
            failures = {}
            for k in range(8):
                for status, n in nodes['panel%d' % (k + 1)].stats['failed'].items():
                    failures[status] = failures.get(status, 0) + n
            out[name]['panel_failures_whole_run_by_status'] = failures
        # the bucket's background load (compactor, store-gateway and querier index syncs) with no panels at all
        w, cfg, nodes = deployment(v3, panels=[])
        w.run(until=14 * 3600)
        base = sum(m[4] for m in w.recorder.metrics if m[2] == 'bucket_requests' and m[3].get('op') in ('get', 'head', 'list'))
        w.run(until=15 * 3600)
        out['background_bucket_requests_per_30s'] = round((sum(
            m[4] for m in w.recorder.metrics if m[2] == 'bucket_requests' and m[3].get('op') in ('get', 'head', 'list'))
            - base) / 120.0, 2)
        FINDINGS['repeated_dashboards_per_refresh'] = out
        self.assertEqual(out['v2']['panel_queries'], 8)
        self.assertEqual(out['v3']['panel_queries'], 8)
        self.assertLess(out['v3']['store_gateway_requests'], out['v2']['store_gateway_requests'])

    def test_samples_later_than_the_cache_freshness_are_missing_from_cached_results(self):
        """Source: `-query-frontend.max-cache-freshness` "prevents caching very recent results that might
        still be in flux". Model adds: a writer cut off for 15 minutes retries, its samples land late, and a
        split cached meanwhile lacks them for as long as the entry lives."""
        out = {}
        for name, module in (('v2', v2), ('v3', v3)):
            w, cfg, nodes = deployment(module)
            target = 'qf1' if name == 'v3' else 'q1'
            w.run(until=2 * 3600)
            cut_at = w.now()
            dists = sorted(n for n, node in cfg['nodes'].items() if node['role'] == 'distributor')
            for d in dists:  # writer1's remote-write cannot reach a distributor: it retries, backing off to 5 s
                w.net.block('writer1', d)
            answers = []

            def ask(start, end, tag):
                async def go():
                    try:
                        answers.append((tag, await w.nodes['writer2'].rpc(target, 'query', {
                            'tenant': 'tenant-0001', 'matchers': {}, 'start': start, 'end': end}, 120.0)))
                    except (RpcError, RpcTimeout, RpcUnavailable) as e:
                        answers.append((tag, type(e).__name__))
                w.nodes['writer2'].spawn(go(), 'ask')
            # a dashboard looks at the last hour every minute during the stall
            t = cut_at
            while t < cut_at + 15 * 60:
                w.run(until=t)
                now = int(w.nodes['writer2'].wall() * 1000)
                ask(now - H, now, 'during')
                t += 60
            w.run(until=cut_at + 15 * 60)
            for d in dists:
                w.net.unblock('writer1', d)
            w.run(until=cut_at + 30 * 60)  # retries deliver the backlog
            window = (int(cut_at * 1000) - 5 * 60 * 1000, int(cut_at * 1000) + 3 * 60 * 1000)
            acked = sum(len([x for x in ts if window[0] <= x <= window[1]]) for n, ts in nodes['writer1'].acked.values())
            missing_by_hour = []
            for hours in (0.5, 1, 2, 4):
                w.run(until=cut_at + hours * 3600)
                now = int(w.nodes['writer2'].wall() * 1000)
                ask(window[0], window[1], 'after-%sh' % hours)
                w.run(until=w.now() + 30)
                got = answers[-1][1]
                n = sum(len(ts) for _, _, ts in got['series']) if isinstance(got, dict) else None
                missing_by_hour.append((hours, None if n is None else acked - n))
            out[name] = {'acked_in_window': acked, 'missing_after_heal_by_hours': missing_by_hour,
                         'writer_retries': nodes['writer1'].stats.get('retries'), 'distributors': len(dists)}
        FINDINGS['late_samples'] = out
        self.assertEqual([m for _, m in out['v2']['missing_after_heal_by_hours']], [0, 0, 0, 0])
        self.assertTrue(all(m > 0 for _, m in out['v3']['missing_after_heal_by_hours']))

    def test_a_dashboard_wider_than_the_outstanding_limit_gets_429s(self):
        """Source: the configuration reference: "Maximum number of outstanding requests per tenant per
        query-scheduler. In-flight requests above this limit will fail with HTTP response status code 429."
        The code counts queued requests only. Model adds: how wide a dashboard can be."""
        rows = []
        first = None
        for panels in range(4, 15):
            f = Fleet(3, series={'tenant-a': 5000}, schedulers=1, frontends=1)
            c = f.client('grafana')
            got = []

            def ask(k):
                async def go():
                    now = int(c.wall() * 1000)
                    req = {'tenant': 'tenant-a', 'matchers': {'panel': str(k)}, 'start': now - 14 * DAY, 'end': now}
                    try:
                        await c.rpc('qf1', 'query', req, 300.0)
                        got.append('ok')
                    except RpcError as e:
                        got.append(str(http_status(e)))
                c.spawn(go(), 'panel')
            for k in range(panels):
                ask(k)
            f.run(15.0 + 600.0)
            failed = got.count('429')
            rows.append({'panels': panels, 'splits': panels * 15, 'failed_panels': failed,
                         'rejected_splits': f.frontends['qf1'].stats['rejected']})
            if failed and first is None:
                first = panels
        FINDINGS['dashboard_width'] = {'rows': rows, 'first_panels_with_429': first,
                                       'querier_worker_slots': 16, 'max_query_parallelism': 14}
        self.assertIsNotNone(first)
        self.assertEqual(rows[0]['failed_panels'], 0)

    def test_a_scheduler_crash_strands_its_queued_queries_until_their_callers_give_up(self):
        """Source: Mimir's frontend answers an enqueued request only from QueryResult, its caller's context or
        the enqueue path, so nothing fails it when its scheduler dies (the mechanism #16990 reports);
        Grafana's caller gives up at 30 s (A6 source read, section 5). Model adds: which queries a crash at
        600 s strands, and what else it changes. Each seed runs twice, without and with the crash; the two runs
        are identical until the crash, so every query sent before it is compared one to one."""
        series = {'tenant-heavy': 20000, 'tenant-a': 5000, 'tenant-b': 5000}
        rows = []
        for seed in SEEDS:
            row, before = {'seed': seed}, {}
            for arm in ('control', 'crash'):
                f = Fleet(3, seed=seed, series=series)
                c = f.client('clients')
                readers = {t: Reader(c, f.targets, t, interval=30.0, range_s=3600.0, timeout=GRAFANA_TIMEOUT)
                           for t in ('tenant-a', 'tenant-b')}
                heavy = Heavy(f.client('analyst'), f.targets, 'tenant-heavy', 6.0, f, 20000)
                f.run(600.0)
                if arm == 'crash':
                    row['queued_at_crash'] = {u: f.schedulers['qs1'].queued(u) for u in sorted(series)}
                    f.w.crash('qs1')  # the kubelet restarts it
                f.run(600.0 + 1200.0)
                before[arm] = {t0: o for t0, _, o in heavy.out if t0 < 600.0}
                row[arm + '_dashboard_failed'] = sum(sum(r.stats['failed'].values()) for r in readers.values())
            self.assertEqual(set(before['control']), set(before['crash']))  # the same queries until the crash
            changed = sorted((t0, before['control'][t0], before['crash'][t0]) for t0 in before['control']
                             if before['control'][t0] != before['crash'][t0])
            row['stranded'] = [round(t0, 3) for t0, _, o in changed if o == 'timeout']
            row['freed'] = [round(t0, 3) for t0, o, _ in changed if o == 'timeout']
            row['changed'] = len(changed)
            rows.append(row)
        FINDINGS['scheduler_crash'] = {
            'caller_timeout_s': GRAFANA_TIMEOUT, 'crash_at_s': 600.0, 'by_seed': rows,
            'seeds_with_queued': sum(1 for r in rows if sum(r['queued_at_crash'].values())),
            'stranded': sum(len(r['stranded']) for r in rows), 'freed': sum(len(r['freed']) for r in rows),
            'dashboard_failed': {arm: sum(r[arm + '_dashboard_failed'] for r in rows) for arm in ('control', 'crash')}}
        self.assertTrue(any(r['stranded'] for r in rows))
        for r in rows:
            if not sum(r['queued_at_crash'].values()):
                self.assertEqual(r['changed'], 0)  # a crash with an empty queue changes no earlier query
            for t0 in r['stranded']:  # only a query still waiting at the crash can be stranded
                self.assertGreaterEqual(t0, 600.0 - GRAFANA_TIMEOUT)
            self.assertEqual(len(r['freed']) + len(r['stranded']), r['changed'])  # a change is one or the other

    @classmethod
    def tearDownClass(cls):
        if FINDINGS:
            print('\nFINDINGS ' + json.dumps(FINDINGS, sort_keys=True))


if __name__ == '__main__':
    unittest.main()

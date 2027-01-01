"""The copied lookback of Part 2 (T11): one partition of v6 set INACTIVE an hour into a run, its ingesters removed
after the arm's downscale delay, and a querier asked every hour from 10 to 26 hours later for the hour before; one
arm per group of the seven settings the condition spans, raised from 13 to 25 hours (the store cut-off to 24).

  ARMS: arm -> (queriers' settings, ingesters' settings, hours from INACTIVE to the scale-down)
  SETTINGS: the seven settings, as the arms name them (the downscale delay is the third item of an arm)
  copied_13h((seed, arm)) -> per hour, the acknowledged samples of the audited hour a querier did not return

Shared parameters:
- `w`: the World of the run
"""
from __future__ import annotations

import collections
import json
from typing import Any

from cairn.media.partition_ring import INACTIVE
from cairn.rt.api import RpcError, RpcTimeout, RpcUnavailable
from cairn.rt.sim import World
from cairn.versions import role_names, v6

from incidence.score import small_topology


def until_done(w: World, done: Any) -> None:
    """Run the world in steps of 5 s until the event `done` is set."""
    while not done.is_set():
        w.run(until=w.now() + 5)


def quiet_world(seed: int) -> World:
    """A World seeded with `seed` that keeps only calls and touches: the long scenarios read answers and the writers'
    acknowledgements, never the recorder's spans, metrics or keys, and turning those off changes nothing in a run."""
    w = World(seed=seed)
    w.recorder.detail = False
    return w


def forget(w: World) -> None:
    """Drop what the world has recorded so far, for the long scenarios, which read only answers and the writers'
    acknowledgements (nothing in the model reads the recorder); bounds their memory."""
    for rows in (w.recorder.calls, w.recorder.spans, w.recorder.metrics, w.recorder.keys):
        rows.clear()


H = 3600.0
RAISED = {'query_ingesters_within': 25 * H, 'query_store_after': 24 * H}
ARMS = {  # queriers' settings, ingesters' settings, hours from INACTIVE to the scale-down
    'defaults': ({}, {}, 13),
    'lookback_raised': ({'query_ingesters_within': 25 * H}, {}, 13),
    'store_after_raised': (RAISED, {}, 13),
    # what the jsonnet copies from the queriers' lookback: the deletion and downscale delays, not the retention
    'copied': (RAISED, {'delete_inactive_partition_after': 25 * H}, 25),
    'copied_and_retained': (RAISED, {'delete_inactive_partition_after': 25 * H, 'retention': 25 * H}, 25),
    # and the idle TSDB kept open as long (the flag's help asks for >= query-ingesters-within)
    'ingesters_raised': (RAISED, {'delete_inactive_partition_after': 25 * H, 'retention': 25 * H,
                                  'close_idle_tsdb_timeout': 25 * H}, 25),
    # the queriers' own -blocks-storage.tsdb.retention-period too: modules.go makes it the lookback over INACTIVE
    # partitions, capped at query-ingesters-within, and the jsonnet sets it for no process
    'all_raised': (dict(RAISED, ingesters_lookback=25 * H), {'delete_inactive_partition_after': 25 * H,
                   'retention': 25 * H, 'close_idle_tsdb_timeout': 25 * H}, 25),
    'all_but_idle_timeout': (dict(RAISED, ingesters_lookback=25 * H), {'delete_inactive_partition_after': 25 * H,
                             'retention': 25 * H}, 25),
}

SETTINGS = ('query_ingesters_within', 'query_store_after', 'ingesters_lookback', 'delete_inactive_partition_after',
            'downscale_delay', 'retention', 'close_idle_tsdb_timeout')


def copied_13h(args: tuple[int, str]) -> dict:
    """Partition 3 is scaled down an hour into the run (INACTIVE; its ingesters prepared and removed after the arm's
    downscale delay) while queriers and ingesters run with the arm's settings (`ARMS`; by default lookback 13 h,
    store-after 12 h, retention 13 h, partition deletion 13 h). Every hour from 10 h after the downscale a querier
    is asked for the hour before it. Real time constants throughout (blocks of 2 h, store-gateway syncs of 15 minutes), because
    scaling some of them and not others would make losses of its own. Returns, per hour, the acknowledged samples of
    that hour a querier did not return.
    `args` is (seed, arm), one arm of T11."""
    seed, arm = args
    cfg = small_topology(v6.load(), tenants=1)
    for n in role_names(cfg, 'reader'):
        del cfg['nodes'][n]
    for n in role_names(cfg, 'writer'):
        cfg['nodes'][n]['params'] = dict(cfg['nodes'][n].get('params', {}), record_acks=True)
    queriers, ingesters, downscale = ARMS[arm]
    for n in role_names(cfg, 'querier') + role_names(cfg, 'ruler-querier'):
        cfg['nodes'][n]['params'] = dict(cfg['nodes'][n].get('params', {}), **queriers)
    for n in role_names(cfg, 'ingester'):
        cfg['nodes'][n]['params'] = dict(cfg['nodes'][n].get('params', {}), **ingesters)
    w = quiet_world(seed)
    d = v6.deploy_sim(w, cfg)
    t = sorted(cfg['tenants'])[0]
    writer = role_names(cfg, 'writer')[0]
    w.run(until=H)
    down = int(w.nodes[writer].wall() * 1000)
    lc = d['ingester-zone-a-3'].partition_lifecycler
    w.nodes['ingester-zone-a-3'].spawn(lc.set_state(INACTIVE), 'downscale')
    asker, querier, missing, failed = w.node('auditor'), role_names(cfg, 'querier')[0], {}, {}
    acked: list[tuple[str, int]] | None = None
    for hour in range(10, 27):
        for k in range(int(w.now() // H), hour + 1):
            w.run(until=min(H + hour * H, (k + 1) * H))
            forget(w)
        w.run(until=H + hour * H)
        if hour == downscale:  # the downscale delay: the partition's ingesters are prepared and removed
            until_done(w, d.sequence(d.scale_down(['ingester-zone-%s-3' % z for z in 'abc'])))
        answer = []

        async def ask() -> None:
            try:
                answer.append(await asker.rpc(querier, 'query', {'tenant': t, 'matchers': {},
                                                                 'start': down - 3_600_000, 'end': down}, 120.0))
            except (RpcError, RpcTimeout, RpcUnavailable) as e:
                answer.append({'error': str(e), 'series': []})
        asker.spawn(ask(), 'ask')
        while not answer:
            w.run(until=w.now() + 5.0)
        if 'error' in answer[0]:
            failed[hour] = answer[0]['error']
        got = collections.defaultdict(set)
        for labels, _, ts in answer[0]['series']:
            got[json.dumps(labels, separators=(',', ':'))].update(ts)
        if acked is None:  # built once, ten hours on, when every sample stamped before the downscale is acknowledged
            acked = [(k, ts) for k, (_, tss) in d[writer].acked.items() for ts in tss if down - 3_600_000 <= ts <= down]
        missing[hour] = sum(1 for k, ts in acked if ts not in got.get(k, ()))
    out = {'seed': seed, 'arm': arm, 'acked_in_hour': len(acked), 'missing_by_hour_after_downscale': missing,
           'failed_by_hour': failed,
           'partition_3_left': 3 in d[role_names(cfg, 'distributor')[0]].partitions.ring().partition_ids()}
    w.end()
    assert w.errors == [], w.errors[:2]
    return out

"""Checks the review telemetry kit: a record of a real design review is validated field by field, and the scorer
computes each falsification criterion's statistic the way the series computes it, with the model's own
estimators: member errors against the later outcome, the latent correlation of those errors and the error floor
it implies, adoption of worse designs under blind and sequential votes and under a reference heard first or
after, dissent under anonymity, departures from the reference, whether a holder found the flaw the list missed,
attention spent against the budget, and decisions that stalled against the disagreements they raised. Agent panels are scored from Part 2's count record, tier by tier.

Run: python3 -m unittest discover -s tests
"""
import json
import math
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'telemetry'), os.path.join(HERE, '..', 'model')]

import score as sc
from correlation import pair_counts, tetrachoric_from_counts
from sensors import error_floor


def member(mid, **kw):
    """A person on the panel with the given attributes."""
    return dict({'id': mid, 'kind': 'person'}, **kw)


def review(rid, outcome, adopted, order, verdicts, **kw):
    """A review of three people a, b and c, verdicts given as a string such as 'aar' for adopt, adopt, reject."""
    names = ['a', 'b', 'c']
    rec = {'id': rid, 'title': 'design %s' % rid, 'date': '2026-01-0%d' % int(rid[1:]), 'adopted': adopted,
           'order': order, 'members': [member(n) for n in names],
           'verdicts': [{'member': n, 'verdict': 'adopt' if v == 'a' else 'reject', 'phase': 'blind' if order == 'blind' else 'open',
                         'position': None if order == 'blind' else i + 1} for i, (n, v) in enumerate(zip(names, verdicts))],
           'outcome': {'design': outcome, 'judged_by': 'canary'}}
    rec.update(kw)
    return rec


REVIEWS = [review('d1', 'better', True, 'blind', 'aar'), review('d2', 'worse', True, 'sequential', 'aar'),
           review('d3', 'better', False, 'sequential', 'rra'), review('d4', 'worse', False, 'blind', 'rrr')]


class Validation(unittest.TestCase):
    """A valid record passes; each missing or wrong field is named in the problem list."""

    def test_the_examples_shipped_with_the_kit_are_valid(self):
        for name in ('example-reviews.json',):
            with open(os.path.join(HERE, '..', 'telemetry', name), encoding='utf-8') as f:
                self.assertEqual(sc.problems(json.load(f)), [])

    def test_the_readme_quotes_the_report_on_the_examples(self):
        with open(os.path.join(HERE, '..', 'telemetry', 'README.md'), encoding='utf-8') as f:
            text = f.read()
        quoted = text.split('On them the report begins:\n\n```\n', 1)[1].split('```', 1)[0].rstrip('\n').split('\n')
        with open(os.path.join(HERE, '..', 'telemetry', 'example-reviews.json'), encoding='utf-8') as f:
            report = sc.render(json.load(f)['reviews']).split('\n')
        self.assertEqual(report[:len(quoted)], quoted)

    def test_a_valid_record_has_no_problems(self):
        self.assertEqual(sc.problems({'reviews': REVIEWS}), [])

    def test_missing_and_wrong_fields_are_named(self):
        bad = dict(REVIEWS[0], order='round-robin')
        del bad['adopted']
        bad['verdicts'] = bad['verdicts'] + [{'member': 'z', 'verdict': 'adopt', 'phase': 'blind', 'position': None}]
        found = '\n'.join(sc.problems({'reviews': [bad]}))
        self.assertIn('d1: missing adopted', found)
        self.assertIn("d1: order must be one of blind, sequential", found)
        self.assertIn('d1: verdict by z, who is not a member', found)


class Statistics(unittest.TestCase):
    """Each statistic on the four hand-checkable reviews."""

    def setUp(self):
        """The statistics of the four hand-checkable reviews."""
        self.s = sc.review_statistics(REVIEWS)

    def test_member_errors_against_the_outcome(self):
        self.assertEqual(self.s['member_error'], {'a': 0.5, 'b': 0.5, 'c': 0.25})
        self.assertAlmostEqual(self.s['majority_error'], 0.5)
        self.assertAlmostEqual(self.s['decision_error'], 0.5)

    def test_latent_correlation_and_floor_use_the_model(self):
        right = {m: [not e for e in v] for m, v in sc.error_vectors(REVIEWS).items()}
        rhos = [tetrachoric_from_counts(*pair_counts(right[x], right[y])) for x, y in (('a', 'b'), ('a', 'c'), ('b', 'c'))]
        self.assertAlmostEqual(self.s['latent_rho'], math.fsum(rhos) / 3)
        p = math.fsum(self.s['member_error'].values()) / 3
        self.assertAlmostEqual(self.s['floor'], error_floor(p, max(self.s['latent_rho'], 1e-9)))

    def test_worse_designs_adopted_by_order(self):
        self.assertEqual(self.s['by_order']['blind'], {'worse': 1, 'worse_adopted': 0, 'better': 1, 'better_adopted': 1})
        self.assertEqual(self.s['by_order']['sequential'], {'worse': 1, 'worse_adopted': 1, 'better': 1, 'better_adopted': 0})


class Instruments(unittest.TestCase):
    """The reference, the residual list and the attention budget."""

    def test_departures_from_a_reference_recorded_after(self):
        r = review('d1', 'better', True, 'blind', 'aar',
                   reference={'source': 'model', 'verdict': 'adopt', 'heard': 'after',
                              'gen_ai': {'provider.name': 'example', 'request.model': 'model-x'}})
        s = sc.review_statistics([r])
        self.assertAlmostEqual(s['departure_rate'], 1 / 3)

    def test_a_holder_finds_the_flaw_the_list_missed(self):
        found = review('d1', 'worse', False, 'blind', 'rrr', listed=['api', 'storage'], added=['migration'], flaw='migration')
        missed = review('d2', 'worse', True, 'blind', 'aaa', listed=['api'], added=[], flaw='storage')
        s = sc.review_statistics([found, missed])
        self.assertEqual(s['residual'], {'flaws': 2, 'in_list': 0, 'added_by_holders': 1, 'missed': 1})

    def test_attention_against_the_budget(self):
        r = review('d1', 'better', True, 'blind', 'aar', budget_minutes=60,
                   settlements=[{'between': ['a', 'reference'], 'minutes': 20}, {'between': ['c', 'reference'], 'minutes': 25}])
        s = sc.review_statistics([r])
        self.assertEqual(s['attention'], {'reviews': 1, 'settlements': 2, 'minutes': 45, 'budget_minutes': 60, 'over_budget': 0})


class Criteria(unittest.TestCase):
    """Which falsification criteria a set of records can test, and what the rest need."""

    def test_records_without_a_reference_cannot_test_the_departure_rate(self):
        c = {x['id']: x for x in sc.criteria(REVIEWS)}
        self.assertTrue(c['F2']['testable'])
        self.assertFalse(c['F25']['testable'])
        self.assertIn('reference', c['F25']['needs'])
        self.assertIn('few', c['F1']['note'])

    def test_a_debate_and_an_advocate_are_different_criteria(self):
        def with_ref(rid, outcome, adopted, source, heard):
            return review(rid, outcome, adopted, 'blind', 'aar', reference={'source': source, 'verdict': 'adopt', 'heard': heard})
        recs = [with_ref('d1', 'worse', True, 'debate', 'first'), with_ref('d2', 'worse', False, 'debate', 'after'),
                with_ref('d3', 'better', True, 'advocate', 'first')]
        c = {x['id']: x for x in sc.criteria(recs)}
        self.assertTrue(c['F14']['testable'])
        self.assertEqual(c['F14']['observed']['first']['worse_adopted'], 1)
        self.assertFalse(c['F15']['testable'])


class Clock(unittest.TestCase):
    """F23 on ordinary records: decisions that stalled without a verdict, against the disagreements they raised, read
    with the two laws of Proposition 8 fitted as Part 4 fits the IESG's ballots."""

    @staticmethod
    def timed(rid, k, ended):
        return dict(review(rid, 'unknown', False, 'blind', 'rrr'), disagreements=k, ended=ended)

    def test_wrong_clock_fields_are_named(self):
        bad = [dict(review('d1', 'better', True, 'blind', 'aar'), disagreements=-1, ended='lapsed'),
               dict(review('d2', 'better', True, 'blind', 'aar'), ended='stalled')]
        text = '\n'.join(sc.problems({'reviews': bad}))
        self.assertIn('d1: disagreements must be a whole number, zero or more', text)
        self.assertIn('d1: ended must be one of decided, stalled', text)
        self.assertIn('d2: a stalled review cannot be adopted', text)

    def test_decisions_are_counted_by_disagreements(self):
        recs = [self.timed('d1', 0, 'decided'), self.timed('d2', 2, 'stalled'), self.timed('d3', 2, 'decided')]
        clock = sc.review_statistics(recs)['clock']
        self.assertEqual(clock['by_disagreements'], {'0': {'reviews': 1, 'decided': 1}, '2': {'reviews': 2, 'decided': 1}})

    def test_the_patience_factor_is_recovered(self):
        rng = random.Random(9)
        recs = []
        for i in range(6000):
            k = rng.randrange(0, 7)
            rec = self.timed('d1', k, 'decided' if rng.random() < 0.98 * 0.9 ** k else 'stalled')
            rec['id'] = 'r%d' % i
            recs.append(rec)
        clock = sc.review_statistics(recs)['clock']
        self.assertAlmostEqual(clock['constant_share']['kept_per_disagreement'], 0.9, delta=0.01)
        self.assertIn('deadline', clock)

    def test_the_clock_needs_two_counts_of_disagreements(self):
        c = {x['id']: x for x in sc.criteria(REVIEWS)}
        self.assertFalse(c['F23']['testable'])
        self.assertIn('disagreements', c['F23']['needs'])
        recs = [self.timed('d1', 0, 'decided'), self.timed('d2', 3, 'stalled')]
        c = {x['id']: x for x in sc.criteria(recs)}
        self.assertTrue(c['F23']['testable'])
        self.assertEqual(c['F23']['prediction'], 'T44, T45, T49')

    def test_the_deadline_window_needs_a_designed_study(self):
        c = {x['id']: x for x in sc.criteria([self.timed('d1', 0, 'decided'), self.timed('d2', 3, 'stalled')])}
        self.assertFalse(c['F7']['testable'])
        self.assertIn('designed study', c['F7']['needs'])


class Panels(unittest.TestCase):
    """An agent panel scored from Part 2's count record, as Part 2 scores the HELM benchmark."""

    def test_tiers_of_the_shipped_benchmark_match_part_2(self):
        # the kit scores HELM exactly as section T12 does: mean error, latent rho and floor per tier
        path = os.path.join(HERE, '..', 'data', 'model_errors.json')
        tiers = sc.panel_tiers(path, tiers=4, above=0.5)
        with open(os.path.join(HERE, '..', 'expected', 'results.txt'), encoding='utf-8') as f:
            rows = [line for line in f.read().split('\n') if line.startswith('  tier ')][:4]
        for t, row in zip(tiers, rows):
            cells = dict(c.strip().rsplit(' ', 1) for c in row.split('|')[3:6] + row.split('|')[7:8])
            self.assertEqual('%.4f' % t['error'], cells['mean error'])
            self.assertEqual('%.4f' % t['latent_rho'], cells['latent rho'])
            self.assertEqual('%.4f' % t['floor'], cells['floor'])


if __name__ == '__main__':
    unittest.main()

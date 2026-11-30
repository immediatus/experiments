"""Checks the Rust RFC record (Part 1's second public record of engineering design review): the rules that turn the
repository's issues into rows, and that the stored rows hold derived facts only.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'data'), os.path.join(HERE, '..', 'model')]

from calibration import fate_summary
from fetch_rust_rfcs import rfc_rows

RECORD = os.path.join(HERE, '..', 'data', 'rust_rfcs.json')


def issue(labels, merged=False, state='closed', created='2019-03-01T00:00:00Z', closed='2019-04-01T00:00:00Z',
          comments=12, pr=True):
    return {'labels': [{'name': n} for n in labels], 'state': state, 'created_at': created,
            'closed_at': closed if state == 'closed' else None, 'comments': comments,
            **({'pull_request': {'merged_at': closed if merged else None}} if pr else {})}


class Rows(unittest.TestCase):
    """How an RFC's fate is read from its labels."""

    def test_the_four_fates(self):
        rows = rfc_rows([issue(['T-lang'], merged=True),
                         issue(['T-lang', 'T-libs', 'disposition-close', 'finished-final-comment-period']),
                         issue(['T-libs', 'postponed']),
                         issue(['T-lang', 'T-types', 'T-compiler']),
                         issue(['T-cargo'], state='open')])
        self.assertEqual([r['fate'] for r in rows], ['accepted', 'rejected', 'postponed', 'died', 'open'])
        self.assertEqual([r['teams'] for r in rows], [1, 2, 1, 3, 1])

    def test_a_final_comment_period_that_closed_is_a_recorded_no(self):
        rows = rfc_rows([issue(['T-lang', 'final-comment-period']), issue(['T-lang', 'finished-final-comment-period']),
                         issue(['T-libs', 'closed'])])
        self.assertEqual([r['fate'] for r in rows], ['rejected', 'rejected', 'rejected'])

    def test_a_merge_decision_left_unmerged_is_set_apart(self):
        self.assertEqual(rfc_rows([issue(['T-lang', 'disposition-merge', 'finished-final-comment-period'])])[0]['fate'], 'other')

    def test_a_postponement_decided_in_a_comment_period_stays_a_postponement(self):
        self.assertEqual(rfc_rows([issue(['T-lang', 'finished-final-comment-period', 'postponed'])])[0]['fate'], 'postponed')

    def test_issues_that_are_not_proposals_are_dropped(self):
        rows = rfc_rows([issue(['T-lang'], pr=False), issue(['not-rfc']), issue(['april-1st']), issue(['T-lang'])])
        self.assertEqual(len(rows), 1)

    def test_rows_carry_derived_facts_only(self):
        r = rfc_rows([issue(['T-lang'], merged=True)])[0]
        self.assertEqual(set(r), {'year', 'teams', 'comments', 'fate', 'days'})
        self.assertEqual((r['year'], r['comments'], r['days']), (2019, 12, 31.0))


class Summary(unittest.TestCase):
    """The counts the section reports, on hand-made rows."""

    def test_failures_without_a_recorded_decision_are_counted(self):
        rows = [{'year': 2019, 'teams': 1, 'comments': 5, 'fate': f, 'days': d}
                for f, d in (('accepted', 10.0), ('died', 20.0), ('died', 40.0), ('rejected', 90.0), ('postponed', 30.0),
                             ('open', None), ('other', 5.0))]
        s = fate_summary(rows)
        self.assertEqual((s['decided'], s['accepted'], s['died'], s['rejected'], s['postponed']), (5, 1, 2, 1, 1))
        self.assertAlmostEqual(s['without_a_no'], 0.5)
        self.assertEqual(s['median_days']['died'], 30.0)


class Record(unittest.TestCase):
    """The stored record."""

    def test_stored_rows_hold_derived_facts_only(self):
        with open(RECORD, encoding='utf-8') as f:
            rows = json.load(f)['rows']
        self.assertGreater(len(rows), 1000)
        for r in rows:
            self.assertEqual(set(r), {'year', 'teams', 'comments', 'fate', 'days'})
            self.assertIn(r['fate'], ('accepted', 'rejected', 'postponed', 'died', 'open', 'other'))


if __name__ == '__main__':
    unittest.main()

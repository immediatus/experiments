"""Checks Part 1's measurement on the IESG's public ballots: the rules that turn the Datatracker's events into
rows, that the stored record holds derived facts only and is internally consistent, and that the growth exponent of
a power law is read back exactly.

Run: python3 -m unittest discover -s tests
"""
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..', 'model'), os.path.join(HERE, '..', 'data')]

from calibration import log_slope
from fetch_ietf import APPROVE_DRAFT, ballot_rows

RECORD = os.path.join(HERE, '..', 'data', 'ietf_iesg_ballots.json')


class Record(unittest.TestCase):
    """The stored rows carry no person, document or text, and their counts agree with each other."""

    def setUp(self):
        with open(RECORD, encoding='utf-8') as f:
            self.rec = json.load(f)

    def test_rows_hold_derived_facts_only(self):
        keys = {'year', 'objections', 'approved', 'days_to_approval', 'cleared', 'abstained', 'left', 'open'}
        for row in self.rec['rows']:
            self.assertEqual(set(row), keys)

    def test_counts_agree(self):
        for row in self.rec['rows']:
            self.assertGreaterEqual(len(row['cleared']) + row['left'] + row['open'], row['objections'])
            self.assertTrue(all(d >= 0 for d in row['cleared']))
            self.assertEqual(row['approved'], row['days_to_approval'] is not None)
            if row['objections'] == 0:
                self.assertEqual((row['cleared'], row['left'], row['open']), ([], 0, 0))


class Rows(unittest.TestCase):
    """The rules that turn the Datatracker's events into stored rows, on a two-ballot synthetic record."""

    def setUp(self):
        d = '/api/v1/doc/document/x/'
        ballots = [{'id': 1, 'ballot_type': APPROVE_DRAFT, 'doc': d, 'time': '2010-01-01T00:00:00Z', 'type': 'created_ballot'},
                   {'id': 2, 'ballot_type': APPROVE_DRAFT, 'doc': d, 'time': '2010-03-01T00:00:00Z', 'type': 'created_ballot'},
                   {'id': 3, 'ballot_type': '/api/v1/doc/ballottype/1/', 'doc': d, 'time': '2010-01-01T00:00:00Z',
                    'type': 'created_ballot'}]
        approvals = [{'doc': d, 'time': '2010-03-11T00:00:00Z'}]
        b1 = '/api/v1/doc/ballotdocevent/1/'

        def pos(b, who, p, day):
            return {'ballot': b, 'balloter': '/api/v1/person/person/%d/' % who,
                    'pos': '/api/v1/name/ballotpositionname/%s/' % p, 'time': '2010-%s' % day}

        positions = [pos(b1, 1, 'discuss', '01-02T00:00:00Z'), pos(b1, 1, 'discuss', '01-05T00:00:00Z'),
                     pos(b1, 1, 'noobj', '01-12T00:00:00Z'), pos(b1, 2, 'discuss', '01-03T00:00:00Z'),
                     pos(b1, 2, 'norecord', '01-20T00:00:00Z'), pos(b1, 3, 'discuss', '01-04T00:00:00Z'),
                     pos(b1, 5, 'discuss', '01-06T00:00:00Z'), pos(b1, 5, 'abstain', '01-08T00:00:00Z'),
                     pos(None, 4, 'discuss', '01-04T00:00:00Z')]
        self.rows = ballot_rows(ballots, approvals, positions)

    def test_only_approve_ballots_on_drafts_are_kept(self):
        self.assertEqual(len(self.rows), 2)

    def test_a_discuss_clears_from_its_first_entry_and_no_record_counts_as_left(self):
        first = self.rows[0]
        self.assertEqual((first['objections'], first['cleared'], first['left'], first['open']), (4, [2.0, 10.0], 1, 1))

    def test_an_abstention_clears_the_block_and_is_counted(self):
        self.assertEqual(self.rows[0]['abstained'], 1)

    def test_approval_belongs_to_the_latest_ballot_before_it(self):
        self.assertEqual([(r['approved'], r['days_to_approval']) for r in self.rows], [(False, None), (True, 10.0)])

    def test_rows_carry_no_person_or_document(self):
        self.assertFalse(any('/' in str(v) for r in self.rows for v in r.values()))


class Growth(unittest.TestCase):
    """The growth exponent."""

    def test_the_slope_of_a_power_law(self):
        ks = [1, 2, 3, 4, 5, 6]
        self.assertAlmostEqual(log_slope(ks, [3.0 * k ** 1.5 for k in ks]), 1.5)


if __name__ == '__main__':
    unittest.main()

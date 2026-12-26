"""Part 3: causes a rule on component symptoms cannot tell apart. A cause is a medium, reaching its parties, or a
fault inside a component, reaching that component alone; causes with one reach form a class."""
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, '..'), os.path.join(HERE, '..', '..', 'tools')]

import model_path  # noqa: F401
from incidence.isolability import best_share, mean_rule_check, reach_classes  # noqa: E402
from reproduce import t14_register_lines  # noqa: E402


class ReachClasses(unittest.TestCase):

    def test_media_with_one_party_set_and_a_component_with_its_one_party_media_share_a_class(self):
        media = {'bucket:b': {'x', 'y'}, 'ring:r': {'y', 'x'}, 'cache:c': {'x'}}
        self.assertEqual(reach_classes(media, {'x', 'y'}),
                         [['bucket:b', 'ring:r'], ['cache:c', 'component:x'], ['component:y']])

    def test_a_medium_with_no_parties_is_not_a_cause(self):
        self.assertEqual(reach_classes({'kv:k': set()}, {'x'}), [['component:x']])

    def test_the_best_share_named_in_every_model_is_classes_over_causes(self):
        self.assertEqual(best_share([['a', 'b'], ['c', 'd', 'e'], ['f']]), (3, 6))


class MeanRule(unittest.TestCase):

    def test_a_one_party_medium_of_the_most_anomalous_component_beats_every_medium_it_shares(self):
        register = {'bucket:b': ['x', 'y'], 'cache:c': ['x'], 'ring:r': ['y']}
        out = mean_rule_check(register, {'x': 5.0, 'y': 4.9})
        self.assertEqual(out, {'top': 'x', 'owns_single': True, 'first': 'cache:c', 'first_single': True,
                               'predicted_holds': True})

    def test_without_a_one_party_medium_on_the_top_component_nothing_is_predicted(self):
        register = {'bucket:b': ['x', 'y'], 'ring:r': ['y']}
        out = mean_rule_check(register, {'x': 5.0, 'y': 1.0})
        self.assertFalse(out['owns_single'])
        self.assertIsNone(out['predicted_holds'])



class T14Lines(unittest.TestCase):

    def test_the_corollary_counts_and_each_seeds_register_classes_are_printed(self):
        register = {'bucket:b': ['x', 'y'], 'cache:c': ['x'], 'ring:r': ['y']}
        runs = [{'fault': 'none', 'seed': 1, 'detected': False, 'register': register, 'anomalies': {'x': 0.5, 'y': 0.2}},
                {'fault': 'bucket', 'seed': 1, 'detected': True, 'register': register, 'anomalies': {'x': 5.0, 'y': 4.0}},
                {'fault': 'cpu', 'seed': 1, 'detected': True, 'register': register, 'anomalies': {'x': 1.0, 'y': 4.0}}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            t14_register_lines(runs, (1,))
        self.assertEqual(out.getvalue().splitlines(), [
            '  register rule against its corollary: in 2 of 2 detected runs the most anomalous component is the only '
            'party of a registered medium; the first pick was a medium of one party as anomalous in 2 of them',
            '  register of the quiet run, seed 1: 5 causes in 3 classes of one reach; shared: cache:c component:x; '
            'component:y ring:r'])

if __name__ == '__main__':
    unittest.main()

"""One helper lists a configuration's nodes of a role, sorted, for every version and experiment."""
import unittest

import model_path  # noqa: F401
from cairn.versions import role_names


class RoleNames(unittest.TestCase):

    def test_the_nodes_of_a_role_sorted_by_name(self):
        cfg = {'nodes': {'ing-b': {'role': 'ingester'}, 'd1': {'role': 'distributor'}, 'ing-a': {'role': 'ingester'}}}
        self.assertEqual(role_names(cfg, 'ingester'), ['ing-a', 'ing-b'])
        self.assertEqual(role_names(cfg, 'querier'), [])


if __name__ == '__main__':
    unittest.main()

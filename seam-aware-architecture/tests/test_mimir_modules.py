"""The module graph of Mimir's single binary: names, the static dependency map, the ruler's conditional dependencies."""
import unittest

import model_path  # noqa: F401
from incidence.modules import closure, parse_deps, parse_groups, parse_module_names, ruler_deps

EVAL_LOCAL = 't.Cfg.Ruler.QueryFrontend.Address == ""'
WRITES_LOCAL = 't.Cfg.rulerLocalWritesEnabled()'

GO = '''
const (
	API                string = "api"
	MemberlistKV       string = "memberlist-kv"
	Overrides          string = "overrides"
	RuntimeConfig      string = "runtime-config"
	StoreQueryable     string = "store-queryable"
	DistributorService string = "distributor-service"
	QuerierQueryPlanner string = "querier-query-planner"
	Ruler              string = "ruler"
	Querier            string = "querier"
	RulerStorage       string = "ruler-storage"
	Vault              string = "vault"
	All string = "all"
)

func (t *Mimir) setupModuleManager() error {
	rulerDeps := []string{API, MemberlistKV, Overrides, RulerStorage, RuntimeConfig, Vault}
	addRulerDep := func(dep string) {
		if !slices.Contains(rulerDeps, dep) {
			rulerDeps = append(rulerDeps, dep)
		}
	}
	if t.Cfg.Ruler.QueryFrontend.Address == "" {
		addRulerDep(DistributorService)
		addRulerDep(StoreQueryable)
		addRulerDep(QuerierQueryPlanner)
	}
	if t.Cfg.rulerLocalWritesEnabled() {
		addRulerDep(DistributorService)
	}
	deps := map[string][]string{
		//lint:sorted
		API:            {Vault},
		Overrides:      {RuntimeConfig},
		Querier:        {StoreQueryable, Vault},
		Ruler:          rulerDeps,
		StoreQueryable: {Overrides, MemberlistKV},

		All: {Querier, Ruler},
	}
	return nil
}
'''


class ModuleGraph(unittest.TestCase):
    def test_names_map_identifiers_to_module_names(self):
        names = parse_module_names(GO)
        self.assertEqual(names['MemberlistKV'], 'memberlist-kv')
        self.assertNotIn('All', names)

    def test_static_deps_use_module_names_and_skip_all(self):
        deps = parse_deps(GO)
        self.assertEqual(deps['querier'], ['store-queryable', 'vault'])
        self.assertNotIn('all', deps)
        self.assertNotIn('ruler', deps)

    def test_ruler_deps_follow_each_condition(self):
        local = ruler_deps(GO, {EVAL_LOCAL: True, WRITES_LOCAL: False})
        remote = ruler_deps(GO, {EVAL_LOCAL: False, WRITES_LOCAL: True})
        self.assertIn('store-queryable', local)
        self.assertNotIn('store-queryable', remote)
        self.assertIn('ruler-storage', remote)
        self.assertIn('distributor-service', remote)
        self.assertEqual(local.count('distributor-service'), 1)

    def test_a_condition_not_given_is_an_error(self):
        with self.assertRaises(KeyError):
            ruler_deps(GO, {EVAL_LOCAL: True})

    def test_closure_is_transitive_and_contains_the_target(self):
        deps = parse_deps(GO)
        deps['ruler'] = ruler_deps(GO, {EVAL_LOCAL: True, WRITES_LOCAL: True})
        got = closure(deps, 'querier')
        self.assertEqual(got, {'querier', 'store-queryable', 'vault', 'overrides', 'runtime-config', 'memberlist-kv'})


GO_2_17 = '''
const (
	Distributor    string = "distributor"
	Ingester       string = "ingester"
	Querier        string = "querier"
	QueryFrontend  string = "query-frontend"
	QueryScheduler string = "query-scheduler"
	Ruler          string = "ruler"
	StoreGateway   string = "store-gateway"
	Compactor      string = "compactor"
	AlertManager   string = "alertmanager"
	OverridesExporter string = "overrides-exporter"
	Write   string = "write"
	Read    string = "read"
	Backend string = "backend"
	All string = "all"
)

	deps := map[string][]string{
		Querier:                          {QueryFrontend},

		Backend: {QueryScheduler, Ruler, StoreGateway, Compactor, AlertManager, OverridesExporter},
		Read:    {QueryFrontend, Querier},
		Write:   {Distributor, Ingester},

		All: {QueryFrontend, Querier, Ingester, Distributor, StoreGateway, Ruler, Compactor},
	}
'''


class ReadWriteGroups(unittest.TestCase):
    """Mimir up to 2.17 grouped its targets into three deployable processes: read, write and backend."""

    def test_the_three_groups_list_their_targets_by_module_name(self):
        self.assertEqual(parse_groups(GO_2_17), {
            'backend': ['query-scheduler', 'ruler', 'store-gateway', 'compactor', 'alertmanager', 'overrides-exporter'],
            'read': ['query-frontend', 'querier'],
            'write': ['distributor', 'ingester']})

    def test_a_source_without_the_groups_is_an_error(self):
        with self.assertRaises(KeyError):
            parse_groups(GO)


if __name__ == '__main__':
    unittest.main()

"""The scenario tests' report. A scenario test pins its mechanism with assertions and records what it measured with
`record`. The measured values are frozen in expected/findings.json, the way the sections' output is frozen in
expected/results.txt: `record` fails a test whose value differs from the frozen one, or has none, and names where
it differs. Each class prints all it recorded once, after its last test, as one line `FINDINGS <class id> {json}`,
whether or not a value moved, so that a run can be refrozen:

    python3 reproduce.py --simulation > run.log; python3 tests/findings.py run.log

rewrites the classes the log printed and keeps the others.
"""
import json
import os
import statistics
import sys
import unittest

FROZEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'expected', 'findings.json')
PREFIX = 'FINDINGS '


def stats(xs: list) -> dict:
    """The least, the median and the most of `xs`, the summary every scenario records. The median of an even count is
    the mean of the two middle values, as the design notes quote it."""
    return {'min': min(xs), 'median': statistics.median(xs), 'max': max(xs)}


def load(path: str) -> dict:
    """The frozen findings at `path`, by class id, or none if the file does not exist."""
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def first_difference(frozen: object, now: object, where: str) -> str | None:
    """Where `now` first differs from `frozen`, as 'path: frozen x, now y', or None if they are equal."""
    if isinstance(frozen, dict) and isinstance(now, dict):
        for key in sorted(set(frozen) | set(now)):
            if key not in frozen or key not in now:
                return '%s[%r]: %s' % (where, key, 'not frozen' if key not in frozen else 'no longer recorded')
            found = first_difference(frozen[key], now[key], '%s[%r]' % (where, key))
            if found:
                return found
        return None
    if isinstance(frozen, list) and isinstance(now, list):
        for i, (a, b) in enumerate(zip(frozen, now)):
            found = first_difference(a, b, '%s[%d]' % (where, i))
            if found:
                return found
        if len(frozen) != len(now):
            return '%s: frozen %d items, now %d' % (where, len(frozen), len(now))
        return None
    return None if frozen == now else '%s: frozen %s, now %s' % (where, json.dumps(frozen), json.dumps(now))


class ScenarioCase(unittest.TestCase):
    """A class of scenario tests: `record(name, value)` keeps a measured value and checks it against the frozen one,
    and the class prints all it kept at the end."""

    findings: dict
    frozen_path = FROZEN

    @classmethod
    def scenario_id(cls) -> str:
        """The class's key in the frozen file: its module and name, as test_v6_scenarios.ScenarioTest."""
        return '%s.%s' % (cls.__module__, cls.__name__)

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.findings = {}

    def record(self, name: str, value: object) -> None:
        """Keep `value`, JSON-able, as the finding `name` of this class, and fail unless it equals the frozen value.
        Values compare through their JSON text, so a tuple equals the list it is stored as."""
        now = json.loads(json.dumps(value, sort_keys=True))
        type(self).findings[name] = now
        frozen = load(self.frozen_path).get(self.scenario_id(), {})
        if name not in frozen:
            self.fail('%s %s is not frozen: refreeze with python3 tests/findings.py LOG' % (self.scenario_id(), name))
        moved = first_difference(frozen[name], now, name)
        if moved:
            self.fail('%s moved at %s; if the change is meant, refreeze with python3 tests/findings.py LOG'
                      % (self.scenario_id(), moved))

    @classmethod
    def tearDownClass(cls) -> None:
        if cls.findings:
            print('\n' + PREFIX + cls.scenario_id() + ' ' + json.dumps(cls.findings, sort_keys=True))
        super().tearDownClass()


def freeze(logs: list[str], path: str = FROZEN) -> list[str]:
    """Write into `path` the findings of every class the run logs `logs` printed, keeping the classes they did not
    print; returns the class ids written. A log with no findings line is refused."""
    found = {}
    for log in logs:
        with open(log, encoding='utf-8') as f:
            for line in f:
                if line.startswith(PREFIX):
                    scenario, text = line[len(PREFIX):].split(' ', 1)
                    found[scenario] = json.loads(text)
    if not found:
        raise ValueError('no %sline in %s' % (PREFIX, ', '.join(logs)))
    frozen = dict(load(path), **found)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(json.dumps(frozen, sort_keys=True, indent=1) + '\n')
    return sorted(found)


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit('usage: python3 tests/findings.py LOG [LOG ...]')
    print('froze ' + ', '.join(freeze(sys.argv[1:])))

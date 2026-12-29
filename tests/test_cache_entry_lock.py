"""Parallel mlc runs must not build the same cache entry at the same time."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock

_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
for _path in (_root, os.path.join(_root, 'automation')):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from script.cache_lock import (  # noqa: E402
    acquire_cache_lock, cache_lock_path, get_lock_times, held_cache_locks,
    parse_timeout, release_cache_locks)


class TestCacheEntryLock(unittest.TestCase):
    def test_parse_timeout(self):
        for value, seconds in ((300, 300), ('90', 90), ('90s', 90),
                               ('10m', 600), ('2H', 7200), ('1d', 86400),
                               (0, 0)):
            self.assertEqual(parse_timeout('k', value)['timeout'], seconds)
        for value in ('', 'm', '-1', '1.5h', '5 weeks', None, True):
            self.assertEqual(parse_timeout('k', value)['return'], 1, value)

    def test_lock_times(self):
        def times(**run_state):
            r = get_lock_times(run_state)
            return r['timeout'], r['expiration']
        self.assertEqual(times(), (300, 3600))
        self.assertEqual(times(cache_lock_timeout='2h'), (7200, 7200))
        self.assertEqual(times(cache_lock_timeout='2h',
                               tmp_cache_expiration='10m'), (7200, 600))
        self.assertIn('tmp_cache_expiration', get_lock_times(
            {'tmp_cache_expiration': 'x'})['error'])

    def test_nested_use_does_not_wait_and_release_allows_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = cache_lock_path(tmp, ['a', 'b'])
            self.assertEqual(path, cache_lock_path(tmp, ['b', 'a', 'a']))
            self.assertTrue(acquire_cache_lock(path, 60, 60, MagicMock()))
            start = time.time()
            self.assertFalse(acquire_cache_lock(path, 60, 60, MagicMock()))
            self.assertLess(time.time() - start, 5)
            other = cache_lock_path(tmp, ['a'])
            self.assertTrue(acquire_cache_lock(other, 0, 60, MagicMock()))
            release_cache_locks(1)
            self.assertEqual(held_cache_locks(), 1)
            release_cache_locks(0)
            self.assertTrue(acquire_cache_lock(path, 0, 60, MagicMock()))
            release_cache_locks(0)


@unittest.skipIf(os.name == 'nt', 'uses shell scripts and process groups')
class TestParallelCacheCreation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repos = os.path.join(self.tmp, 'MLC')
        self.log = os.path.join(self.tmp, 'log')
        self.release = os.path.join(self.tmp, 'release')
        # Builds hold until released, so slow machines cannot change the order
        self.hold = (f'for n in $(seq 600); do [ -e "{self.release}" ] && break; '
                     'mkdir -p a/b; echo $n >> a/b/progress; sleep 0.2; done')
        self.count = 0
        # Parallel first use of an empty MLC home is not what is tested here
        os.makedirs(os.path.join(self.repos, 'local', 'script'))
        subprocess.run(
            [sys.executable, '-m', 'mlc', 'find', 'cache', '--tags=x'],
            cwd=self.tmp, capture_output=True, check=True,
            env={**os.environ, 'MLC_REPOS': self.repos, 'PYTHONPATH': _root})

    def _script(self, alias, uid, extra, run_sh):
        path = os.path.join(self.repos, 'local', 'script', alias)
        os.makedirs(path)
        with open(os.path.join(path, 'meta.yaml'), 'w') as f:
            f.write(f"alias: {alias}\nuid: '{uid}'\n"
                    "automation_alias: script\n"
                    "automation_uid: 5b4e0237da074764\n"
                    f"tags: [{alias}, locktest]\n{extra}\n")
        with open(os.path.join(path, 'run.sh'), 'w') as f:
            f.write('#!/bin/bash\n' + run_sh)

    def _tool(self, seconds, extra='', fail=''):
        self._script(
            'tool', '1' * 16,
            'cache: true\nnew_env_keys: [TOOL_*]\nenv: {TOOL_X: built}\n'
            + extra,
            f'echo "start $PWD" >> "{self.log}"\n{fail}\nsleep {seconds}\n'
            f'echo "end $PWD" >> "{self.log}"\n')
        # The engine deep-copies its objects for scripts with a customize.py
        path = os.path.join(self.repos, 'local', 'script', 'tool')
        with open(os.path.join(path, 'customize.py'), 'w') as f:
            f.write("def preprocess(i):\n    return {'return': 0}\n\n\n"
                    "def postprocess(i):\n    return {'return': 0}\n")

    def _start(self, tags, *args, **env):
        self.count += 1
        work = os.path.join(self.tmp, f'w{self.count}')
        os.makedirs(work)
        out = open(os.path.join(work, 'out'), 'w')
        self.addCleanup(out.close)
        p = subprocess.Popen(
            [sys.executable, '-m', 'mlc', 'run', 'script',
             f'--tags={tags},locktest', '--quiet', *args],
            cwd=work, stdout=out,
            stderr=subprocess.STDOUT, start_new_session=True,
            env={**os.environ, 'MLC_REPOS': self.repos, 'PYTHONPATH': _root,
                 **env})
        p.out = os.path.join(work, 'out')
        return p

    def _output(self, p):
        with open(p.out) as f:
            return f.read()

    def _wait_until(self, condition):
        deadline = time.time() + 100
        while not condition():
            self.assertLess(time.time(), deadline)
            time.sleep(0.05)

    def _release(self):
        with open(self.release, 'w'):
            pass

    def _release_once_waiting(self, p):
        self._wait_until(lambda: 'Waiting up to' in self._output(p)
                         or p.poll() is not None)
        self._release()

    def _finish(self, *procs, rc=0):
        for p in procs:
            p.wait(timeout=150)
            self.assertEqual(p.returncode, rc, self._output(p))
        return [self._output(p) for p in procs]

    def _events(self, kind):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [x.split()[1] for x in f if x.startswith(kind)]

    def _wait_for_start(self):
        self._wait_until(lambda: self._events('start'))

    def _finished_entries(self):
        with open(os.path.join(self.repos, 'index_cache.json')) as f:
            return [e for e in json.load(f) if 'tool' in e['tags']
                    and not any(t.startswith('tmp') for t in e['tags'])]

    def test_processes_started_together_build_once(self):
        self._tool(2)
        self._finish(*[self._start('tool') for _ in range(4)])
        self.assertEqual(len(self._events('start')), 1)
        self.assertEqual(len(self._finished_entries()), 1)

    def test_late_process_waits_and_reuses_the_result(self):
        self._tool(0, fail=self.hold)
        self._script('user', '2' * 16, 'deps:\n  - tags: tool,locktest',
                     f'echo "env $TOOL_X" >> "{self.log}"\n')
        first = self._start('tool')
        self._wait_for_start()
        second = self._start('user')
        self._release_once_waiting(second)
        _, out = self._finish(first, second)
        self.assertIn('Waiting up to 300 seconds', out)
        self.assertEqual(len(self._events('start')), 1)
        self.assertEqual(self._events('env'), ['built'])

    def test_process_with_an_older_index_reuses_the_result(self):
        self._tool(2)
        self._script('warm', '3' * 16, 'cache: true',
                     f'echo "warm x" >> "{self.log}"\nsleep 1\n')
        self._script('chain', '4' * 16,
                     'deps:\n  - tags: warm,locktest\n  - tags: tool,locktest',
                     'true\n')
        chain = self._start('chain')
        self._wait_until(lambda: self._events('warm'))
        self._finish(chain, self._start('tool'))
        self.assertEqual(len(self._events('start')), 1)

    def test_next_process_takes_over_after_a_failure(self):
        flag = os.path.join(self.tmp, 'failed')
        self._tool(0, fail=f'[ -e "{flag}" ] || '
                           f'{{ sleep 2; touch "{flag}"; exit 1; }}')
        first = self._start('tool')
        self._wait_for_start()
        second = self._start('tool')
        self._finish(first, rc=1)
        self._finish(second)
        starts = self._events('start')
        self.assertEqual((len(starts), len(set(starts))), (2, 1))
        self.assertEqual(len(self._finished_entries()), 1)

    def test_next_process_takes_over_after_a_kill(self):
        flag = os.path.join(self.tmp, 'first')
        self._tool(0, fail=f'[ -e "{flag}" ] || '
                           f'{{ touch "{flag}"; sleep 60; }}')
        first = self._start('tool')
        self._wait_for_start()
        second = self._start('tool')
        self._wait_until(lambda: 'Waiting up to' in self._output(second))
        os.killpg(first.pid, signal.SIGKILL)
        first.wait()
        self._finish(second)
        self.assertEqual(len(self._events('end')), 1)
        self.assertEqual([f for f in os.listdir(os.path.join(
            self.repos, 'local', 'cache_locks')) if f.endswith('.owner')], [])
        self.assertEqual(len(self._finished_entries()), 1)

    def test_timeout_from_meta_creates_a_separate_entry(self):
        self._tool(0, extra='cache_lock_timeout: 1',
                   fail=f'[ -s "{self.log}.n" ] && : > "{self.release}"; '
                        f'echo x >> "{self.log}.n"; ' + self.hold)
        first = self._start('tool')
        self._wait_for_start()
        _, out = self._finish(first, self._start('tool'))
        self.assertIn('not ready after 1 seconds', out)
        self.assertEqual(len(set(self._events('start'))), 2)
        self.assertEqual(len(self._finished_entries()), 2)

    def test_hung_process_is_not_waited_for_after_expiration(self):
        flag = os.path.join(self.tmp, 'first')
        self._tool(0, extra='tmp_cache_expiration: 2',
                   fail=f'[ -e "{flag}" ] || {{ touch "{flag}"; sleep 90; }}')
        hung = self._start('tool')
        self._wait_for_start()
        time.sleep(2.5)
        start = time.time()
        out, = self._finish(self._start('tool'))
        self.assertIn(f'by pid {hung.pid} on', out)
        self.assertIn('no file changes for', out)
        self.assertNotIn('Waiting up to', out)
        out, = self._finish(self._start('tool'))
        self.assertNotIn('may be hung', out)
        self.assertLess(time.time() - start, 30)
        self.assertEqual(len(set(self._events('start'))), 2)
        self.assertIsNone(hung.poll())
        os.killpg(hung.pid, signal.SIGKILL)
        hung.wait()

    def test_active_process_is_waited_for_after_expiration(self):
        self._tool(0, extra='tmp_cache_expiration: 2', fail=self.hold)
        first = self._start('tool')
        self._wait_for_start()
        time.sleep(3)
        second = self._start('tool')
        self._release_once_waiting(second)
        _, out = self._finish(first, second)
        self.assertIn('Waiting up to', out)
        self.assertEqual(len(self._events('start')), 1)

    def test_active_dependency_counts_as_activity(self):
        self._tool(0, fail=self.hold)
        self._script('top', '5' * 16,
                     'cache: true\ntmp_cache_expiration: 2\n'
                     'deps:\n  - tags: tool,locktest',
                     f'echo "top x" >> "{self.log}"\n')
        first = self._start('top')
        self._wait_for_start()
        time.sleep(3)
        second = self._start('top')
        self._release_once_waiting(second)
        _, out = self._finish(first, second)
        self.assertIn('Waiting up to', out)
        self.assertEqual(len(self._events('top')), 1)

    def test_timeout_from_variation(self):
        self._tool(0, extra='cache_lock_timeout: 1\nvariations:\n'
                            '  slow: {cache_lock_timeout: 10m}',
                   fail=self.hold)
        first = self._start('tool,_slow')
        self._wait_for_start()
        second = self._start('tool,_slow')
        self._release_once_waiting(second)
        _, out = self._finish(first, second)
        self.assertIn('Waiting up to 600 seconds', out)
        self.assertEqual(len(self._events('start')), 1)

    def test_different_variations_do_not_wait(self):
        self._tool(3, extra='variations:\n  a: {}\n  b: {}')
        first = self._start('tool,_a')
        self._wait_for_start()
        _, out = self._finish(first, self._start('tool,_b'))
        self.assertNotIn('Waiting up to', out)
        self.assertEqual(len(set(self._events('start'))), 2)

    def test_new_builds_again_in_its_own_folder(self):
        self._tool(0, fail=self.hold)
        first = self._start('tool')
        self._wait_for_start()
        second = self._start('tool', '--new')
        self._wait_until(lambda: len(self._events('start')) == 2
                         or second.poll() is not None)
        self.assertIsNone(first.poll())
        self._release()
        _, out = self._finish(first, second)
        self.assertNotIn('Waiting up to', out)
        self.assertEqual(len(set(self._events('start'))), 2)

    def test_run_waits_for_a_new_build(self):
        self._tool(0, fail=self.hold)
        first = self._start('tool', '--new')
        self._wait_for_start()
        second = self._start('tool')
        self._release_once_waiting(second)
        self._finish(first, second)
        self.assertEqual(len(self._events('start')), 1)

    def test_entry_built_with_new_is_complete_and_reused(self):
        self._tool(0)
        self._finish(self._start('tool', '--new'))
        cache = os.path.join(self.repos, 'local', 'cache')
        self.assertEqual(len(os.listdir(cache)), 1)
        self._finish(self._start('tool'))
        self.assertEqual(len(self._events('start')), 1)

    def _renew_twice(self, extra=''):
        self._tool(0, extra=extra, fail=self.hold)
        self._release()
        self._finish(self._start('tool'))
        os.remove(self.release)
        first = self._start('tool', '--renew')
        self._wait_until(lambda: len(self._events('start')) == 2)
        return first, self._start('tool', '--renew')

    def test_parallel_renew_builds_once(self):
        first, second = self._renew_twice()
        self._release_once_waiting(second)
        _, out = self._finish(first, second)
        self.assertIn('just renewed by another mlc process', out)
        self.assertEqual(len(self._events('start')), 2)
        self.assertEqual(len(self._finished_entries()), 1)
        self._finish(self._start('tool', '--renew'))
        self.assertEqual(len(self._events('start')), 3)

    def test_renew_takes_over_after_a_failed_renew(self):
        first, second = self._renew_twice()
        self._wait_until(lambda: 'Waiting up to' in self._output(second))
        os.killpg(first.pid, signal.SIGKILL)
        first.wait()
        self._release()
        self._finish(second)
        self.assertEqual(len(self._events('end')), 2)
        self.assertEqual(len(set(self._events('start'))), 1)

    def test_renew_after_timeout_uses_a_separate_entry(self):
        first, second = self._renew_twice('cache_lock_timeout: 1')
        self._wait_until(lambda: len(self._events('start')) == 3
                         or second.poll() is not None)
        self._release()
        self._finish(first, second)
        self.assertEqual(len(set(self._events('start'))), 2)

    def test_invalid_timeout_is_reported(self):
        self._tool(0, extra='cache_lock_timeout: soon')
        out, = self._finish(self._start('tool'), rc=1)
        self.assertIn("Invalid cache_lock_timeout 'soon'", out)


if __name__ == '__main__':
    unittest.main()

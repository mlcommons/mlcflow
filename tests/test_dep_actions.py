"""Tests for launching dependencies with actions other than run."""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
_automation_dir = os.path.join(_root, 'automation')
for _path in (_root, _automation_dir):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from mlc.script_action import ScriptAction, ScriptExecutionError  # noqa: E402
from script.dep_actions import (  # noqa: E402
    DEP_ACTIONS, get_dep_action, get_dep_action_input, run_dep_action)


def _automation(**kwargs):
    defaults = dict(add_deps_recursive={}, state={}, const={}, const_state={},
                    recursion_spaces='', logger=MagicMock(),
                    action_object=MagicMock(), cache_action=MagicMock())
    return SimpleNamespace(**{**defaults, **kwargs})


class TestDepActionSelection(unittest.TestCase):
    def _action(self, action, env=None):
        return get_dep_action({'tags': 'a', 'action': action}, env or {})

    def test_defaults_to_run(self):
        self.assertEqual(get_dep_action({'tags': 'a'}, {})['action'], 'run')

    def test_names_and_aliases(self):
        for name, method in {
                'docker': 'docker-run', 'docker-run': 'docker-run',
                'apptainer-run': 'apptainer-run',
                'experiment-run': 'experiment', 'experiment': 'experiment',
                'slurm-run': 'slurm-run', 'remote-slurm-run': 'remote-slurm',
        }.items():
            self.assertEqual(self._action(name)['action'], method)

    def test_every_action_is_a_script_action_method(self):
        for action in DEP_ACTIONS:
            self.assertTrue(callable(getattr(
                ScriptAction, action.replace('-', '_'), None)),
                            action)

    def test_action_from_env(self):
        r = self._action('<<<HOW>>>', {'HOW': 'slurm-run'})
        self.assertEqual(r['action'], 'slurm-run')

    def test_unknown_or_unresolved_action_is_an_error(self):
        for action in ('rm', '<<<UNSET>>>'):
            r = self._action(action)
            self.assertEqual(r['return'], 1)
            self.assertIn(action, r['error'])


class TestDepActionInput(unittest.TestCase):
    def _input(self, dep, action, env=None, automation=None):
        env = env or {}
        r = get_dep_action_input(
            automation or _automation(), dep, action, env, env)
        self.assertEqual(r['return'], 0, r)
        return r['input']

    def test_only_blocks_of_the_action_are_mapped(self):
        dep = {'tags': 'a', 'slurm': {'partition': 'gpu'},
               'docker': {'os': 'rhel'}, 'remote': {'host': 'h'}}
        self.assertEqual(
            self._input(dep, 'slurm-docker'),
            {'tags': 'a', 'slurm_partition': 'gpu', 'docker_os': 'rhel'})

    def test_placeholders_resolved_and_unset_options_omitted(self):
        dep = {'tags': 'a', 'slurm': {
            'partition': '<<<PART>>>', 'account': '<<<UNSET>>>',
            'pre_run_cmds': ['echo <<<PART>>>', '<<<UNSET>>>']}}
        self.assertEqual(
            self._input(dep, 'slurm-run', {'PART': 'gpu'}),
            {'tags': 'a', 'slurm_partition': 'gpu',
             'slurm_pre_run_cmds': ['echo gpu']})

    def test_control_keys_dropped_and_script_inputs_kept(self):
        dep = {'tags': 'a', 'names': ['x'], 'enable_if_env': {'A': ['1']},
               'continue_on_error': True, 'version': '1.2', 'my_input': 'z'}
        self.assertEqual(self._input(dep, 'docker-run'),
                         {'tags': 'a', 'version': '1.2', 'my_input': 'z'})

    def test_isolated_actions_forward_only_requested_env(self):
        env = {'MLC_HF_TOKEN': 'secret', 'MLC_A_1': '1', 'MLC_VERSION': '3'}
        dep = {'tags': 'a', 'env': {'B': '2'}, 'force_env_keys': ['MLC_A_*'],
               'reuse_version': True}
        for action in set(DEP_ACTIONS) - {'run', 'experiment'}:
            self.assertEqual(self._input(dep, action, env)['env'],
                             {'B': '2', 'MLC_A_1': '1', 'MLC_VERSION': '3'})

    def test_experiment_gets_a_copy_of_the_parent_env_and_state(self):
        env, state = {'A': ['1']}, {'s': {'k': 1}}
        dep = {'tags': 'a', 'env': {'B': '2'}, 'exp': {'threads': [1, 2]},
               'experiment': {'tags': 't', 'skip_state_save': True}}
        inp = self._input(dep, 'experiment', env, _automation(state=state))
        self.assertEqual(inp['env'], {'A': ['1'], 'B': '2'})
        self.assertEqual(inp['exp'], {'threads': [1, 2]})
        self.assertEqual(inp['exp_tags'], 't')
        inp['env']['A'].append('x')
        inp['state']['s']['k'] = 2
        self.assertEqual((env, state), ({'A': ['1']}, {'s': {'k': 1}}))

    def test_adr_and_quiet_are_forwarded(self):
        adr = {'compiler': {'tags': 'gcc'}}
        inp = self._input({'tags': 'a'}, 'slurm-run', {'MLC_QUIET': 'yes'},
                          _automation(add_deps_recursive=adr))
        self.assertEqual(inp, {'tags': 'a', 'adr': adr, 'quiet': True})
        self.assertIsNot(inp['adr'], adr)


class TestRunDepAction(unittest.TestCase):
    def test_failure_is_returned_and_cwd_restored(self):
        cwd = os.getcwd()
        automation = _automation()

        def fail(_):
            os.chdir(tempfile.gettempdir())
            raise ScriptExecutionError('boom')
        automation.action_object.experiment = fail
        r = run_dep_action(automation, {'tags': 'a'}, 'experiment', {}, {})
        self.assertEqual((r['return'], r['error']), (1, 'boom'))
        automation.cache_action.invalidate_index.assert_called_once_with()
        self.assertEqual(os.getcwd(), cwd)


    def test_skip_reindex(self):
        for value, calls in ((True, 0), ('yes', 0), (False, 1), ('no', 1)):
            automation = _automation()
            automation.action_object.slurm_run.return_value = {'return': 0}
            dep = {'tags': 'a', 'skip_reindex': value}
            run_dep_action(automation, dep, 'slurm-run', {}, {})
            self.assertEqual(
                automation.cache_action.invalidate_index.call_count, calls)
            self.assertEqual(
                automation.action_object.slurm_run.call_args[0][0],
                {'tags': 'a'})


@unittest.skipIf(os.name == 'nt', 'uses a stub srun shell script')
class TestDepActionsEndToEnd(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.repos = os.path.join(self.tmp, 'MLC')
        self.work = os.path.join(self.tmp, 'work')
        self.bin = os.path.join(self.tmp, 'bin')
        self.srun_args = os.path.join(self.tmp, 'srun.json')
        self.child_out = os.path.join(self.tmp, 'child.txt')
        os.makedirs(self.work)
        os.makedirs(self.bin)
        srun = os.path.join(self.bin, 'srun')
        with open(srun, 'w') as f:
            f.write(f"#!{sys.executable}\nimport json, os, sys\n"
                    f"json.dump(sys.argv[1:], open({self.srun_args!r}, 'w'))\n"
                    "sys.exit(int(os.environ.get('STUB_SRUN_RC', '0')))\n")
        os.chmod(srun, 0o755)
        self._script('child', '1' * 16, 'input_mapping: {threads: THREADS}',
                     f'echo "$THREADS $FROM_PARENT" >> "{self.child_out}"\n')

    def _script(self, alias, uid, extra, run_sh):
        path = os.path.join(self.repos, 'local', 'script', alias)
        os.makedirs(path)
        with open(os.path.join(path, 'meta.yaml'), 'w') as f:
            f.write(f"alias: {alias}\nuid: '{uid}'\n"
                    "automation_alias: script\n"
                    "automation_uid: 5b4e0237da074764\n"
                    f"tags: [{alias}, depactiontest]\n"
                    + textwrap.dedent(extra) + "\n")
        with open(os.path.join(path, 'run.sh'), 'w') as f:
            f.write('#!/bin/bash\n' + run_sh)

    def _run(self, *args, **env):
        return subprocess.run(
            [sys.executable, '-m', 'mlc', 'run', 'script',
             '--tags=parent,depactiontest', '--quiet', *args],
            cwd=self.work, capture_output=True, text=True, timeout=300,
            env={**os.environ, 'MLC_REPOS': self.repos, 'PYTHONPATH': _root,
                 'STUB_TMP': self.tmp,
                 'PATH': self.bin + os.pathsep + os.environ['PATH'], **env})

    def _parent(self, dep):
        self._script(
            'parent', '2' * 16,
            "env: {PART: gpu, FROM_PARENT: hello}\ndeps:\n"
            "  - tags: child,depactiontest\n    names: [child]\n"
            + textwrap.indent(textwrap.dedent(dep), '    '),
            f'echo parent >> "{self.child_out}"\n')

    def _child_lines(self):
        if not os.path.exists(self.child_out):
            return []
        with open(self.child_out) as f:
            return f.read().split('\n')[:-1]

    def test_slurm_dep(self):
        self._parent("action: slurm-run\nslurm: {partition: <<<PART>>>}\n"
                     "env: {X: '<<<FROM_PARENT>>>'}\n")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.srun_args) as f:
            args = json.load(f)
        self.assertEqual(args[args.index('--partition') + 1], 'gpu')
        self.assertIn('mlcr --tags=child,depactiontest', args[-1])
        self.assertIn('--env.X=hello', args[-1])
        self.assertNotIn('--action', args[-1])
        self.assertNotIn('FROM_PARENT', args[-1])
        self.assertEqual(self._child_lines(), ['parent'])

    def test_action_and_options_from_command_line(self):
        self._parent("env: {}\n")
        r = self._run('--adr.child.action=slurm-run',
                      '--adr.child.slurm.partition=cpu')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(self.srun_args) as f:
            args = json.load(f)
        self.assertEqual(args[args.index('--partition') + 1], 'cpu')

    def test_failing_dep_stops_parent_unless_continue_on_error(self):
        self._parent("action: slurm-run\n")
        self.assertNotEqual(self._run(STUB_SRUN_RC='3').returncode, 0)
        self.assertEqual(self._child_lines(), [])
        r = self._run('--adr.child.continue_on_error=yes', STUB_SRUN_RC='3')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._child_lines(), ['parent'])

    def test_experiment_dep_sweeps_inputs(self):
        self._parent("action: experiment-run\n"
                     "experiment: {skip_state_save: true}\n"
                     "exp: {threads: [1, 2]}\n")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._child_lines(),
                         ['1 hello', '2 hello', 'parent'])

    def _stub(self, alias, uid, tags):
        """Script standing in for a container/ssh launcher; dumps its input."""
        self._script(alias, uid, f"tags: [{tags}]\n", 'true\n')
        path = os.path.join(self.repos, 'local', 'script', alias)
        meta = os.path.join(path, 'meta.yaml')
        with open(meta) as f:
            lines = [x for x in f if 'depactiontest]' not in x]
        with open(meta, 'w') as f:
            f.writelines(lines)
        out = os.path.join(self.tmp, alias + '.json')
        with open(os.path.join(path, 'customize.py'), 'w') as f:
            f.write("import json\n\n\ndef preprocess(i):\n"
                    f"    json.dump(i['input'], open({out!r}, 'w'), default=str)\n"
                    "    return {'return': 0}\n")
        return out

    def _load(self, path):
        with open(path) as f:
            return json.load(f)

    def test_docker_dep(self):
        self._stub('b', '3' * 16, 'build,dockerfile')
        self._stub('g', '4' * 16, 'get,docker')
        out = self._stub('r', '5' * 16, 'run,docker,container')
        self._parent("action: docker-run\nthreads: 5\n"
                     "docker: {os: rhel, os_version: '9', shm_size: 4gb}\n")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        inp = self._load(out)
        self.assertEqual((inp['os'], inp['shm_size']), ('rhel', '4gb'))
        self.assertIn('--threads=5', inp['run_cmd'])
        self.assertNotIn('FROM_PARENT', inp['run_cmd'])
        self.assertEqual(self._child_lines(), ['parent'])

    def test_apptainer_dep(self):
        self._stub('b', '3' * 16, 'build,apptainerfile')
        self._stub('g', '4' * 16, 'get-apptainer')
        out = self._stub('r', '5' * 16, 'run,apptainer,container')
        self._parent("action: apptainer-run\nthreads: 5\n"
                     "docker: {os: rhel, os_version: '9'}\n"
                     "apptainer: {os_version: '10'}\n")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        inp = self._load(out)
        self.assertEqual((inp['os'], str(inp['os_version'])), ('rhel', '10'))
        self.assertIn('--threads=5', inp['run_cmd'])

    def test_remote_slurm_dep(self):
        out = self._stub('r', '5' * 16, 'remote,run,cmds,ssh')
        self._parent("action: remote-slurm\nremote: {host: node1}\n"
                     "slurm: {partition: gpu}\n")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        inp = self._load(out)
        self.assertEqual(inp['host'], 'node1')
        cmd = inp['run_cmds'][-1]
        self.assertTrue(cmd.startswith('mlcsr --tags=child'), cmd)
        self.assertIn('--slurm_partition=gpu', cmd)
        self.assertNotIn('remote_host', cmd)

    def _cached_tool_parent(self, action):
        """Parent whose first dep has the launcher cache `tool` elsewhere."""
        count = os.path.join(self.tmp, 'tool.txt')
        self._script('tool', '6' * 16, 'cache: true', f'echo x >> "{count}"\n')
        self._script('other', '7' * 16, 'cache: true', 'true\n')
        self._parent(f"action: {action}\n"
                     "experiment: {skip_state_save: true}\n")
        meta = os.path.join(self.repos, 'local', 'script', 'parent', 'meta.yaml')
        with open(meta) as f:
            text = f.read()
        warm = "deps:\n  - tags: other,depactiontest\n"
        with open(meta, 'w') as f:
            f.write(text.replace("deps:\n", warm)
                    + "  - tags: tool,depactiontest\n")
        # The stub srun fills the shared cache from a separate mlc process
        with open(os.path.join(self.bin, 'srun'), 'w') as f:
            f.write('#!/bin/bash\ncd "$(mktemp -d -p "$STUB_TMP")" && '
                    f'"{sys.executable}" -m mlc run script '
                    '--tags=tool,depactiontest --quiet\n')
        return count

    def _cached_aliases(self):
        with open(os.path.join(self.repos, 'index_cache.json')) as f:
            return sorted(os.path.basename(x['path']).rsplit('_', 1)[0]
                          for x in json.load(f))

    def test_cache_written_by_launched_dep_is_reused(self):
        count = self._cached_tool_parent('slurm-run')
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(count) as f:
            self.assertEqual(f.read(), 'x\n')
        self.assertEqual(self._cached_aliases(), ['other', 'tool'])

    def test_skip_reindex_does_not_lose_the_cache_entry(self):
        count = self._cached_tool_parent('slurm-run')
        self._script('late', '8' * 16, 'cache: true', 'true\n')
        meta = os.path.join(self.repos, 'local', 'script', 'parent', 'meta.yaml')
        with open(meta) as f:
            text = f.read()
        with open(meta, 'w') as f:
            f.write(text.replace('tags: tool,', 'tags: late,'))
        r = self._run('--adr.child.skip_reindex=yes')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(count) as f:
            self.assertEqual(f.read(), 'x\n')
        self.assertEqual(self._cached_aliases(), ['late', 'other', 'tool'])

    def test_cache_copied_back_without_index_entry_is_reused(self):
        count = self._cached_tool_parent('slurm-run')
        with open(os.path.join(self.bin, 'srun'), 'w') as f:
            f.write('#!/bin/bash\nset -e\nD="$(mktemp -d -p "$STUB_TMP")"\n'
                    'cp -a "$MLC_REPOS" "$D/MLC"\ncd "$D"\n'
                    'rm -rf MLC/*.json MLC/local/cache\n'
                    f'MLC_REPOS="$D/MLC" "{sys.executable}" -m mlc run script '
                    '--tags=tool,depactiontest --quiet\n'
                    'cp -a MLC/local/cache/. "$MLC_REPOS/local/cache/"\n')
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(count) as f:
            self.assertEqual(f.read(), 'x\n')
        self.assertEqual(self._cached_aliases(), ['other', 'tool'])

    def test_cache_written_by_experiment_dep_is_reused(self):
        count = self._cached_tool_parent('experiment-run')
        child = os.path.join(self.repos, 'local', 'script', 'child', 'meta.yaml')
        with open(child, 'a') as f:
            f.write("deps:\n  - tags: tool,depactiontest\n")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(count) as f:
            self.assertEqual(f.read(), 'x\n')
        self.assertEqual(self._cached_aliases(), ['other', 'tool'])

    def test_run_dep_ignores_option_blocks(self):
        self._parent("docker: {os: rhel}\nthreads: 7\n")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._child_lines(), ['7 hello', 'parent'])


if __name__ == '__main__':
    unittest.main()

import copy
import fnmatch
import os
import re

import mlc.utils as utils
from mlc.script_action import ScriptExecutionError
from utils import is_true

# Dep option block -> prefix of the matching CLI options
OPTION_BLOCKS = {
    'docker': 'docker_',
    'apptainer': 'apptainer_',
    'slurm': 'slurm_',
    'remote': 'remote_',
    'experiment': 'exp_',
}

# Action -> option blocks it uses. Apptainer falls back to
# docker_* options, so it takes both.
DEP_ACTIONS = {
    'run': (),
    'docker-run': ('docker',),
    'apptainer-run': ('docker', 'apptainer'),
    'experiment': ('experiment',),
    'slurm-run': ('slurm',),
    'slurm-docker': ('slurm', 'docker'),
    'slurm-apptainer': ('slurm', 'docker', 'apptainer'),
    'slurm-experiment': ('slurm', 'experiment'),
    'remote-run': ('remote',),
    'remote-docker': ('remote', 'docker'),
    'remote-experiment': ('remote', 'experiment'),
    'remote-slurm': ('remote', 'slurm'),
    'remote-slurm-docker': ('remote', 'slurm', 'docker'),
    'remote-slurm-apptainer': ('remote', 'slurm', 'docker', 'apptainer'),
    'remote-slurm-experiment': ('remote', 'slurm', 'experiment'),
}

DEP_ACTION_ALIASES = {
    'docker': 'docker-run',
    'apptainer': 'apptainer-run',
    'experiment-run': 'experiment',
    'remote-slurm-run': 'remote-slurm',
}

# Dep keys consumed by _run_deps itself, never inputs of the dependent script
DEP_CONTROL_KEYS = {
    'names', 'env', 'state', 'const', 'const_state',
    'enable_if_env', 'enable_if_any_env', 'skip_if_env', 'skip_if_any_env',
    'skip_if_fake_run', 'update_tags_from_env', 'update_tags_if_env',
    'update_tags_from_env_with_prefix', 'update_meta_if_env',
    'force_env_keys', 'reuse_version', 'inherit_variation_tags',
    'skip_inherit_variation_groups', 'inherit_cache_expiration',
    'dynamic', 'continue_on_error', 'skip_reindex',
}


def _resolve(value, env):
    """Resolve <<<KEY>>> placeholders, dropping entries whose KEY is not set."""
    if isinstance(value, str):
        value = re.sub(r'<<<(.*?)>>>',
                       lambda m: str(env.get(m.group(1), m.group(0))), value)
        return None if '<<<' in value else value
    if isinstance(value, dict):
        resolved = {k: _resolve(v, env) for k, v in value.items()}
        return {k: v for k, v in resolved.items() if v is not None}
    if isinstance(value, list):
        return [v for v in (_resolve(x, env) for x in value) if v is not None]
    return value


def is_dep_action_key(key, value):
    return key == 'action' or (
        (key in OPTION_BLOCKS or key == 'exp') and isinstance(value, dict))


def get_dep_action(dep, env):
    """Return the canonical name of the action to use for a dependency."""
    requested = dep.get('action') or 'run'
    action = str(_resolve(requested, env)).strip().replace('_', '-')
    action = DEP_ACTION_ALIASES.get(action, action)
    if action not in DEP_ACTIONS:
        supported = ', '.join(DEP_ACTIONS)
        return {'return': 1,
                'error': f"Unsupported action '{requested}' for dependency "
                f"with tags: {dep.get('tags')}. Supported actions: {supported}"}
    return {'return': 0, 'action': action}


def get_dep_action_input(self_module, dep, action, env, placeholder_env):
    """Build the input for a dependency launched with a non-run action."""
    inputs = {}
    if self_module.add_deps_recursive:
        inputs['adr'] = copy.deepcopy(self_module.add_deps_recursive)

    dep_inputs = {k: v for k, v in dep.items()
                  if k not in DEP_CONTROL_KEYS and not is_dep_action_key(k, v)
                  and k not in OPTION_BLOCKS}
    utils.merge_dicts({'dict1': inputs,
                       'dict2': _resolve(dep_inputs, placeholder_env),
                       'append_lists': True, 'append_unique': True})
    inputs['tags'] = dep['tags']

    blocks = DEP_ACTIONS[action]
    for block in blocks:
        options = dep.get(block) or {}
        if not isinstance(options, dict):
            return {'return': 1,
                    'error': f"'{block}' must be a dictionary in the "
                    f"dependency with tags: {dep.get('tags')}"}
        for key, value in _resolve(options, placeholder_env).items():
            inputs[OPTION_BLOCKS[block] + key] = value

    if 'experiment' in blocks and dep.get('exp'):
        inputs['exp'] = _resolve(dep['exp'], placeholder_env)

    if is_true(env.get('MLC_QUIET', '')):
        inputs['quiet'] = True

    if action == 'experiment':
        for key in ['env', 'state', 'const', 'const_state']:
            source = env if key == 'env' else getattr(self_module, key)
            inputs[key] = copy.deepcopy(source)
    else:
        # These become command line flags in another environment, so host
        # detected values (and tokens) are forwarded only on request.
        patterns = list(dep.get('force_env_keys', []))
        if is_true(dep.get('reuse_version', False)):
            patterns.append('MLC_VERSION*')
        inputs['env'] = {
            k: copy.deepcopy(v) for k, v in env.items()
            if any(fnmatch.fnmatchcase(k, p) for p in patterns)}

    for key in ['env', 'state', 'const', 'const_state']:
        if dep.get(key):
            utils.merge_dicts({'dict1': inputs.setdefault(key, {}),
                               'dict2': copy.deepcopy(dep[key]),
                               'append_lists': True, 'append_unique': True})
        if not inputs.get(key):
            inputs.pop(key, None)

    return {'return': 0, 'input': inputs}


def run_dep_action(self_module, dep, action, env, placeholder_env):
    """Run a dependency with a non-run action. Its env/state is not returned."""
    r = get_dep_action_input(self_module, dep, action, env, placeholder_env)
    if r['return'] > 0:
        return r

    self_module.logger.info(
        f"{self_module.recursion_spaces}  * {action} "
        f"dependency: {dep['tags']}")

    cur_dir = os.getcwd()
    try:
        method = getattr(self_module.action_object, action.replace('-', '_'))
        return method(r['input'])
    except ScriptExecutionError as e:
        return {'return': 1, 'error': str(e)}
    finally:
        # A failed experiment leaves the process in its own run folder
        os.chdir(cur_dir)
        # Other processes may have added caches that our loaded index lacks
        if not is_true(dep.get('skip_reindex', False)):
            for action_object in (self_module.action_object.parent,
                                  self_module.action_object,
                                  self_module.cache_action):
                action_object.invalidate_index()

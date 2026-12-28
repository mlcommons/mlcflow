import hashlib
import os
import threading

from filelock import FileLock, Timeout

from script.script_utils import (
    prune_cache_for_selected_script, prune_scripts_using_cache,
    search_script_cache)

DEFAULT_TIMEOUT = 300

_UNITS = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}

# (path, lock) pairs held by this thread, innermost last. Not kept on the
# automation object because the engine deep-copies it and locks cannot be copied
_thread = threading.local()


def _held():
    return _thread.__dict__.setdefault('locks', [])


def parse_timeout(value):
    """Convert 90, '90', '90s', '10m', '2h' or '1d' to seconds."""
    text = str(value).strip().lower()
    unit = _UNITS.get(text[-1:])
    number = text[:-1] if unit else text
    if not number.isdigit():
        return {'return': 1,
                'error': f"Invalid cache_lock_timeout '{value}': expected "
                "seconds or a number followed by s, m, h or d"}
    return {'return': 0, 'timeout': int(number) * (unit or 1)}


def cache_lock_path(local_repo_path, tags):
    key = hashlib.sha256('\n'.join(sorted(set(tags))).encode()).hexdigest()
    return os.path.join(local_repo_path, 'cache_locks', key[:32] + '.lock')


def acquire_cache_lock(path, timeout, logger, prefix=''):
    """Return True if locked, False if the cache entry must not be shared."""
    # FileLock would block on a lock held by its own thread
    if any(path == held_path for held_path, _ in _held()):
        return False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lock = FileLock(path)
        try:
            lock.acquire(timeout=0)
        except Timeout:
            logger.info(
                f"{prefix}  - Another mlc process is creating this cache "
                f"entry. Waiting up to {timeout} seconds for it ...")
            lock.acquire(timeout=timeout)
    except Timeout:
        logger.warning(
            f"{prefix}  - Cache entry still not ready after {timeout} "
            "seconds, creating a separate one. Set cache_lock_timeout in "
            "the script meta to wait longer.")
        return False
    except (OSError, NotImplementedError) as e:
        logger.warning(
            f"{prefix}  - Could not lock {path} ({e}), creating a separate "
            "cache entry")
        return False
    _held().append((path, lock))
    return True


def held_cache_locks():
    return len(_held())


def release_cache_locks(keep):
    """Release the innermost locks until only `keep` are held."""
    while len(_held()) > keep:
        _held().pop()[1].release()


def reload_script_cache(self_module, script_item, script_tags, variation_tags):
    """Search the finished cache entries of a script again from disk."""
    # access() searches with a copy of the parent, which has its own index
    for action_object in (self_module.action_object.parent,
                          self_module.action_object,
                          self_module.cache_action):
        action_object.reload_index()
    r = search_script_cache(
        self_module.cache_action, ','.join(script_tags), variation_tags,
        self_module.recursion_spaces, self_module.logger)
    if r['return'] > 0:
        return r
    # Also sets associated_script_item_uid, which the next call relies on
    r = prune_scripts_using_cache([script_item], r['cache_list'])
    if r['return'] > 0:
        return r
    return {'return': 0, 'cache_list': prune_cache_for_selected_script(
        r['cache_list'], script_item)}

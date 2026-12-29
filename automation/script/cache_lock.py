import hashlib
import os
import socket
import threading
import time

from filelock import FileLock, Timeout

from script.script_utils import (
    prune_cache_for_selected_script, prune_scripts_using_cache,
    search_script_cache)

DEFAULT_TIMEOUT = 300
DEFAULT_TMP_EXPIRATION = 3600

_UNITS = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}

# (path, lock) pairs held by this thread, innermost last. Not kept on the
# automation object because the engine deep-copies it and locks cannot be copied
_thread = threading.local()


def _held():
    return _thread.__dict__.setdefault('locks', [])


def parse_timeout(key, value):
    """Convert 90, '90', '90s', '10m', '2h' or '1d' to seconds."""
    text = str(value).strip().lower()
    unit = _UNITS.get(text[-1:])
    number = text[:-1] if unit else text
    if not number.isdigit():
        return {'return': 1,
                'error': f"Invalid {key} '{value}': expected "
                "seconds or a number followed by s, m, h or d"}
    return {'return': 0, 'timeout': int(number) * (unit or 1)}


def get_lock_times(run_state):
    """Return the wait timeout and tmp expiration of a script in seconds."""
    r = parse_timeout('cache_lock_timeout', run_state.get(
        'cache_lock_timeout', DEFAULT_TIMEOUT))
    if r['return'] > 0:
        return r
    timeout = r['timeout']

    # A long wait asked for by the script must not be cut by the default
    r = parse_timeout('tmp_cache_expiration', run_state.get(
        'tmp_cache_expiration', max(DEFAULT_TMP_EXPIRATION, timeout)))
    if r['return'] > 0:
        return r
    return {'return': 0, 'timeout': timeout, 'expiration': r['timeout']}


def _owner_file(path):
    # Separate file, as FileLock truncates the lock file on every attempt
    return path + '.owner'


def _write_owner(path):
    try:
        with open(_owner_file(path), 'w') as f:
            f.write(f"pid {os.getpid()} on {socket.gethostname()}")
    except OSError:
        pass


def note_cache_path(cached_path):
    """Count changes in a cache folder as activity of all held locks."""
    for path, _ in _held():
        try:
            with open(_owner_file(path), 'a') as f:
                f.write('\n' + cached_path)
        except OSError:
            pass


def _mtimes(folder):
    for root, dirs, files in os.walk(folder):
        for name in ['.'] + files:
            try:
                yield os.lstat(os.path.join(root, name)).st_mtime
            except OSError:
                continue


def _read_owner(path, expiration):
    """Return (description, idle seconds). Stops at the first recent change."""
    try:
        with open(_owner_file(path)) as f:
            owner, *folders = f.read().split('\n')
            latest = os.fstat(f.fileno()).st_mtime
    except OSError:
        return 'unknown process', 0
    now = time.time()
    for folder in folders:
        if now - latest <= expiration:
            break
        for mtime in _mtimes(folder):
            latest = max(latest, mtime)
            if now - latest <= expiration:
                break
    return owner, now - latest


def cache_lock_path(local_repo_path, tags):
    key = hashlib.sha256('\n'.join(sorted(set(tags))).encode()).hexdigest()
    return os.path.join(local_repo_path, 'cache_locks', key[:32] + '.lock')


def acquire_cache_lock(path, timeout, expiration, logger, prefix=''):
    """Return True if locked, False if the cache entry must not be shared."""
    # FileLock would block on a lock held by its own thread
    if any(path == held_path for held_path, _ in _held()):
        return False
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lock = FileLock(path)
        try:
            # Not 0, so that a new owner has time to replace a stale owner file
            lock.acquire(timeout=min(1, timeout))
        except Timeout:
            if timeout == 0:
                logger.info(
                    f"{prefix}  - Another mlc process is creating this cache "
                    "entry. Creating a separate one.")
                return False
            owner, idle = _read_owner(path, expiration)
            if idle > expiration:
                logger.warning(
                    f"{prefix}  - Cache entry is being created by {owner}, "
                    f"which may be hung: no file changes for {int(idle)} "
                    "seconds. Not waiting for it, creating a separate one.")
                return False
            logger.info(
                f"{prefix}  - Another mlc process ({owner}) is creating this "
                f"cache entry. Waiting up to {timeout} seconds for it ...")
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
    _write_owner(path)
    _held().append((path, lock))
    return True


def held_cache_locks():
    return len(_held())


def release_cache_locks(keep):
    """Release the innermost locks until only `keep` are held."""
    while len(_held()) > keep:
        path, lock = _held().pop()
        try:
            os.remove(_owner_file(path))
        except OSError:
            pass
        lock.release()


def get_state_id(cached_path):
    """Identify the saved state of an entry, to see if it was replaced."""
    try:
        # Opened rather than stat'ed, as NFS clients may cache attributes
        with open(os.path.join(cached_path, 'mlc-cached-state.json')) as f:
            stat = os.fstat(f.fileno())
            return stat.st_ino, stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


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

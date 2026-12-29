"""Index saves must keep entries written by other mlc processes."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

_repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)

from mlc.index import Index  # noqa: E402
from mlc.repo import Repo  # noqa: E402

_WORKER = """
import sys
sys.path.insert(0, sys.argv[1])
from tests.test_index_concurrent_save import add_cache, open_index
rp, worker, count = sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
index = open_index(rp)
print('ready', flush=True)
sys.stdin.readline()
for n in range(count):
    add_cache(index, rp, f'{worker:08x}{n:08x}')
"""


def open_index(rp):
    local = os.path.join(rp, 'local')
    return Index(rp, [Repo(path=local, meta={'alias': 'local'})])


def _meta(uid, tags=('t',)):
    return {'uid': uid, 'alias': f'c{uid}', 'tags': list(tags)}


def _path(rp, uid):
    return os.path.join(rp, 'local', 'cache', uid)


def add_cache(index, rp, uid, tags=('t',)):
    os.makedirs(_path(rp, uid), exist_ok=True)
    with open(os.path.join(_path(rp, uid), 'meta.json'), 'w') as f:
        json.dump(_meta(uid, tags), f)
    index.update(_meta(uid, tags), 'cache', _path(rp, uid), index.repos[0])


class IndexConcurrentSaveTest(unittest.TestCase):
    A, B, C = 'a' * 16, 'b' * 16, 'c' * 16

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rp = tmp.name
        os.makedirs(os.path.join(self.rp, 'local', 'cache'))

    def _disk(self):
        with open(os.path.join(self.rp, 'index_cache.json')) as f:
            return {e['uid']: e['tags'] for e in json.load(f)}

    def _two(self):
        add_cache(open_index(self.rp), self.rp, self.A)
        return open_index(self.rp), open_index(self.rp)

    def test_additions_of_both_are_kept(self):
        one, two = self._two()
        add_cache(one, self.rp, self.B)
        add_cache(two, self.rp, self.C)
        self.assertEqual(set(self._disk()), {self.A, self.B, self.C})
        self.assertEqual({e['uid'] for e in two.indices['cache']},
                         {self.A, self.B, self.C})
        self.assertTrue(all(isinstance(e['repo'], Repo)
                            for e in two.indices['cache']))

    def test_update_by_other_is_not_reverted(self):
        one, two = self._two()
        add_cache(one, self.rp, self.A, tags=('new',))
        add_cache(two, self.rp, self.B)
        self.assertEqual(self._disk()[self.A], ['new'])

    def test_removal_by_other_is_not_undone(self):
        one, two = self._two()
        one.rm(_meta(self.A), 'cache', _path(self.rp, self.A))
        add_cache(two, self.rp, self.B)
        self.assertEqual(set(self._disk()), {self.B})

    def test_own_removal_keeps_additions_of_other(self):
        one, two = self._two()
        add_cache(one, self.rp, self.B)
        two.rm(_meta(self.A), 'cache', _path(self.rp, self.A))
        self.assertEqual(set(self._disk()), {self.B})

    def test_unreadable_or_missing_file_is_rewritten_in_full(self):
        path = os.path.join(self.rp, 'index_cache.json')
        index, _ = self._two()
        with open(path, 'w') as f:
            f.write('[{"uid": ')
        add_cache(index, self.rp, self.B)
        self.assertEqual(set(self._disk()), {self.A, self.B})
        os.remove(path)
        index.save()
        self.assertEqual(set(self._disk()), {self.A, self.B})

    def test_force_rebuild_drops_entries_without_a_folder(self):
        index, _ = self._two()
        index.update(_meta(self.B), 'cache', _path(self.rp, self.B),
                     index.repos[0])
        index.build_index(force_rebuild=True)
        self.assertEqual(set(self._disk()), {self.A})

    @unittest.skipIf(os.name == 'nt', 'uses POSIX file modes')
    def test_killed_or_failed_write_keeps_the_old_file(self):
        index, _ = self._two()
        with patch('mlc.utils.os.replace', side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                add_cache(index, self.rp, self.B)
        self.assertEqual(set(self._disk()), {self.A})
        self.assertEqual(
            [f for f in os.listdir(self.rp) if f.endswith('.tmp')], [])
        umask = os.umask(0o022)
        self.addCleanup(os.umask, umask)
        for path in (*index.index_files.values(), index.modified_times_file):
            os.remove(path)
        open_index(self.rp)
        for path in (*index.index_files.values(), index.modified_times_file):
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o644, path)

    def test_only_reindex_rewrites_unchanged_files(self):
        index, other = self._two()
        add_cache(other, self.rp, self.B)
        paths = list(index.index_files.values())
        for p in paths:
            os.utime(p, (1, 1))
        index.save()
        self.assertEqual([os.path.getmtime(p) for p in paths], [1] * 3)
        index.build_index(force_rebuild=True)
        self.assertTrue(all(os.path.getmtime(p) > 1 for p in paths))
        self.assertEqual(set(self._disk()), {self.A, self.B})

    def test_parallel_processes_lose_nothing(self):
        open_index(self.rp)
        workers, count = 4, 15
        procs = [subprocess.Popen(
            [sys.executable, '-c', _WORKER, _repo_root, self.rp, str(w),
             str(count)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            text=True) for w in range(workers)]
        for p in procs:
            self.assertEqual(p.stdout.readline().strip(), 'ready')
        for p in procs:
            p.stdin.write('\n')
            p.stdin.flush()
        for p in procs:
            p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0)
        self.assertEqual(len(self._disk()), workers * count)


if __name__ == '__main__':
    unittest.main()

import unittest

from mlc.action import Action


class TestRmUnknownOptions(unittest.TestCase):
    def setUp(self):
        self.action = object.__new__(Action)
        self.action.action_type = "cache"
        self.action.search = self.fail_if_called

    def fail_if_called(self, *args, **kwargs):
        self.fail("rm must not search when given unknown options")

    def test_unknown_option_is_rejected_before_search(self):
        for target in ["cache", "script"]:
            res = self.action.rm(
                {'uid': 'c49eb8c828174949', 'f': True, 'target_name': target})
            self.assertEqual(res['return'], 1)
            self.assertIn('--uid', res['error'])
            self.assertIn('Nothing was removed', res['error'])


if __name__ == '__main__':
    unittest.main()

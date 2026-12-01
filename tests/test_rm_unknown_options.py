import unittest

from mlc.action import Action
from mlc.experiment_action import ExperimentAction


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

    def test_item_repo_is_rejected_because_rm_does_not_forward_it(self):
        for target in ["cache", "experiment"]:
            res = self.action.rm(
                {'item_repo': 'some-repo', 'f': True, 'target_name': target})
            self.assertEqual(res['return'], 1)
            self.assertIn('--item_repo', res['error'])

    def test_experiment_rm_by_artifact_reaches_search(self):
        searched = []
        self.action.search = lambda inp: searched.append(inp) or {
            'return': 0, 'list': []}
        experiment = object.__new__(ExperimentAction)
        experiment.parent = self.action
        res = experiment.rm({'artifact': 'my-exp', 'f': True})
        self.assertEqual(res['return'], 0)
        self.assertEqual(searched[0]['alias'], 'my-exp')
        self.assertEqual(searched[0]['target_name'], 'experiment')

    def test_experiment_rm_without_filter_fetches_all(self):
        searched = []
        self.action.search = lambda inp: searched.append(inp) or {
            'return': 0, 'list': []}
        experiment = object.__new__(ExperimentAction)
        experiment.parent = self.action
        res = experiment.rm({'f': True})
        self.assertEqual(res['return'], 0)
        self.assertTrue(searched[0].get('fetch_all'))
        self.assertEqual(searched[0]['target_name'], 'experiment')


if __name__ == '__main__':
    unittest.main()

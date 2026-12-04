"""Public interface tests. Intentionally no complete answer or reference outputs."""
import importlib.util
import math
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location('kernel', Path(__file__).parents[1]/'src/learner.py')
k = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(k)


class InterfaceTests(unittest.TestCase):
    def test_metrics_edges(self):
        self.assertIsNone(k.metrics([], [])['log_loss'])
        self.assertIsNone(k.metrics([0, 0], [0.1, 0.1])['roc_auc'])
        self.assertEqual(k.metrics([0, 1], [0.5, 0.5])['roc_auc'], 0.5)

    def test_cpu_model_is_json_state(self):
        vocab = {field: ['__MISSING__', '__UNKNOWN__'] for field in k.FIELDS}
        model = k.fit([], [], vocab)
        self.assertEqual(model['train_prevalence'], 0.5)
        self.assertTrue(math.isfinite(model['intercept']))
        self.assertEqual(model['features'], list(k.FEATURES))
        self.assertNotIn('clicked_24h', model['features'])


if __name__ == '__main__': unittest.main()

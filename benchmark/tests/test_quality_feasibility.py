"""Public mathematical regression; no actual final seed, case, label or answer."""
import unittest
from benchmark.ml_reference import scores


class QualityFeasibilityTests(unittest.TestCase):
    def test_good_ranking_does_not_guarantee_lower_log_loss_than_constant(self):
        labels=[0,0,1,1]
        model=scores(labels,[.01,.02,.10,.11]);constant=scores(labels,[.5]*4)
        self.assertEqual(model['roc_auc'],1.0)
        self.assertGreater(model['log_loss'],constant['log_loss'])
        # An exact match to a prescribed reference has the same loss; a strict
        # constant veto would reject both. Keep process and statistical evidence distinct.
        reference=scores(labels,[.01,.02,.10,.11])
        self.assertEqual(model,reference)


if __name__=='__main__':unittest.main()

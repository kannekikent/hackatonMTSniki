import json
from pathlib import Path
import unittest
from benchmark.specs import validate_grade_result


class FinalPlanTests(unittest.TestCase):
    def test_plan_is_balanced_and_does_not_claim_implemented_final_tasks(self):
        value=json.loads((Path(__file__).parents[1]/'final_plan.json').read_text())
        self.assertEqual(value['executable_final_tasks'],0)
        self.assertEqual(value['target_successes'],12)
        self.assertEqual(len(value['tasks']),15)
        self.assertEqual(value['visibility'],'public_capability_plan_not_final_task_materials')
        seen=set()
        for role in ('analyst','engineer','ml_engineer'):
            entries=[t for t in value['tasks'] if t['role']==role]
            self.assertEqual(sorted(t['difficulty'] for t in entries),['easy','easy','hard','medium','medium'])
            for task in entries:
                self.assertNotIn(task['plan_id'],seen); seen.add(task['plan_id'])
                self.assertEqual(task['readiness'],'planned_not_executable')
                self.assertFalse(task['private_materials_ready'])
                for name in ('goal','prerequisites','acceptance','resources','artifacts','verification','success','failure'):
                    self.assertTrue(task[name])
                self.assertFalse(any(name in task for name in ('solution','expected_outputs','hidden_seed','test_labels')))


if __name__=='__main__': unittest.main()

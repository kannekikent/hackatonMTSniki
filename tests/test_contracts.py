import json
from pathlib import Path
import unittest
from contracts.types import (Status, Role, Check, GateReceipt, AgentOutcome,
                             can_transition, ready_preconditions, Task)
from scripts.check_scope import allowed

class ContractTests(unittest.TestCase):
    def test_happy_path(self):
        states = [Status.QUEUED, Status.ROUTING, Status.RUNNING, Status.VALIDATING,
                  Status.RUNNING, Status.VALIDATING, Status.READY, Status.ACCEPTED]
        self.assertTrue(all(can_transition(a,b) for a,b in zip(states,states[1:])))

    def test_illegal_ready(self):
        for s in [Status.QUEUED, Status.ROUTING, Status.RUNNING, Status.FAILED, Status.CANCELLED]:
            self.assertFalse(can_transition(s, Status.READY))

    def test_terminals(self):
        for s in [Status.ACCEPTED, Status.REJECTED, Status.FAILED, Status.CANCELLED]:
            self.assertFalse(any(can_transition(s, t) for t in Status))

    def test_gate_empty_and_failure(self):
        self.assertFalse(GateReceipt('r','h',()).passed)
        self.assertFalse(GateReceipt('r','h',(Check('x',True),Check('y',False))).passed)

    def test_ready_preconditions(self):
        receipt = GateReceipt('r','h',(Check('x',True),))
        out = AgentOutcome(True, Role.ANALYST,'r','reports/report.md')
        args = dict(commit_sha='commit',report_exists=True,code_changed=True,cancelled=False)
        self.assertTrue(ready_preconditions(out,receipt,'h',**args))
        self.assertFalse(ready_preconditions(out,receipt,'different',**args))
        for key in ('report_exists','code_changed','commit_sha'):
            self.assertFalse(ready_preconditions(out,receipt,'h',**(args|{key:False})))
        self.assertFalse(ready_preconditions(out,receipt,'h',**(args|{'cancelled':True})))
        self.assertFalse(ready_preconditions(AgentOutcome(True,Role.ANALYST,'wrong','report'),receipt,'h',**args))

    def test_scope(self):
        self.assertTrue(allowed('a','agent_core/x.py'))
        self.assertFalse(allowed('a','backend/x.py'))
        self.assertFalse(allowed('b','contracts/types.py'))
        self.assertTrue(allowed('b','frontend/x.ts'))
        self.assertTrue(allowed('c','benchmark/x.py'))
        self.assertFalse(allowed('coord','data_platform/x.py'))
        self.assertTrue(allowed('coord','contracts/types.py'))

    def test_example(self):
        example = json.loads((Path(__file__).parents[1]/'contracts/examples.json').read_text())
        task = Task(**example['task'])
        self.assertEqual(task.project_id,'ads-analytics')

if __name__ == '__main__':
    unittest.main()

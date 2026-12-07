"""Public final task contracts; no private cases, seeds, tests or answers."""
from pathlib import Path
from benchmark.safe_io import read_json

ROOT=Path(__file__).parents[1]

def catalog():
    value=read_json(ROOT,'benchmark/final_manifest.json')
    tasks=value['tasks']
    if value['version']!='c06-final-v1' or len(tasks)!=15:raise ValueError('final catalog')
    expected={f'final-{role}-{i:03}' for role in ('analytics','etl','ml') for i in range(1,6)}
    if {t['task_id'] for t in tasks}!=expected:raise ValueError('final task identities')
    for role in ('analytics','etl','ml'):
        group=[t for t in tasks if t['task_id'].startswith('final-'+role+'-')]
        if sorted(t['difficulty'] for t in group)!=['easy','easy','hard','medium','medium']:raise ValueError('difficulty mix')
    return value


def task_spec(task_id):
    for task in catalog()['tasks']:
        if task['task_id']==task_id:return task
    raise ValueError('unknown final task')

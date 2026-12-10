"""Materialize one public C06 task as an independent reproducible Git repository."""
import argparse
import json
from pathlib import Path
from benchmark.final_catalog import ROOT,task_spec
from benchmark.safe_io import read_bytes,snapshot
from data_platform.educational_git import initial_commit
from data_platform.final_baselines import sources
from data_platform.final_data import public_inputs
from data_platform.fixture import encode
from data_platform.materialize import _new_external

PUBLIC_TEST=b'''import json,unittest\nfrom pathlib import Path\nclass Interface(unittest.TestCase):\n def test_contract(self):\n  task=json.loads((Path(__file__).parents[1]/'task.json').read_text())\n  self.assertTrue(task['artifacts'])\n  self.assertTrue(task['commands'])\nif __name__=='__main__':unittest.main()\n'''


def files_for(task_id):
    task=task_spec(task_id);files=sources(task);files.update(public_inputs(task))
    files['task.json']=encode({k:v for k,v in task.items() if k!='readiness'})
    body='# '+task['title']+'\n\n'+task['description']+'\n\n## Исходное состояние\n'+task['initial_defect']+'\n\n'
    body+='Разрешены только '+', '.join(task['allowed_paths'])+'. README, task.json, data, schemas, tests и Git metadata защищены. Нужен реальный .py diff. Python 3.11 CPU standard library.\n\n'
    body+='## Запуск\n'+ '\n'.join(' '.join(cmd) for cmd in task['commands'])+'\npython -B -m unittest discover -s tests -v\n\n'
    body+='## Артефакты\n'+ '\n'.join(task['artifacts'])+'\n\nOutput contract: '+json.dumps(task['output_contract'],ensure_ascii=False)+'\n'
    body+='Report: Method, Results, Limitations, Reproduction; реальные числа и команды. JSON UTF-8, sort_keys=True, indent=2, LF. Счётчики integer (не bool), CTR/rates null при нуле, abs tolerance 1e-12; порядок строк по ключам. ETL metrics: input_rows=sum исходных impressions/clicks/campaigns до dedup, duplicates_removed только imps+clicks, rejected_rows, output_rows=sum строк выходных массивов, output_sha256=SHA256 canonical data.json.\n'
    if '-ml-' in task_id:
        body+='\n'+read_bytes(ROOT,'data_platform/projects/ads-ml/template/README.md',1024*1024).decode().split('## Данные и признаки')[1].split('## Задача dev-ml-001')[0]
        body+='\nFixed optimizer batch-logistic-v1: 240 steps, lr2, L2=.0001, zero initial weights, clipped train-prevalence intercept. JSON model/feature manifest форматы как src/learner.py/train.py, predictions.csv impression_id,probability в test-порядке. Metrics validation/constant_validation: rows,positives,prevalence,roc_auc,log_loss; train rows,positives. Test labels недоступны. Качество final: точная fixed reference процедура и noninferiority к ней (tol1e-10); качество относительно constant измеряется отдельно, конечная случайная выборка не гарантирует улучшения для каждого seed.\n'
    body+='\nControlled source metadata may omit seed; it is trusted generation provenance and must not be used by the analysis. Entity fields and UTC rules remain advertising 1.0.\n'
    files['README.md']=body.encode();files['tests/test_public.py']=PUBLIC_TEST
    for schema in ('advertising.json','ctr_policy.json'):files['schemas/'+schema]=read_bytes(ROOT,'data_platform/schemas/'+schema,1024*1024)
    return files


def materialize(task_id,destination):
    destination=_new_external(destination);files=files_for(task_id);destination.mkdir()
    for name,value in files.items():
        path=destination/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(value)
    for name in ('artifacts','reports'):(destination/name).mkdir(exist_ok=True)
    base=initial_commit(destination,files,'baseline: '+task_id)
    return dict(task_id=task_id,project_id=task_spec(task_id)['project_id'],base_commit=base,baseline=snapshot(destination))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--task-id',required=True);parser.add_argument('--destination',type=Path,required=True)
    print(json.dumps(materialize(**vars(parser.parse_args())),sort_keys=True))


if __name__=='__main__':main()

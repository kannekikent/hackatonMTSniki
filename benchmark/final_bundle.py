"""Verify a coordinator-owned private bundle before loading trusted evaluator code."""
import base64
import types
from pathlib import Path
from benchmark.safe_io import MAX_DATA,MAX_META,read_bytes,read_json,sha256,snapshot,parts,separate_roots
from benchmark.final_catalog import ROOT,task_spec


def commitment():return read_json(ROOT,'benchmark/final_commitment.json')


def verify_bundle(root,expected=None):
    root=Path(root).absolute();expected=commitment() if expected is None else expected
    current=snapshot(root)
    if current['sha256'] not in {expected['tree_sha256'],expected.get('coordinator_tree_sha256')}:raise ValueError('private bundle commitment mismatch')
    raw=read_bytes(root,'evaluator_core.py',MAX_META)
    if sha256(raw)!=current['files']['evaluator_core.py']:raise ValueError('private evaluator changed')
    index=read_json(root,'bundle.json')
    if index['version']!='c06-final-v1':raise ValueError('private bundle version')
    for name,digest in index['public_code_sha256'].items():
        if sha256(read_bytes(ROOT,name,MAX_DATA))!=digest:raise ValueError('public implementation differs from bundle calibration')
    from data_platform.fixture import encode
    from benchmark.final_catalog import catalog
    contracts=[{k:v for k,v in task.items() if k!='readiness'} for task in catalog()['tasks']]
    if sha256(encode(contracts))!=index['public_contracts_sha256']:raise ValueError('public task contracts changed')
    return root,index,current,raw


def load_bundle(root):
    root,index,current,raw=verify_bundle(root)
    module=types.ModuleType('c06_private_'+current['sha256'])
    # Authenticated coordinator evaluator only. Candidate paths are never compiled/imported.
    exec(compile(raw,'<verified C06 evaluator>','exec'),module.__dict__)
    return root,index,current,module


def decode_files(values):
    if not isinstance(values,dict):raise ValueError('file map')
    files={}
    for name,value in values.items():
        parts(name)
        if not isinstance(value,str):raise ValueError('base64 data string')
        raw=base64.b64decode(value,validate=True)
        if len(raw)>MAX_DATA:raise ValueError('private input size')
        files[name]=raw
    return files


def load_case(root,entry):
    raw=read_bytes(root,entry['path'],MAX_DATA)
    if sha256(raw)!=entry['sha256']:raise ValueError('private case changed')
    value=__import__('benchmark.safe_io',fromlist=['decode_json']).decode_json(raw)
    if value['case_id']!=entry['case_id'] or type(value['expected_exit_code']) is not int or value['expected_exit_code'] not in (0,2):
        raise ValueError('private case identity/exit')
    value['inputs']=decode_files(value['inputs']);value['preseed']=decode_files(value['preseed'])
    return value

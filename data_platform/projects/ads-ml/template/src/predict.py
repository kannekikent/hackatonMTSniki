"""Inference accepts features and safe JSON model, never heldout labels."""
import argparse
import csv
import json
from pathlib import Path
import importlib.util


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name+'.py'))
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', type=Path, required=True)
    parser.add_argument('--features', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); k, f = load('learner'), load('features')
    rows = k.read_features(args.features.read_bytes())
    model = json.loads(args.model.read_text(encoding='utf-8'))
    p = k.probabilities(f.prepare(rows), model)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('w', encoding='utf-8', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n'); writer.writerow(['impression_id', 'probability'])
        writer.writerows((row['impression_id'], repr(pred)) for row, pred in zip(rows, p))


if __name__ == '__main__': main()

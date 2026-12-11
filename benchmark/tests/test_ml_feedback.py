"""C07 regression: fixed public categories, unchanged acceptance, no private text."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from benchmark.ml_feedback import (PUBLIC_ML_LABELS, MLDiagnosticError, classify_artifacts,
                                   public_ml_feedback, verify_with_feedback)
from benchmark.ml_reference import verify as legacy_verify
from benchmark.ml_protocol import QUALITY
from benchmark.safe_io import decode_json
from data_platform.fixture import encode, make_fixture
from data_platform.ml_data import views
from benchmark.tests import test_ml_grader as fixtures

CANARY = 'PRIVATE_C07_CANARY_DO_NOT_FORWARD'


def changed(artifacts, name, mutate):
    values = dict(artifacts)
    value = decode_json(values[name]); mutate(value); values[name] = encode(value)
    return values


class FeedbackUnitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = views(make_fixture())
        cls.artifacts = fixtures.outputs(cls.files)

    def category(self, artifacts, expected):
        with self.assertRaises(MLDiagnosticError) as caught:
            verify_with_feedback(self.files, artifacts, False)
        self.assertEqual(caught.exception.category, expected)
        self.assertEqual(str(caught.exception), expected)
        self.assertNotIn(CANARY, str(caught.exception))
        return expected

    def test_vocabulary_mismatch_does_not_disclose_category_values(self):
        values = changed(self.artifacts, 'artifacts/model.json', lambda m:m['vocabulary']['publisher_category'].append(CANARY))
        self.category(values, 'ml_vocabulary_mismatch')

    def test_missing_unknown_reserved_token_semantics(self):
        for mutate in (lambda m:m['vocabulary']['publisher_category'].remove('__UNKNOWN__'),
                       lambda m:m['vocabulary']['publisher_category'].append(''),
                       lambda m:m['vocabulary']['publisher_category'].append(None),
                       lambda m:m['vocabulary']['publisher_category'].append('__MISSING__')):
            with self.subTest(mutate=mutate):
                self.category(changed(self.artifacts, 'artifacts/model.json', mutate), 'ml_missing_unknown_semantics')

    def test_model_weights_and_fixed_optimizer_mismatch(self):
        for mutate in (lambda m:m['weights'].__setitem__(0, 123.456), lambda m:m.update(intercept=True),
                       lambda m:m['config'].update(steps=1), lambda m:m['weights'].append(0)):
            with self.subTest(mutate=mutate):
                self.category(changed(self.artifacts, 'artifacts/model.json', mutate), 'ml_model_weights_mismatch')

    def test_model_manifest_consistency_and_forbidden_features(self):
        values = changed(self.artifacts, 'artifacts/feature_manifest.json', lambda m:m.update(fit_rows=True))
        self.category(values, 'ml_model_manifest_consistency')
        values = changed(self.artifacts, 'artifacts/model.json', lambda m:m['features'].append('clicked_24h'))
        self.category(values, 'ml_model_manifest_consistency')
        self.category(dict(self.artifacts, **{'artifacts/feature_manifest.json':b'{'}), 'ml_model_manifest_consistency')

    def test_preprocessing_provenance(self):
        for mutate in (lambda m:m.update(preprocessor_fit_rows=999),lambda m:m.update(fit_ids_sha256=CANARY),
                       lambda m:m.update(train_prevalence=True)):
            with self.subTest(mutate=mutate):
                self.category(changed(self.artifacts, 'artifacts/model.json', mutate), 'ml_preprocessing_provenance')

    def test_prediction_consistency_coverage_values_and_format(self):
        original=self.artifacts['artifacts/predictions.csv']
        for raw in (b'impression_id,probability\n'+CANARY.encode()+b',0.2\n',
                    original.replace(b'probability',b'wrong_header'),b'impression_id,probability\n'):
            self.category(dict(self.artifacts, **{'artifacts/predictions.csv':raw}), 'ml_prediction_consistency')

    def test_metrics_mismatch_malformed_nonfinite_and_types(self):
        values=changed(self.artifacts, 'reports/metrics.json',lambda m:m['validation'].update(rows=True))
        self.category(values,'ml_metrics_mismatch')
        for raw in (b'{',b'{"private":"'+CANARY.encode()+b'","x":NaN}',b'{"x":1,"x":2}'):
            self.category(dict(self.artifacts, **{'reports/metrics.json':raw}),'ml_metrics_mismatch')

    def test_success_and_tolerances_are_identical_to_legacy(self):
        expected=legacy_verify(self.files,self.artifacts,False)
        with patch('benchmark.ml_feedback.classify_artifacts',side_effect=AssertionError('diagnostics must not run on success')):
            self.assertEqual(verify_with_feedback(self.files,self.artifacts,False),expected)
        for factor in (.5,2):
            value=changed(self.artifacts,'artifacts/model.json',lambda m:m['weights'].__setitem__(0,m['weights'][0]+factor*QUALITY['state_tolerance']))
            def passes(fn):
                try:fn(self.files,value,False)
                except ValueError:return False
                return True
            self.assertEqual(passes(legacy_verify),passes(verify_with_feedback))
            self.assertEqual(passes(legacy_verify),factor<1)

    def test_quality_only_or_trusted_calculation_failure_is_not_guessed(self):
        with patch.dict(QUALITY, {'min_auc':2.0}):
            with self.assertRaises(ValueError) as caught:
                verify_with_feedback(self.files,self.artifacts,True)
            self.assertNotIsInstance(caught.exception,MLDiagnosticError)
            self.assertEqual(str(caught.exception),'quality below fixed constant comparison')
        with patch('benchmark.ml_feedback.reference',side_effect=ValueError(CANARY)):
            with self.assertRaises(ValueError) as caught:
                verify_with_feedback(self.files,dict(self.artifacts, **{'reports/metrics.json':b'{'}),False)
            self.assertNotIn(CANARY,str(caught.exception))

    def test_public_allowlist_is_exact_and_never_relays_raw_text(self):
        self.assertEqual(len(PUBLIC_ML_LABELS),8)
        for code,label in PUBLIC_ML_LABELS.items():
            check=dict(name=code,passed=False,detail=CANARY,other=CANARY)
            self.assertEqual(public_ml_feedback(check),dict(name=code,passed=False,detail=label))
            self.assertEqual(public_ml_feedback(dict(name='legacy_name',passed=False,detail=code)),dict(name=code,passed=False,detail=label))
            self.assertNotIn(CANARY,json.dumps(public_ml_feedback(check)))
        for check in ({},None,[],{'name':CANARY,'passed':False,'detail':CANARY},
                      {'name':'ml_metrics_mismatch','passed':True},
                      {'name':'ml_metrics_mismatch','passed':0},
                      {'name':'unknown','passed':False,'detail':'ml_metrics_mismatch '+CANARY}):
            self.assertIsNone(public_ml_feedback(check))
        with self.assertRaises(ValueError):MLDiagnosticError(CANARY)

    def test_c05_authority_and_c06_commitment_are_unchanged(self):
        import hashlib
        root=Path(__file__).parents[2]
        expected={'benchmark/ml_reference.py': '4f27b129dacbc1299ea2d129a39acce01eb409e509171f8d5ec97f65656f2ff4', 'benchmark/ml_protocol.py': 'ac2172c847a11863104a559d507e3ce9f68a95f52e9629c65f1652d063f10584', 'benchmark/grader.py': '3cc5e497a7db7917dd9403162807736ac98ddfa89dd454d68666038bf53280e1', 'data_platform/ml_training.py': '11261c2a347381c4423a70b50070be03cb0344910b11fc4cdf15896133842947', 'data_platform/projects/ads-ml/template/src/learner.py': 'ca1081c1c3093216a8a741e7d7c446c99fe9cbed445df22ca06ef0fb49b207b6', 'benchmark/final_commitment.json': 'd5decb2ff491776739a8740ad0b26e121707e5330f6f80caf79824ee70641ff5'}
        for name,digest in expected.items():
            with self.subTest(path=name):
                self.assertEqual(hashlib.sha256((root/name).read_bytes()).hexdigest(),digest)

    def test_fixed_feedback_fits_existing_gateport_contract(self):
        from dataclasses import asdict
        from contracts.types import Check, GateReceipt
        for code in PUBLIC_ML_LABELS:
            feedback=public_ml_feedback(dict(name=code,passed=False,detail=CANARY))
            receipt=GateReceipt('receipt','a'*64,(Check(**feedback),))
            raw=json.dumps(asdict(receipt))
            self.assertNotIn(CANARY,raw)
            self.assertEqual(receipt.checks[0].name,code)
            self.assertFalse(receipt.checks[0].passed)

    def test_ambiguous_weights_do_not_claim_source_level_missing_bug(self):
        value=changed(self.artifacts,'artifacts/model.json',lambda m:m['weights'].__setitem__(0,1.0))
        self.assertEqual(classify_artifacts(self.files,value),'ml_model_weights_mismatch')


class FeedbackGraderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Reuse accepted C05 data-only fixture construction, not its TestCase methods.
        fixtures.MlGraderTests.setUpClass.__func__(cls)
    @classmethod
    def tearDownClass(cls):fixtures.MlGraderTests.tearDownClass.__func__(cls)
    def setUp(self):fixtures.MlGraderTests.setUp(self)
    def result(self):return fixtures.grade('dev-ml-001',self.c,self.e)
    def mutate(self,root,name,fn):fixtures.MlGraderTests.change_json(self,root,name,fn)

    def test_early_primary_failure_has_targeted_fixed_eighth_check(self):
        self.mutate(self.c,'artifacts/model.json',lambda m:m['vocabulary']['publisher_category'].append(CANARY))
        result=self.result();self.assertFalse(result['passed'])
        self.assertEqual(len(result['checks']),8)
        self.assertTrue(all(c['passed'] for c in result['checks'][:7]))
        failed=result['checks'][-1]
        self.assertEqual(failed,dict(name='ml_vocabulary_mismatch',passed=False,detail='ml_vocabulary_mismatch'))
        self.assertNotIn(CANARY,json.dumps(result))
        self.assertEqual(public_ml_feedback(failed)['detail'],'vocabulary mismatch')

    def test_valid_fixture_preserves_all_77_checks(self):
        result=self.result();self.assertTrue(result['passed'],result)
        self.assertEqual(len(result['checks']),77)
        self.assertEqual(result['metrics']['execution_verified'],0)
        self.assertEqual(result['metrics']['fixture_mode'],1)

    def test_invalid_execution_evidence_including_legacy_names_is_allowlisted(self):
        self.mutate(self.e,'execution.json',lambda r:r.update(candidate_sha256=CANARY))
        result=self.result();self.assertFalse(result['passed'])
        failed=result['checks'][-1]
        self.assertEqual(failed['name'],'ml_execution_binding')
        self.assertEqual(failed['detail'],'ml_invalid_execution_evidence')
        self.assertEqual(public_ml_feedback(failed),dict(name='ml_invalid_execution_evidence',passed=False,detail='invalid execution evidence'))
        self.assertNotIn(CANARY,json.dumps(result))

    def test_missing_artifact_read_has_safe_category_and_never_imports_source(self):
        (self.c/'artifacts/model.json').unlink()
        failed=self.result()['checks'][-1]
        self.assertEqual(failed['name'],'ml_model_manifest_consistency')
        self.assertIn(failed['detail'],PUBLIC_ML_LABELS)

    def test_missing_or_malformed_receipt_does_not_leak_json_content(self):
        (self.e/'execution.json').write_bytes(b'{"private":"'+CANARY.encode()+b'",')
        result=self.result();self.assertFalse(result['passed'])
        self.assertEqual(public_ml_feedback(result['checks'][-1])['name'],'ml_invalid_execution_evidence')
        self.assertNotIn(CANARY,json.dumps(result))


if __name__=='__main__':unittest.main()

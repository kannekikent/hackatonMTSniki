"""Public diagnostic categories, without grader details or expected values."""

HINTS = {
    "trusted_verification": "Inspect candidate changes, required artifacts and real sandbox exit codes. Rerun public tests and the CLI.",
    "source_changed": "Implement the requested behavior in existing Python source before regenerating artifacts.",
    "artifacts": "Regenerate both reports/metrics.json and reports/report.md using the public CLI.",
    "metrics_schema": "Compare field names and counter types to the public project README and schema.",
    "report": "Include Method, Results, Limitations and Reproduction using observed results.",
    "execution": "Inspect sandbox stderr and exit codes and fix the program interface or runtime error.",
}

# These names and labels are the fixed public C07 GateReceipt categories. Rebuild
# them here from an exact allowlist; never forward a receipt's free-form detail.
PUBLIC_ML_DIAGNOSTICS = {
    "ml_vocabulary_mismatch": ("vocabulary mismatch", "Inspect the public train-only vocabulary rules and regenerate the model."),
    "ml_missing_unknown_semantics": ("missing/unknown semantics", "Check the public missing and unknown feature handling rules."),
    "ml_model_weights_mismatch": ("model weights mismatch", "Check the documented optimizer, weights and intercept computation."),
    "ml_model_manifest_consistency": ("model/manifest consistency", "Reconcile the public model and feature manifest fields."),
    "ml_preprocessing_provenance": ("preprocessing provenance", "Check train-only fit IDs, row counts and preprocessing scope."),
    "ml_prediction_consistency": ("prediction consistency", "Check prediction coverage, order and finite probabilities."),
    "ml_metrics_mismatch": ("metrics mismatch", "Recompute public validation metrics from the generated predictions."),
    "ml_invalid_execution_evidence": ("invalid execution evidence", "Regenerate the public artifacts through the allowed train and predict commands."),
}


def repair_feedback(receipt) -> dict:
    hints = []
    public_diagnostics = []
    for check in receipt.checks:
        if not check.passed:
            category = PUBLIC_ML_DIAGNOSTICS.get(check.name)
            if category is not None and not any(item["code"] == check.name for item in public_diagnostics):
                public_diagnostics.append({"code": check.name, "label": category[0]})
            hint = (category[1] if category is not None else HINTS.get(
                check.name, "Inspect public requirements and rerun your own code and public tests."))
            if hint not in hints:
                hints.append(hint)
    return {"failed_checks": sum(not check.passed for check in receipt.checks),
            "public_diagnostics": public_diagnostics[:6], "actions": hints[:6]}

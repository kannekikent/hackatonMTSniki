"""Public diagnostic categories, without grader details or expected values."""

HINTS = {
    "trusted_verification": "Inspect candidate changes, required artifacts and real sandbox exit codes. Rerun public tests and the CLI.",
    "source_changed": "Implement the requested behavior in existing Python source before regenerating artifacts.",
    "artifacts": "Regenerate both reports/metrics.json and reports/report.md using the public CLI.",
    "metrics_schema": "Compare field names and counter types to the public project README and schema.",
    "report": "Include Method, Results, Limitations and Reproduction using observed results.",
    "execution": "Inspect sandbox stderr and exit codes and fix the program interface or runtime error.",
}


def repair_feedback(receipt) -> dict:
    hints = []
    for check in receipt.checks:
        if not check.passed:
            hint = HINTS.get(check.name, "Inspect public requirements and rerun your own code and public tests.")
            if hint not in hints:
                hints.append(hint)
    return {"failed_checks": sum(not check.passed for check in receipt.checks),
            "actions": hints[:6]}

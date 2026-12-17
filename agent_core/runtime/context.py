"""Rebuild a bounded model history from trusted runtime state, never model claims."""
import hashlib
import json


def context_bytes(messages, functions):
    return len(json.dumps({"messages": messages, "functions": functions}, ensure_ascii=False,
                          allow_nan=False).encode("utf-8"))


def compact(messages, functions, workflow, task, plan, phase, feedback, budget, limit):
    size = context_bytes(messages, functions)
    if size <= limit - 4096:
        return messages, None
    groups = {"old_history": size, "requirements": 0, "sources": 0, "diagnostic": 0}
    if isinstance(feedback, str):
        try:
            feedback = json.loads(feedback)
        except ValueError:
            feedback = {"error": "runtime_error"}
    if isinstance(feedback, dict):
        feedback = {k: v for k, v in feedback.items() if k not in
                    ("current_source", "public_test_context", "public_requirements")}
    preserved = [messages[0], {"role": "user", "content": json.dumps({
        "original_task_title": task.title, "original_task": task.description,
        "runtime_context_reset": True,
        "public_acceptance": task.acceptance, "project_id": task.project_id,
        "implementation_plan": plan, "phase": phase,
        "runtime_prerequisites": workflow.feedback(),
        "successful_public_commands": sorted(workflow.executed),
        "verified_public_artifact_reads": sorted(workflow.artifacts),
        "remaining_model_calls": max(0, budget.max_calls - budget.attempts),
        "last_relevant_diagnostic": feedback,
    }, ensure_ascii=False)}]
    groups["diagnostic"] = len(preserved[1]["content"].encode("utf-8"))
    for path in workflow.required:
        if path not in workflow.reads.files or not workflow.reads.complete(path):
            continue
        raw = bytes(workflow.reads.files[path].raw)
        if path.startswith("src/"):
            continue
        text = raw.decode("utf-8")
        entry = {"public_path": path, "sha256": hashlib.sha256(raw).hexdigest(),
                 "verified_complete_read": True, "content": text[:6500]}
        item = {"role": "user", "content": json.dumps(entry, ensure_ascii=False)}
        if context_bytes([*preserved, item], functions) <= limit - 4096:
            preserved.append(item)
            groups["requirements"] += len(item["content"].encode("utf-8"))
    paths = list(workflow.source_paths)
    if getattr(workflow, "last_changed_path", None) in paths:
        paths.remove(workflow.last_changed_path)
        paths.insert(0, workflow.last_changed_path)
    for path in paths:
        source = workflow.reads.files.get(path)
        if not source or not source.complete:
            continue
        raw = bytes(source.raw)
        entry = {"current_source_path": path, "sha256": hashlib.sha256(raw).hexdigest(),
                 "verified_complete_read": True, "content": raw.decode("utf-8")}
        item = {"role": "user", "content": json.dumps(entry, ensure_ascii=False)}
        if context_bytes([*preserved, item], functions) <= limit - 4096:
            preserved.append(item)
            groups["sources"] += len(item["content"].encode("utf-8"))
        else:
            preserved.append({"role": "user", "content": json.dumps({
                "current_source_path": path, "sha256": entry["sha256"],
                "notice": "Read the current source through read_file before editing; complete content does not fit this request."})})
    for path in workflow.samples:
        sample = workflow.reads.sampled_content.get(path)
        if sample is None:
            continue
        item = {"role": "user", "content": json.dumps({
            "public_input_sample_path": path, "sample": sample,
            "verified_bounded_sample": True}, ensure_ascii=False)}
        if context_bytes([*preserved, item], functions) <= limit - 4096:
            preserved.append(item)
            groups["requirements"] += len(item["content"].encode("utf-8"))
    if context_bytes(preserved, functions) > limit:
        raise ValueError("context_limit_exceeded")
    return preserved, {"context_bytes": context_bytes(preserved, functions), "categories": groups,
                       "history_reset": True}

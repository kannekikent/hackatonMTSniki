"""Opt-in, serial live checks. Run with --help for options."""

import argparse
import ast
import json
import logging
import os
from time import perf_counter

from .gigachat_loop import SpikeError, run


def request(operation):
    from gigachat import exceptions
    from httpx import HTTPError, TimeoutException

    try:
        return operation()
    except (TimeoutException, TimeoutError):
        raise SpikeError("timeout") from None
    except exceptions.ResponseError as error:
        status = error.status_code
        reason = {401: "authentication_failed", 403: "access_denied",
                  429: "rate_limited"}.get(status, "api_error")
        raise SpikeError(f"{reason} ({status})") from None
    except HTTPError:
        raise SpikeError("transport_or_tls_error") from None


def emit(event):
    print(json.dumps(event, ensure_ascii=False), flush=True)


def diagnose(stage, content, secrets):
    if not isinstance(content, str):
        emit({"event": "model_output", "stage": stage, "content_type": type(content).__name__})
        return
    for secret in secrets:
        if isinstance(secret, str) and secret:
            content = content.replace(secret, "[REDACTED]")
    emit({"event": "model_output", "stage": stage, "content": content[:2000]})


def checked(name, operation):
    started = perf_counter()
    try:
        result = request(operation)
    except SpikeError:
        emit({"event": name, "ok": False, "seconds": round(perf_counter() - started, 3)})
        raise
    emit({"event": name, "ok": True, "seconds": round(perf_counter() - started, 3)})
    return result


def parse_json_object(message, error_code):
    if not isinstance(message, str) or not message.strip():
        raise SpikeError(f"{error_code}: empty_response")
    text = message.strip()
    lines = text.splitlines()
    if len(lines) >= 2 and lines[0].lower() in ("```json", "```"):
        lines = lines[1:]
        if lines[-1] == "```":
            lines = lines[:-1]
        text = "\n".join(lines)
    try:
        payload = json.loads(text)
    except ValueError:
        raise SpikeError(f"{error_code}: malformed_json") from None
    if not isinstance(payload, dict):
        raise SpikeError(f"{error_code}: expected_object")
    return payload


def verify_script(message):
    payload = parse_json_object(message, "invalid_script_json")
    if payload.get("marker") != "A01_OK":
        raise SpikeError("invalid_script_json: incorrect_marker")
    script = payload.get("script")
    if not isinstance(script, str) or not script.strip():
        raise SpikeError("invalid_script_json: missing_script")
    try:
        tree = ast.parse(script)
    except (ValueError, SyntaxError):
        raise SpikeError("invalid_script_json: invalid_python_syntax") from None
    if not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
               for node in ast.walk(tree)):
        raise SpikeError("invalid_script_json: missing_python_function")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-freemium", action="store_true")
    parser.add_argument("--model", help="Model ID confirmed free in your account.")
    parser.add_argument("--ca-bundle", help="Trusted PEM CA bundle path.")
    parser.add_argument("--diagnostics", action="store_true",
                        help="Show model text with known credentials and OAuth token redacted.")
    args = parser.parse_args()
    if not args.confirm_freemium:
        parser.error("Verify Freemium, disable paid usage and pass --confirm-freemium.")
    credentials = os.environ.get("GIGACHAT_CREDENTIALS")
    if not credentials:
        emit({"error": "missing_GIGACHAT_CREDENTIALS", "requests": 0})
        return 2

    logging.disable(logging.CRITICAL)
    try:
        from gigachat import GigaChat

        with GigaChat(
            credentials=credentials, scope="GIGACHAT_API_PERS",
            verify_ssl_certs=True, ca_bundle_file=args.ca_bundle, timeout=20,
            base_url="https://gigachat.devices.sberbank.ru/api/v1",
            auth_url="https://ngw.devices.sberbank.ru:9443/api/v2/oauth",
            max_retries=0,
        ) as client:
            token = checked("oauth", client.get_token)
            secrets = (credentials, getattr(token, "access_token", None),
                       os.environ.get("GIGACHAT_ACCESS_TOKEN"))
            models = checked("models", client.get_models)
            available = [model.id_ for model in models.data]
            emit({"models": available})
            if args.model is None:
                return 0
            if args.model not in available:
                raise SpikeError("model_not_listed")

            def chat(payload):
                return request(lambda: client.chat({**payload, "model": args.model}))

            message = checked("text_script_json", lambda: chat({
                "messages": [
                    {"role": "system", "content":
                     'Return one valid JSON object only. Use exactly the keys '
                     '"marker" and "script". The marker must be "A01_OK". '
                     'The script must be a JSON string containing a single-line '
                     'Python function definition. Do not use code fences, newline '
                     'escapes or explanations.'},
                    {"role": "user", "content":
                     'Write count_missing(values) as a single-line Python '
                     'function with its return statement on the same line. '
                     'It must return the number of None elements in values.'},
                ],
                "temperature": 0,
            })).choices[0].message.content
            if args.diagnostics:
                diagnose("script", message, secrets)
            script_ok = True
            try:
                verify_script(message)
            except SpikeError as error:
                script_ok = False
                emit({"event": "script_validation", "ok": False, "error": str(error)})
            else:
                emit({"event": "validated_text_script_json"})
            answer = run(
                "Call count_missing with values [10,-1,3,-1,7]. After seeing "
                'the result, return only JSON with integer key "missing".',
                chat, emit, max_calls=2, require_tool=True,
            )
            if args.diagnostics:
                diagnose("continuation", answer, secrets)
            continuation = parse_json_object(answer, "invalid_continuation")
            if continuation != {"missing": 2}:
                raise SpikeError("unexpected_continuation")
            emit({"event": "validated_continuation", "missing": 2})
            return 0 if script_ok else 1
    except SpikeError as error:
        emit({"error": str(error)})
        return 1
    except ImportError:
        emit({"error": "sdk_installation_required"})
        return 1
    except Exception:
        emit({"error": "unexpected_sdk_or_configuration_error"})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

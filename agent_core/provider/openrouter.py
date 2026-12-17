"""OpenRouter wire adapter. Internal runtime function results remain provider-neutral.

No GigaChat state IDs cross this boundary. Only explicitly named :free models
with live zero-price metadata are permitted; there is no model fallback.
"""
import json
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace

import httpx

from contracts.types import ToolCall
from agent_core.runtime.budget import AgentError


def zero_price(pricing):
    try:
        return all(Decimal(str(pricing[k])) == 0 for k in ('prompt', 'completion')) and all(
            Decimal(str(pricing.get(k, 0))) == 0 for k in ('request', 'image', 'web_search', 'internal_reasoning'))
    except (KeyError, TypeError, InvalidOperation):
        return False


def payload_from_runtime(payload):
    result = {k: payload[k] for k in ('model', 'temperature', 'max_tokens')}
    if not result['model'].endswith(':free'):
        raise AgentError('invalid_provider_configuration')
    messages = []
    pending = None
    for source in payload['messages']:
        if 'functions_state_id' in source or 'function_call' in source:
            raise AgentError('invalid_model_request')
        role = source.get('role')
        if role == 'function':
            if pending is None or source.get('name') != pending['function']['name']:
                raise AgentError('invalid_model_request')
            messages.append({'role': 'tool', 'tool_call_id': pending['id'], 'content': source['content']})
            pending = None
            continue
        if pending is not None or role not in ('system', 'user', 'assistant'):
            raise AgentError('invalid_model_request')
        item = {k: source[k] for k in ('role', 'content', 'tool_calls', 'reasoning_details') if k in source}
        calls = item.get('tool_calls')
        if calls:
            if role != 'assistant' or len(calls) != 1:
                raise AgentError('invalid_model_request')
            pending = calls[0]
        messages.append(item)
    if pending is not None:
        raise AgentError('invalid_model_request')
    result['messages'] = messages
    functions = payload.get('functions', [])
    if functions:
        result['tools'] = [{'type': 'function', 'function': {
            k: f[k] for k in ('name', 'description', 'parameters') if k in f}} for f in functions]
        choice = payload.get('function_call', 'auto')
        result['tool_choice'] = ({'type': 'function', 'function': choice}
                                 if isinstance(choice, dict) else choice)
    result['provider'] = {'require_parameters': True, 'allow_fallbacks': False,
                          'max_price': {'prompt': 0, 'completion': 0, 'request': 0}}
    return result


class OpenRouterTransport:
    def __init__(self, settings):
        self.settings = settings
        self.client = httpx.Client(base_url=settings.base_url.rstrip('/'), verify=True,
                                  follow_redirects=False, trust_env=False,
                                  headers={'Authorization': 'Bearer ' + settings.credentials})
        self.verified = set()

    def metadata(self, path, budget, cancelled):
        response = self.client.get(path, timeout=min(self.settings.request_timeout_s, budget.check(cancelled)))
        response.raise_for_status()
        return response.json()

    def request(self, payload, timeout_s, budget, cancelled):
        model = payload['model']
        if not model.endswith(':free'):
            raise AgentError('invalid_provider_configuration')
        if model not in self.verified:
            catalog = self.metadata('/models', budget, cancelled)
            item = next((m for m in catalog.get('data', []) if m.get('id') == model), None)
            if item is None or not zero_price(item.get('pricing')):
                raise AgentError('access_denied')
            endpoints = self.metadata('/models/' + model + '/endpoints', budget, cancelled)
            if not any(zero_price(e.get('pricing')) and all(
                    k in e.get('supported_parameters', []) for k in ('tools', 'tool_choice'))
                    for e in endpoints.get('data', {}).get('endpoints', [])):
                raise AgentError('access_denied')
            self.verified.add(model)
        account = self.metadata('/key', budget, cancelled).get('data', {})
        remaining = account.get('free_model_daily_requests', {}).get('remaining')
        if type(remaining) in (int, float) and remaining <= 0:
            raise AgentError('rate_limited')
        response = self.client.post('/chat/completions', json=payload,
                                    timeout=min(timeout_s, budget.check(cancelled)))
        response.raise_for_status()
        body = response.json()
        if 'error' in body:
            raise AgentError('api_error')
        usage = body.get('usage') or {}
        cost = usage.get('cost')
        if cost is not None:
            try:
                if Decimal(str(cost)) != 0:
                    raise AgentError('access_denied')
            except InvalidOperation:
                raise AgentError('invalid_model_response') from None
        return SimpleNamespace(body=body, usage=SimpleNamespace(**usage))

    def close(self):
        self.client.close()


def decode(response, sanitize, max_output_chars):
    try:
        choices = response.body['choices']
        if len(choices) != 1:
            raise AgentError('invalid_model_response')
        choice = choices[0]
        if choice['finish_reason'] in ('length', 'content_filter'):
            raise AgentError('model_refused_or_truncated')
        if choice['finish_reason'] not in ('stop', 'tool_calls'):
            raise AgentError('invalid_model_response')
        source = choice['message']
        if source.get('role') != 'assistant' or any(k in source for k in ('function_call', 'functions_state_id')):
            raise AgentError('invalid_model_response')
        message = {k: source[k] for k in ('role', 'content', 'tool_calls', 'reasoning_details') if k in source}
        encoded = json.dumps(sanitize(message), ensure_ascii=False, allow_nan=False)
        if len(encoded) > max_output_chars:
            raise AgentError('model_output_limit_exceeded')
        message = json.loads(encoded)
        calls = message.get('tool_calls')
        if calls:
            if choice['finish_reason'] != 'tool_calls' or len(calls) != 1:
                raise AgentError('invalid_model_response')
            call = calls[0]
            if call['type'] != 'function' or not isinstance(call['id'], str) or not call['id']:
                raise AgentError('invalid_model_response')
            function = call['function']
            if not isinstance(function['name'], str) or not function['name']:
                raise AgentError('invalid_tool_arguments')
            if not isinstance(function['arguments'], str):
                raise AgentError('invalid_tool_arguments')
            try:
                args = json.loads(function['arguments'], parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
            except (TypeError, ValueError):
                raise AgentError('invalid_tool_arguments') from None
            if not isinstance(args, dict):
                raise AgentError('invalid_tool_arguments')
            return message, ToolCall(function['name'], args)
        if choice['finish_reason'] == 'tool_calls':
            raise AgentError('invalid_model_response')
        if not isinstance(message.get('content'), str) or not message['content'].strip():
            raise AgentError('empty_model_response')
        return message, None
    except AgentError:
        raise
    except Exception:
        raise AgentError('invalid_model_response') from None

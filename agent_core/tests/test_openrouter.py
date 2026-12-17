import json
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.provider.openrouter import OpenRouterTransport, decode, payload_from_runtime
from agent_core.runtime.budget import AgentError, RunBudget
from agent_core.tests.runtime_support import Clock


MODEL = 'offline/any-free-model:free'
FUNCTIONS = [{'name': 'read_file', 'description': 'Read', 'parameters': {'type': 'object'},
              'few_shot_examples': [{'request': 'example'}]}]
CALL = {'id': 'native-17', 'type': 'function', 'function': {
    'name': 'read_file', 'arguments': '{"path":"README.md"}'}}


def settings(**overrides):
    return replace(GatewaySettings('offline-openrouter-secret', MODEL, provider='openrouter',
                   base_url='https://openrouter.ai/api/v1', max_retries=0), **overrides)


def response(message=None, finish='stop', usage=None):
    return SimpleNamespace(body={'choices': [{'finish_reason': finish, 'message':
        message or {'role': 'assistant', 'content': 'done'}}]},
        usage=SimpleNamespace(**(usage or {})))


class OpenRouterTests(unittest.TestCase):
    def test_native_roundtrip_and_forced_choice(self):
        gateway = ModelGateway(settings())
        native = response({'role': 'assistant', 'content': None, 'tool_calls': [CALL]}, 'tool_calls')
        with patch.object(gateway, '_sdk_request', return_value=native):
            reply = gateway.complete([], FUNCTIONS, role=None, budget=RunBudget(1, 5), emit=lambda e: None,
                                     cancelled=lambda: False, function_name='read_file')
        self.assertEqual(reply.call.args, {'path': 'README.md'})
        with patch.object(gateway, '_sdk_request', return_value=response()) as request:
            gateway.complete([reply.message, {'role': 'function', 'name': 'read_file', 'content': '{"ok":true}'}],
                             FUNCTIONS, role=None, budget=RunBudget(1, 5), emit=lambda e: None,
                             cancelled=lambda: False, function_name='read_file')
        payload = request.call_args.args[0]
        self.assertEqual(payload['messages'][1], {'role': 'tool', 'tool_call_id': 'native-17', 'content': '{"ok":true}'})
        self.assertEqual(payload['tool_choice'], {'type': 'function', 'function': {'name': 'read_file'}})
        self.assertNotIn('few_shot_examples', payload['tools'][0]['function'])
        self.assertNotIn('functions', payload)
        self.assertNotIn('function_call', payload)
        self.assertFalse(payload['provider']['allow_fallbacks'])
        self.assertEqual(payload['provider']['max_price']['prompt'], 0)

    def test_none_auto_and_compacted_history(self):
        for choice in ('none', 'auto'):
            payload = payload_from_runtime({'model': MODEL, 'temperature': 0, 'max_tokens': 10,
                'messages': [{'role': 'user', 'content': 'trusted rebuilt history'}],
                'functions': FUNCTIONS, 'function_call': choice})
            self.assertEqual(payload['tool_choice'], choice)
            self.assertEqual(len(payload['messages']), 1)

    def test_orphans_and_gigachat_state_fail_closed(self):
        for messages in ([{'role': 'function', 'name': 'read_file', 'content': 'x'}],
                         [{'role': 'assistant', 'tool_calls': [CALL]}],
                         [{'role': 'assistant', 'functions_state_id': 's', 'content': ''}],
                         [{'role': 'assistant', 'function_call': {'name': 'x'}}]):
            with self.subTest(messages=messages), self.assertRaises(AgentError):
                payload_from_runtime({'model': MODEL, 'temperature': 0, 'max_tokens': 10, 'messages': messages})

    def test_multiple_calls_bad_json_truncation_and_state_rejected(self):
        for message, finish in (({'role': 'assistant', 'tool_calls': [CALL, CALL]}, 'tool_calls'),
             ({'role': 'assistant', 'tool_calls': [{**CALL, 'function': {'name': 'read_file', 'arguments': '[]'}}]}, 'tool_calls'),
             ({'role': 'assistant', 'tool_calls': [{**CALL, 'function': {'name': 'read_file', 'arguments': '{"v":NaN}'}}]}, 'tool_calls'),
             ({'role': 'assistant', 'content': 'x'}, 'length'),
             ({'role': 'assistant', 'content': 'x', 'functions_state_id': 's'}, 'stop')):
            with self.subTest(message=message), self.assertRaises(AgentError):
                decode(response(message, finish), lambda v: v, 16384)

    def test_configuration_rejects_paid_model_and_other_host(self):
        for changes in ({'model': 'offline/paid'}, {'base_url': 'https://other.invalid/api/v1'},
                        {'base_url': 'https://openrouter.ai/api/v1?x=y'}):
            with self.subTest(changes=changes), self.assertRaises(AgentError):
                settings(**changes)

    def test_transport_verifies_catalog_endpoint_quota_and_zero_cost(self):
        seen = []
        def handler(request):
            seen.append(request)
            path = request.url.path
            if path.endswith('/models'):
                body = {'data': [{'id': MODEL, 'pricing': {'prompt': '0', 'completion': '0'}}]}
            elif path.endswith('/endpoints'):
                body = {'data': {'endpoints': [{'pricing': {'prompt': '0', 'completion': '0'},
                         'supported_parameters': ['tools', 'tool_choice']}]}}
            elif path.endswith('/key'):
                body = {'data': {'free_model_daily_requests': {'remaining': 3}}}
            else:
                body = {'choices': [{'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': 'ok'}}],
                        'usage': {'prompt_tokens': 7, 'completion_tokens': 2, 'total_tokens': 9, 'cost': 0}}
            return httpx.Response(200, json=body)
        transport = OpenRouterTransport(settings())
        transport.client.close()
        transport.client = httpx.Client(base_url=settings().base_url, transport=httpx.MockTransport(handler))
        gateway = ModelGateway(settings())
        gateway._openrouter = transport
        events = []
        try:
            reply = gateway.complete([{'role': 'user', 'content': 'x'}], [], role=None,
                                     budget=RunBudget(1, 5), emit=events.append, cancelled=lambda: False)
            self.assertEqual(reply.text, 'ok')
            self.assertEqual(events[-1].data['total_tokens'], 9)
            self.assertEqual(len(seen), 4)
        finally:
            gateway.close()

    def test_paid_metadata_blocks_before_post(self):
        transport = OpenRouterTransport(settings())
        transport.client.close()
        seen = []
        def handler(request):
            seen.append(request.method)
            return httpx.Response(200, json={'data': [{'id': MODEL, 'pricing': {'prompt': '1', 'completion': '0'}}]})
        transport.client = httpx.Client(base_url=settings().base_url, transport=httpx.MockTransport(handler))
        try:
            with self.assertRaisesRegex(AgentError, 'access_denied'):
                transport.request({'model': MODEL}, 5, RunBudget(1, 5), lambda: False)
            self.assertEqual(seen, ['GET'])
        finally:
            transport.close()

    def test_http_errors_and_retry_after(self):
        for status, code in ((401, 'authentication_failed'), (402, 'api_error'),
                             (403, 'access_denied'), (404, 'api_error'), (429, 'rate_limited')):
            gateway = ModelGateway(settings())
            error = httpx.HTTPStatusError('offline secret', request=httpx.Request('POST', 'https://openrouter.ai'),
                                         response=httpx.Response(status))
            events = []
            with self.subTest(status=status), patch.object(gateway, '_sdk_request', side_effect=error):
                with self.assertRaisesRegex(AgentError, '^' + code + '$'):
                    gateway.complete([], [], role=None, budget=RunBudget(1, 5), emit=events.append, cancelled=lambda: False)
            self.assertEqual(events[-1].data['http_status'], status)
        clock = Clock()
        gateway = ModelGateway(settings(max_retries=1, retry_backoff_s=0))
        error = httpx.HTTPStatusError('rate', request=httpx.Request('POST', 'https://openrouter.ai'),
                                     response=httpx.Response(429, headers={'Retry-After': '2'}))
        with patch.object(gateway, '_sdk_request', side_effect=[error, response()]):
            gateway.complete([], [], role=None, budget=RunBudget(2, 5, clock=clock, sleeper=clock.sleep),
                             emit=lambda e: None, cancelled=lambda: False)
        self.assertAlmostEqual(clock.now, 2)

    def test_wire_size_limit_and_redaction(self):
        gateway = ModelGateway(settings(max_context_bytes=50))
        with patch.object(gateway, '_sdk_request') as request, self.assertRaisesRegex(AgentError, 'context_limit'):
            gateway.complete([{'role': 'user', 'content': 'x' * 100}], [], role=None,
                             budget=RunBudget(1, 5), emit=lambda e: None, cancelled=lambda: False)
        request.assert_not_called()
        gateway = ModelGateway(settings())
        reply = gateway._decode(response({'role': 'assistant', 'content': settings().credentials}))
        self.assertEqual(reply.text, '[REDACTED]')

    def test_env_explicit_provider_and_gigachat_default(self):
        with patch.dict('os.environ', {'AGENT_PROVIDER': 'openrouter', 'OPENROUTER_API_KEY': 'offline-key',
                                      'OPENROUTER_MODEL': MODEL}, clear=True):
            self.assertEqual(GatewaySettings.from_env().provider, 'openrouter')
        with patch.dict('os.environ', {'GIGACHAT_CREDENTIALS': 'offline-key', 'GIGACHAT_MODEL': 'offline-giga'}, clear=True):
            self.assertEqual(GatewaySettings.from_env().provider, 'gigachat')

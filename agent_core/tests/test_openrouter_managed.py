"""Offline native-tool protocol through the A07 managed runtime and GatePort."""
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from httpx import ReadTimeout
from agent_core.provider import ModelGateway
from agent_core.runtime.runner import AgentRuntime
from agent_core.tests.runtime_support import Gate, context, response, settings
from agent_core.tests.test_coord07 import MemoryTools, REVISED, discovery, write


class OpenRouterManagedTests(unittest.TestCase):
    def test_prefetch_native_tool_result_and_bounded_retry_use_existing_ports(self):
        replies = [discovery()[0], response(REVISED),
                   response(name='read_file', args={'path': 'README.md'}), write()]
        wire = []
        for index, value in enumerate(replies):
            message = value.choices[0].message
            native = {'role': 'assistant', 'content': message.content or ''}
            call = message.function_call
            if call:
                native['tool_calls'] = [{'id': f'call-{index}', 'type': 'function',
                    'function': {'name': call.name, 'arguments': json.dumps(call.arguments)}}]
            wire.append(SimpleNamespace(usage=value.usage, body={'choices': [{
                'finish_reason': 'tool_calls' if call else 'stop', 'message': native}]}))
        gateway = ModelGateway(settings(provider='openrouter', model='offline/model:free',
            base_url='https://openrouter.ai/api/v1', max_retries=0, max_transport_retries_total=2))
        tools, gate, events = MemoryTools(), Gate(), []
        with patch.object(gateway, '_sdk_request', side_effect=[ReadTimeout('offline'), *wire]) as transport:
            outcome = AgentRuntime(gateway, prefetch_public_research=True).run(
                context(max_calls=5, timeout_s=1200, max_repairs=2), tools, events.append, gate)
        self.assertTrue(outcome.succeeded, outcome.error)
        self.assertEqual((transport.call_count, gateway._transport_retries_used, gate.calls), (5, 1, 1))
        self.assertTrue(any(c.name == 'read_file' for c in tools.calls))
        requests = [item.args[0] for item in transport.call_args_list]
        last = requests[-1]
        self.assertTrue(any(m.get('role') == 'tool' and m.get('tool_call_id') == 'call-2' for m in last['messages']))
        for payload in requests:
            self.assertNotIn('functions', payload)
            self.assertFalse(payload['provider']['allow_fallbacks'])
            self.assertFalse(any('functions_state_id' in m or 'function_call' in m for m in payload['messages']))
        self.assertEqual(sum(event.kind.value == 'model_usage' for event in events), 5)

import errno
import ssl
import unittest
from unittest.mock import patch

import httpx

from agent_core.provider import GatewaySettings, ModelGateway
from agent_core.runtime.budget import AgentError, RunBudget
from agent_core.tests.runtime_support import Clock, response, settings


class TransportRetryBudgetTests(unittest.TestCase):
    def call(self, gateway, budget=None, events=None, cancelled=lambda:False):
        return gateway.complete([{'role':'user','content':'offline'}],[],role=None,
             budget=budget or RunBudget(30,1200),emit=(events if events is not None else []).append,
             cancelled=cancelled)

    def test_two_retries_total_across_completions_not_per_request(self):
        gateway=ModelGateway(settings(max_retries=0,max_transport_retries_total=2))
        budget=RunBudget(30,1200);events=[]
        with patch.object(gateway,'_sdk_request',side_effect=[httpx.ReadTimeout('offline'),response("done"),
                httpx.ReadError('offline'),response("done"),httpx.ReadTimeout('offline')]) as request:
            self.call(gateway,budget,events)
            self.call(gateway,budget,events)
            with self.assertRaisesRegex(AgentError,'^timeout$'):
                self.call(gateway,budget,events)
        self.assertEqual(request.call_count,5)
        self.assertEqual(budget.attempts,5)
        self.assertEqual(gateway._transport_retries_used,2)
        self.assertEqual([e.data['ok'] for e in events if e.kind=='model_usage'],[False,True,False,True,False])

    def test_max_calls_still_caps_transport_retries(self):
        gateway=ModelGateway(settings(max_retries=0,max_transport_retries_total=2))
        budget=RunBudget(1,1200)
        with patch.object(gateway,'_sdk_request',side_effect=httpx.ReadTimeout('offline')) as request:
            with self.assertRaisesRegex(AgentError,'max_calls_exceeded'):
                self.call(gateway,budget)
        self.assertEqual(request.call_count,1)
        self.assertEqual(budget.attempts,1)

    def test_tls_and_nontransient_connect_never_retry(self):
        for error in (httpx.ConnectError('certificate verify failed'),httpx.ConnectError('offline hostname failure')):
            gateway=ModelGateway(settings(max_retries=0,max_transport_retries_total=2))
            with patch.object(gateway,'_sdk_request',side_effect=error) as request:
                with self.assertRaisesRegex(AgentError,'transport_or_tls_error'):
                    self.call(gateway)
                self.assertEqual(request.call_count,1)
                self.assertEqual(gateway._transport_retries_used,0)
        error=httpx.ReadTimeout('offline');error.__cause__=ssl.SSLCertVerificationError('offline')
        self.assertFalse(ModelGateway._transient_transport(error))

    def test_transient_connect_cause_and_protocol_error(self):
        error=httpx.ConnectError('offline');error.__cause__=ConnectionResetError(errno.ECONNRESET,'offline')
        for transient in (error,httpx.RemoteProtocolError('offline')):
            gateway=ModelGateway(settings(max_retries=0,max_transport_retries_total=2))
            with patch.object(gateway,'_sdk_request',side_effect=[transient,response("done")]) as request:
                self.call(gateway)
            self.assertEqual(request.call_count,2)

    def test_http_and_schema_and_application_errors_not_transport_retries(self):
        request=httpx.Request('POST','https://openrouter.ai/api/v1/chat/completions')
        errors=[httpx.HTTPStatusError('offline',request=request,response=httpx.Response(status))
                for status in (401,402,403,404,429,503)]
        errors.extend([TimeoutError('offline'),AgentError('invalid_model_response')])
        for error in errors:
            gateway=ModelGateway(settings(max_retries=0,max_transport_retries_total=2))
            with self.subTest(error=type(error).__name__),patch.object(gateway,'_sdk_request',side_effect=error) as sdk:
                with self.assertRaises(AgentError):self.call(gateway)
                self.assertEqual(sdk.call_count,1)
                self.assertEqual(gateway._transport_retries_used,0)

    def test_remaining_time_and_cancellation_stop_retry(self):
        clock=Clock();gateway=ModelGateway(settings(max_retries=0,max_transport_retries_total=2,retry_backoff_s=1))
        budget=RunBudget(30,0.2,clock=clock,sleeper=clock.sleep)
        with patch.object(gateway,'_sdk_request',side_effect=httpx.ReadTimeout('offline')) as request:
            with self.assertRaisesRegex(AgentError,'timeout'):self.call(gateway,budget)
            self.assertEqual(request.call_count,1)
        clock=Clock();gateway=ModelGateway(settings(max_retries=0,max_transport_retries_total=2,retry_backoff_s=1))
        budget=RunBudget(30,1200,clock=clock,sleeper=clock.sleep)
        with patch.object(gateway,'_sdk_request',side_effect=httpx.ReadTimeout('offline')) as request:
            with self.assertRaisesRegex(AgentError,'cancelled'):self.call(gateway,budget,cancelled=lambda:clock.now>0)
            self.assertEqual(request.call_count,1)

    def test_timeout_and_global_retry_configuration(self):
        with patch.dict('os.environ',{'AGENT_PROVIDER':'openrouter','OPENROUTER_API_KEY':'offline-secret',
                'OPENROUTER_MODEL':'any/model:free','OPENROUTER_TIMEOUT_SECONDS':'120',
                'OPENROUTER_MAX_RETRIES':'0','OPENROUTER_MAX_TRANSPORT_RETRIES_TOTAL':'2'},clear=True):
            configured=GatewaySettings.from_env()
        self.assertEqual(configured.request_timeout_s,120)
        self.assertEqual(configured.max_transport_retries_total,2)
        for invalid in (-1,3,True):
            with self.assertRaises(AgentError):settings(max_transport_retries_total=invalid)

import os
import unittest
from unittest.mock import patch

from controller import agent_env
from worker import provider_configured


class ProviderConfigTests(unittest.TestCase):
    def test_explicit_free_openrouter_reaches_trusted_agent(self):
        with patch.dict(os.environ, {'AGENT_PROVIDER': 'openrouter', 'OPENROUTER_API_KEY': 'offline-secret',
                                     'OPENROUTER_MODEL': 'any/free:free', 'POSTGRES_PASSWORD': 'offline-db'}, clear=True):
            self.assertTrue(provider_configured('ads-analytics'))
            self.assertEqual(agent_env()['OPENROUTER_API_KEY'], 'offline-secret')
            self.assertEqual(agent_env()['AGENT_PROVIDER'], 'openrouter')
            self.assertNotIn('POSTGRES_PASSWORD', agent_env())

    def test_prefetch_switch_crosses_only_trusted_environment(self):
        with patch.dict(os.environ, {'AGENT_PREFETCH_PUBLIC_RESEARCH': '0', 'POSTGRES_PASSWORD': 'offline-db'}, clear=True):
            self.assertEqual(agent_env()['AGENT_PREFETCH_PUBLIC_RESEARCH'], '0')
            self.assertNotIn('POSTGRES_PASSWORD', agent_env())

    def test_final_project_retains_family_provider_rules(self):
        with patch.dict(os.environ, {'GIGACHAT_CREDENTIALS': 'offline', 'GIGACHAT_MODEL_ANALYST': 'offline'}, clear=True):
            self.assertTrue(provider_configured('final-analytics-001'))
            self.assertFalse(provider_configured('final-ml-001'))

    def test_paid_missing_and_unknown_configuration_rejected(self):
        for values in ({'AGENT_PROVIDER': 'openrouter', 'OPENROUTER_MODEL': 'any/paid', 'OPENROUTER_API_KEY': 'offline'},
                       {'AGENT_PROVIDER': 'openrouter', 'OPENROUTER_MODEL': 'any/free:free'},
                       {'AGENT_PROVIDER': 'unknown', 'GIGACHAT_CREDENTIALS': 'offline', 'GIGACHAT_MODEL': 'offline'}):
            with self.subTest(values=values), patch.dict(os.environ, values, clear=True):
                self.assertFalse(provider_configured('ads-analytics'))

    def test_gigachat_default_preserved(self):
        with patch.dict(os.environ, {'GIGACHAT_CREDENTIALS': 'offline', 'GIGACHAT_MODEL_ANALYST': 'offline'}, clear=True):
            self.assertTrue(provider_configured('ads-analytics'))
            self.assertFalse(provider_configured('ads-etl'))

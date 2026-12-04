"""Offline regression tests for the native OpenAI search adapter."""
import json
import unittest
from dataclasses import asdict

import httpx

from app.core.errors import ProviderError, ValidationError
from app.domain.api_usage import UsageObservation, observation
from app.domain.provider_groups import build_group, validate_answer_mode
from app.domain.seo_answer import answer_from_dict
from app.integrations.openai_web import OpenAIWebClient, parse_response

AUTO = 'openai_web_auto'
REQUIRED = 'openai_web_required'
ENDPOINT = 'https://api.openai.com/v1/chat/completions'


def response(search=True):
    output = []
    if search:
        output.extend([
            {'type': 'web_search_call', 'status': 'completed', 'action': {
                'type': 'search', 'queries': ['SEO tools'], 'sources': [
                    {'url': 'https://example.com/a', 'title': 'A'},
                    {'url': 'http://127.0.0.1/private'},
                ]}},
            {'type': 'web_search_call', 'status': 'completed', 'action': {'type': 'open_page', 'url': 'https://example.com/a'}},
        ])
    output.append({'type': 'message', 'role': 'assistant', 'content': [{
        'type': 'output_text', 'text': 'A result', 'annotations': ([
            {'type': 'url_citation', 'url': 'https://example.com/a', 'title': 'A', 'start_index': 0, 'end_index': 1},
            {'type': 'url_citation', 'url': 'http://localhost/private', 'start_index': 0, 'end_index': 1},
        ] if search else [])}]})
    return {'status': 'completed', 'model': 'gpt-test', 'output': output, 'usage': {
        'input_tokens': 100, 'output_tokens': 50, 'total_tokens': 150,
        'input_tokens_details': {'cached_tokens': 10}, 'output_tokens_details': {'reasoning_tokens': 5}}}


class OpenAIWebTests(unittest.TestCase):
    def test_request_and_usage(self):
        def handler(request):
            self.assertEqual(str(request.url), 'https://api.openai.com/v1/responses')
            self.assertEqual(request.headers['authorization'], 'Bearer fake-key')
            body = json.loads(request.content)
            self.assertEqual(body['input'], 'original prompt')
            self.assertEqual(body['tool_choice'], 'required')
            self.assertEqual(body['tools'], [{'type': 'web_search'}])
            self.assertFalse(body['store'])
            return httpx.Response(200, json=response())
        usage = UsageObservation()
        token = observation.set(usage)
        try:
            answer = OpenAIWebClient('fake-key', 'gpt-test', REQUIRED, transport=httpx.MockTransport(handler)).answer('original prompt')
        finally:
            observation.reset(token)
        self.assertEqual(answer.search_status, 'completed')
        self.assertEqual(answer.search_queries, ('SEO tools',))
        self.assertEqual(answer.search_calls, 1)
        self.assertEqual(usage.stats.search_calls, 1)
        self.assertEqual(usage.stats.cached_tokens, 10)
        self.assertEqual(usage.stats.reasoning_tokens, 5)
        self.assertEqual(usage.stats.total_tokens, 150)
        self.assertEqual(len(answer.search_results), 1)
        self.assertEqual(len(answer.citations), 1)
        self.assertEqual(answer.citations[0].cited_text, 'A')
        self.assertEqual(answer_from_dict(json.loads(json.dumps(asdict(answer)))), answer)

    def test_auto_without_search(self):
        answer = parse_response(response(False), 'gpt-test', AUTO)
        self.assertEqual(answer.search_status, 'not_used')
        self.assertEqual(answer.search_calls, 0)

    def test_required_without_search(self):
        with self.assertRaises(ProviderError):
            parse_response(response(False), 'gpt-test', REQUIRED)

    def test_failed_or_incomplete_search(self):
        payload = response()
        payload['output'][0]['status'] = 'failed'
        with self.assertRaises(ProviderError):
            parse_response(payload, 'gpt-test', AUTO)
        payload = response()
        payload['status'] = 'incomplete'
        with self.assertRaises(ProviderError):
            parse_response(payload, 'gpt-test', AUTO)

    def test_old_evidence(self):
        old = {'text': 'answer', 'answer_mode': 'text', 'search_status': 'not_requested',
               'search_results': [], 'citations': [], 'model': 'gpt-test', 'search_calls': None}
        self.assertEqual(answer_from_dict(old).search_queries, ())

    def test_endpoint_and_settings(self):
        self.assertEqual(validate_answer_mode(AUTO, ENDPOINT), AUTO)
        with self.assertRaises(ValidationError):
            validate_answer_mode(REQUIRED, 'https://proxy.example.com/v1/chat/completions')
        group = build_group({'name': 'OpenAI', 'endpoint': 'https://api.openai.com/v1',
                             'answer_mode': REQUIRED, 'models': [{'model': 'gpt-test', 'name': 'GPT'}]})
        self.assertEqual(group.metadata()['answer_mode'], REQUIRED)
        self.assertEqual(group.endpoint, ENDPOINT)

    def test_rate_limit(self):
        client = OpenAIWebClient('fake-key', 'gpt-test', AUTO, transport=httpx.MockTransport(
            lambda request: httpx.Response(429, headers={'Retry-After': '10'})))
        with self.assertRaises(ProviderError) as error:
            client.answer('prompt')
        self.assertEqual(error.exception.kind, 'rate_limit')
        self.assertEqual(error.exception.retry_after, 10)


if __name__ == '__main__':
    unittest.main()

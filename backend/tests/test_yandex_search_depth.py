"""Regression tests for the search wizard's backend contract and durable depth."""
import asyncio
import base64
import json
import unittest
from unittest.mock import Mock

import httpx
from pydantic import ValidationError as SchemaError

from app.api.schemas.projects import ProjectRequest
from app.core.errors import ConfigurationError, ValidationError
from app.domain.measurement_recovery import RecoveryPlan
from app.domain.measurement_report import build_measurement_report
from app.domain.projects import comparison_key, normalize_project
from app.domain.search import SearchDocument, first_matching_result
from app.integrations.yandex_search import YandexSearchGateway, parse_documents
from app.service.measurement_worker import MeasurementWorker
from app.service.measurements import MeasurementService
from app.service.projects import ProjectService


def project(**values):
    return {"brand": "Brand", "name": "Project", "site_url": "https://example.com",
            "queries": [{"text": "question"}], "connection_ids": [],
            "yandex_enabled": True, **values}


def snapshot(**values):
    return {"project": normalize_project(project(**values)), "connections": [],
            "classifier": {}, "metric_version": "project-metrics-v2",
            "yandex": {"region": 213, "mode": "async", "depth": values.get("yandex_depth", 10)}}


def xml_documents(count=105):
    return ('<root>' + ''.join(f'<doc><url>https://site{i}.example/</url><title>Result {i}</title></doc>'
                              for i in range(1, count + 1)) + '</root>').encode()


class DepthContractTests(unittest.TestCase):
    def test_allowed_depths_and_legacy_default(self):
        self.assertEqual(normalize_project(project())["yandex_depth"], 10)
        payload = project()
        payload.pop("yandex_enabled")
        payload.pop("connection_ids")
        for depth in (10, 20, 50, 100):
            with self.subTest(depth=depth):
                self.assertEqual(normalize_project(project(yandex_depth=depth))["yandex_depth"], depth)
                request = ProjectRequest(**payload, search_engines=[{"provider": "yandex", "depth": depth}])
                self.assertEqual(request.to_settings()["yandex_depth"], depth)
        for depth in (0, 5, 11, 101, True, 20.0, "20", None):
            with self.subTest(depth=depth), self.assertRaises(ValidationError):
                normalize_project(project(yandex_depth=depth))
        with self.assertRaises(SchemaError):
            ProjectRequest(**payload, search_engines=[{"provider": "yandex", "depth": "20"}])

    def test_legacy_comparison_key_and_separation(self):
        old = snapshot()
        old['project'].pop('yandex_depth')
        old['yandex'].pop('depth')
        self.assertEqual(comparison_key(old), comparison_key(snapshot(yandex_depth=10)))
        self.assertNotEqual(comparison_key(old), comparison_key(snapshot(yandex_depth=20)))
        self.assertNotEqual(comparison_key(snapshot(yandex_depth=20)), comparison_key(snapshot(yandex_depth=100)))
        self.assertEqual(comparison_key(snapshot(yandex_enabled=False, yandex_depth=10)),
                         comparison_key(snapshot(yandex_enabled=False, yandex_depth=100)))

    def test_rank_beyond_first_page_and_exact_host(self):
        docs = [SearchDocument(f'https://site{i}.example/') for i in range(1, 101)]
        docs[19] = SearchDocument('https://sub.example.com/')
        docs[49] = SearchDocument('https://example.com/')
        self.assertIsNone(first_matching_result('example.com', docs))
        self.assertEqual(first_matching_result('example.com', docs, 20)[0], 20)
        row = {'query_index': 0, 'status': 'success', 'documents': [
            {'url': d.url, 'title': d.title} for d in docs]}
        for depth, subdomains, rank in ((10, True, None), (20, True, 20), (20, False, None),
                                        (50, False, 50), (100, False, 50)):
            with self.subTest(depth=depth, subdomains=subdomains):
                s = snapshot(yandex_depth=depth, include_subdomains=subdomains)
                result = build_measurement_report(s, [], [row])['search'][0]
                self.assertEqual(result['average_position'], rank)
                self.assertEqual(result['found'], int(rank is not None))

    def test_parser_respects_depth_and_order(self):
        for depth in (10, 20, 50, 100):
            with self.subTest(depth=depth):
                docs = parse_documents(xml_documents(), depth)
                self.assertEqual(len(docs), depth)
                self.assertEqual(docs[-1].title, f'Result {depth}')
        self.assertEqual(len(parse_documents(xml_documents())), 10)
        self.assertEqual(len(parse_documents(xml_documents(3), 100)), 3)

    def test_new_selection_requires_available_api_but_deselection_is_allowed(self):
        repo, settings = Mock(), Mock()
        svc = ProjectService(repo, Mock(), Mock(), settings)
        settings.enabled.return_value = False
        settings.gateway_snapshot.return_value = None
        with self.assertRaises(ConfigurationError):
            svc.create(project())
        repo.create.assert_not_called()
        svc.create(project(yandex_enabled=False))
        repo.create.assert_called_once()
        repo.get.return_value = normalize_project(project(yandex_enabled=False))
        with self.assertRaises(ConfigurationError):
            svc.update('p1', project(yandex_depth=100))
        repo.update.assert_not_called()
        settings.enabled.return_value = True
        settings.gateway_snapshot.return_value = object()
        svc.update('p1', project(yandex_depth=100), expected_revision=1)
        self.assertEqual(repo.update.call_args.args[1]['yandex_depth'], 100)
        # An existing project survives disabled global settings, can still be edited
        # or deselected; only a new selection/depth change requires the gateway.
        repo.get.return_value = normalize_project(project(yandex_depth=100))
        settings.enabled.return_value = False
        svc.update('p1', project(yandex_depth=100))
        with self.assertRaises(ConfigurationError):
            svc.update('p1', project(yandex_depth=50))
        svc.update('p1', project(yandex_enabled=False, yandex_depth=100))
        self.assertFalse(repo.update.call_args.args[1]['yandex_enabled'])


    def test_prepare_start_captures_depth_and_blocks_disabled_search(self):
        connections, classifier, settings = Mock(), Mock(), Mock()
        connection = Mock(id='m1', name='Model', kind='openai',
                                                endpoint='https://api.example.com/v1', model='example',
                                                answer_mode='text', thinking_disabled=False)
        connection.provider_id = connection.folder_id = None
        connections.resolve.return_value = (connection, 'fake')
        classifier.build_client.return_value = Mock(endpoint='https://api.example.com/v1', model='classifier')
        service = MeasurementService(Mock(), Mock(), connections, classifier, settings, Mock())
        settings.enabled.return_value = True
        settings.gateway_snapshot.return_value = object()
        p = normalize_project(project(connection_ids=['m1'], yandex_depth=100))
        saved, estimate = service.prepare_start(p)
        self.assertEqual(saved['yandex']['depth'], 100)
        self.assertEqual(saved['project']['yandex_depth'], 100)
        self.assertEqual(estimate['search_calls'], 1)
        settings.enabled.return_value = False
        with self.assertRaises(ConfigurationError):
            service.prepare_start(p)
        p['yandex_enabled'] = False
        saved, estimate = service.prepare_start(p)
        self.assertIsNone(saved['yandex'])
        self.assertEqual(estimate['search_calls'], 0)


class SearchExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_native_request_and_response_for_each_depth(self):
        bodies = []
        async def handler(request):
            if request.method == 'POST':
                bodies.append(json.loads(request.content))
                return httpx.Response(200, json={'id': 'operation1'})
            return httpx.Response(200, json={'done': True, 'response': {
                'rawData': base64.b64encode(xml_documents()).decode()}})
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            gateway = YandexSearchGateway('fake', 'folder', client)
            for depth in (10, 20, 50, 100):
                operation = await gateway.submit('same prompt', 213, depth)
                docs = await gateway.result(operation, depth)
                self.assertEqual(bodies[-1]['query']['queryText'], 'same prompt')
                self.assertEqual(bodies[-1]['query']['page'], 0)
                self.assertEqual(bodies[-1]['groupSpec']['groupsOnPage'], str(depth))
                self.assertEqual(bodies[-1]['groupSpec']['groupMode'], 'GROUP_MODE_FLAT')
                self.assertEqual(bodies[-1]['responseFormat'], 'FORMAT_XML')
                self.assertEqual(len(docs), depth)

    async def test_worker_uses_saved_depth_and_resumes_without_resubmitting(self):
        from unittest.mock import AsyncMock
        for existing in (None, 'operation1'):
            with self.subTest(existing=existing):
                saved = snapshot(yandex_depth=50)
                repo = Mock()
                repo.get.return_value = {'snapshot': snapshot(yandex_depth=10), 'aggregates': {'successful': 1}}
                repo.mark_sent.return_value = True
                repo.save_search_operation.return_value = True
                gateway = Mock()
                gateway.submit = AsyncMock(return_value='operation1')
                gateway.result = AsyncMock(return_value=parse_documents(xml_documents(), 100))
                plan = RecoveryPlan(saved, frozenset(), {}, {0: existing})
                await MeasurementWorker(repo).run('m1', asyncio.Event(), {}, None, gateway, recovery=plan)
                if existing:
                    gateway.submit.assert_not_awaited()
                else:
                    gateway.submit.assert_awaited_once_with('question', 213, 50)
                gateway.result.assert_awaited_once_with('operation1', 50)
                self.assertEqual(len(repo.save_search_result.call_args.args[2]), 50)
                repo.finish.assert_called_once_with('m1', 'completed')

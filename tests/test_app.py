import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.database import connect, initialize, list_documents
from app.search import rank
from app.server import make_server


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'test.db'
        initialize(self.path)
        self.docs = list_documents(self.path)

    def test_specific_query(self):
        results, _, _ = rank(self.docs, 'database design')
        self.assertEqual(results[0]['name'], 'Database Design Basics')
        self.assertGreater(results[0]['score'], results[1]['score'])
        self.assertTrue(results[0]['explanation'])

    def test_multiple_and_no_matches(self):
        results, _, _ = rank(self.docs, 'database')
        self.assertGreater(len(results), 1)
        self.assertEqual([r['score'] for r in results], sorted([r['score'] for r in results], reverse=True))
        self.assertEqual(rank(self.docs, 'quantum zebras')[0], [])
        self.assertEqual(rank([], 'database')[0], [])

    def test_question_and_expansion(self):
        results, terms, _ = rank(self.docs, 'Where can I find information about database design?', True)
        self.assertEqual(terms, ['database', 'design'])
        self.assertEqual(results[0]['name'], 'Database Design Basics')
        results, _, expanded = rank(self.docs, 'db schema', True)
        self.assertIn('database', expanded)
        self.assertEqual(results[0]['name'], 'Database Design Basics')
        self.assertTrue(any('related to' in reason for reason in results[0]['explanation']))

    def test_field_weight_and_deterministic_ties(self):
        base = {'category': 'Notes', 'description': 'Short note', 'content': 'apple other'}
        docs = [dict(base, id=3, name='Other'), dict(base, id=2, name='Apple'), dict(base, id=1, name='Apple')]
        self.assertEqual([r['id'] for r in rank(docs, 'apple')[0]], [1, 2, 3])

    def test_seed_does_not_reappear_after_deletion(self):
        self.assertEqual(len(self.docs), 15)
        with connect(self.path) as db:
            db.execute('DELETE FROM documents')
        initialize(self.path)
        self.assertEqual(list_documents(self.path), [])


class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name) / 'api.db'
        initialize(cls.path)
        cls.server = make_server(cls.path, port=0)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()
        cls.temp.cleanup()

    def request(self, method, path, data=None, raw=None, content_type='application/json'):
        body = raw if raw is not None else json.dumps(data).encode() if data is not None else None
        req = Request(self.url + path, data=body, method=method, headers={'Content-Type': content_type})
        try:
            response = urlopen(req, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.loads(response.read())

    def test_crud_duplicate_and_persistence(self):
        data = {'name': 'Test document', 'category': 'Tests', 'description': 'A test', 'content': 'Unique test content'}
        status, created = self.request('POST', '/documents', data)
        self.assertEqual(status, 201)
        path = f"/documents/{created['id']}"
        self.assertEqual(self.request('POST', '/documents', dict(data, name='test DOCUMENT'))[0], 409)
        self.assertEqual(self.request('GET', path)[1]['content'], data['content'])
        status, updated = self.request('PUT', path, dict(data, content='Updated content'))
        self.assertEqual(status, 200)
        self.assertEqual(updated['created_at'], created['created_at'])
        self.assertEqual(next(d for d in list_documents(self.path) if d['id'] == created['id'])['content'], 'Updated content')
        self.assertEqual(self.request('DELETE', path)[0], 200)
        self.assertEqual(self.request('GET', path)[0], 404)

    def test_query_validation_and_no_result(self):
        for query in ['', 'x', 'the and', 'a' * 501, None, 123]:
            with self.subTest(query=query):
                self.assertEqual(self.request('POST', '/documents/query', {'query': query})[0], 422)
        self.assertEqual(self.request('GET', '/documents/search?q=')[0], 422)
        status, result = self.request('GET', '/documents/search?q=quantum%20zebras')
        self.assertEqual(status, 200)
        self.assertEqual(result['results'], [])
        status, result = self.request('POST', '/documents/query', {'query': 'Where can I learn about database design?'})
        self.assertEqual(status, 200)
        self.assertEqual(result['results'][0]['name'], 'Database Design Basics')

    def test_invalid_requests(self):
        for path, expected in [('/documents/abc', 400), ('/documents/0', 400), ('/documents/999999', 404), ('/missing', 404)]:
            self.assertEqual(self.request('GET', path)[0], expected)
        for data in [{}, {'name': 'Only name'}, {'name': ' ', 'category': 'X', 'description': 'Y', 'content': 'Z'}]:
            self.assertEqual(self.request('POST', '/documents', data)[0], 422)
        self.assertEqual(self.request('POST', '/documents', raw=b'{broken')[0], 400)
        self.assertEqual(self.request('POST', '/documents', data=[])[0], 400)
        self.assertEqual(self.request('POST', '/documents', data={}, content_type='text/plain')[0], 415)
        self.assertEqual(self.request('POST', '/documents', raw=b'x' * 256001)[0], 413)
        self.assertEqual(self.request('PATCH', '/documents/1', data={})[0], 405)
        self.assertEqual(self.request('GET', '/documents/query')[0], 405)

    def test_database_failure(self):
        with patch('app.server.list_documents', side_effect=sqlite3.OperationalError('test outage')):
            with self.assertLogs(level='ERROR'):
                status, data = self.request('GET', '/documents')
        self.assertEqual(status, 503)
        self.assertNotIn('test outage', data['error'])

    def test_static_and_health(self):
        self.assertEqual(self.request('GET', '/health')[0], 200)
        with urlopen(self.url, timeout=5) as response:
            self.assertIn(b'Find the right document', response.read())


if __name__ == '__main__':
    unittest.main()

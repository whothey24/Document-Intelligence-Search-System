import argparse
import json
import logging
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from app.database import ROOT, connect, initialize, list_documents
from app.search import query_terms, rank

LIMITS = {'name': 160, 'category': 80, 'description': 500, 'content': 50000}


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


def validate_document(data):
    if set(data) != set(LIMITS):
        raise APIError(422, 'Provide exactly name, category, description and content.')
    clean = {}
    for field, maximum in LIMITS.items():
        value = data[field]
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
            raise APIError(422, f'{field} must be a non-empty string of at most {maximum} characters.')
        clean[field] = value.strip()
    return clean


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data):
        payload = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def body(self):
        if self.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json':
            raise APIError(415, 'Use Content-Type: application/json.')
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            raise APIError(400, 'Invalid Content-Length.')
        if length <= 0:
            raise APIError(400, 'A JSON object is required.')
        if length > 256000:
            raise APIError(413, 'Request body is too large.')
        try:
            data = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeDecodeError):
            raise APIError(400, 'Malformed JSON.')
        if not isinstance(data, dict):
            raise APIError(400, 'A JSON object is required.')
        return data

    def dispatch(self):
        try:
            self.route()
        except APIError as error:
            self.respond(error.status, {'error': error.message})
        except sqlite3.IntegrityError:
            self.respond(409, {'error': 'A document with this name already exists.'})
        except sqlite3.Error:
            logging.exception('Database request failed')
            self.respond(503, {'error': 'Database unavailable. Please try again.'})
        except Exception:
            logging.exception('Unhandled request error')
            self.respond(500, {'error': 'Unexpected server error.'})

    def route(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip('/') or '/'
        method = self.command
        db_path = self.server.db_path
        if path in ('/', '/app.js', '/style.css') and method == 'GET':
            filename, mime = {'/': ('index.html', 'text/html'), '/app.js': ('app.js', 'text/javascript'), '/style.css': ('style.css', 'text/css')}[path]
            payload = (ROOT / 'static' / filename).read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', mime + '; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if path == '/health' and method == 'GET':
            with connect(db_path) as db:
                db.execute('SELECT 1 FROM documents LIMIT 1')
            return self.respond(200, {'status': 'ok'})
        if path in ('/documents/search', '/documents/query'):
            natural = path.endswith('/query')
            if method != ('POST' if natural else 'GET'):
                raise APIError(405, 'Method not allowed.')
            data = self.body() if natural else parse_qs(parsed.query, keep_blank_values=True)
            query = data.get('query', '') if natural else data.get('q', [''])[0]
            if not isinstance(query, str) or not 2 <= len(query.strip()) <= 500:
                raise APIError(422, 'Query must contain 2 to 500 characters.')
            terms, _ = query_terms(query, natural)
            if not terms:
                raise APIError(422, 'Include at least one searchable word of two or more characters.')
            results, terms, expanded = rank(list_documents(db_path), query.strip(), natural)
            return self.respond(200, {'query': query.strip(), 'terms': terms, 'expanded_terms': expanded, 'results': results, 'count': len(results), 'message': 'No relevant documents found.' if not results else None})
        if path == '/documents':
            if method == 'GET':
                docs = list_documents(db_path)
                return self.respond(200, {'documents': [{k: v for k, v in doc.items() if k != 'content'} for doc in docs], 'count': len(docs)})
            if method == 'POST':
                data = validate_document(self.body())
                with connect(db_path) as db:
                    cursor = db.execute('INSERT INTO documents (name, category, description, content) VALUES (:name, :category, :description, :content)', data)
                    document = dict(db.execute('SELECT * FROM documents WHERE id = ?', (cursor.lastrowid,)).fetchone())
                return self.respond(201, document)
            raise APIError(405, 'Method not allowed.')
        if path.startswith('/documents/'):
            value = path[len('/documents/'):]
            if not value.isascii() or not value.isdigit() or len(value) > 18 or int(value) < 1:
                raise APIError(400, 'Document ID must be a positive integer.')
            doc_id = int(value)
            if method not in ('GET', 'PUT', 'DELETE'):
                raise APIError(405, 'Method not allowed.')
            data = validate_document(self.body()) if method == 'PUT' else None
            with connect(db_path) as db:
                row = db.execute('SELECT * FROM documents WHERE id = ?', (doc_id,)).fetchone()
                if row is None:
                    raise APIError(404, 'Document not found.')
                if method == 'GET':
                    return self.respond(200, dict(row))
                if method == 'DELETE':
                    db.execute('DELETE FROM documents WHERE id = ?', (doc_id,))
                else:
                    db.execute("UPDATE documents SET name=:name, category=:category, description=:description, content=:content, updated_at=strftime('%Y-%m-%dT%H:%M:%fZ', 'now') WHERE id=:id", dict(data, id=doc_id))
                    result = dict(db.execute('SELECT * FROM documents WHERE id = ?', (doc_id,)).fetchone())
            return self.respond(200, {'message': 'Document deleted.'} if method == 'DELETE' else result)
        raise APIError(404, 'Endpoint not found.')

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = dispatch


def make_server(db_path, host='127.0.0.1', port=8000):
    server = ThreadingHTTPServer((host, port), Handler)
    server.db_path = str(db_path)
    return server


def main():
    parser = argparse.ArgumentParser(description='Local document library and ranked search')
    parser.add_argument('--port', type=int, default=8000)
    parser.add_argument('--db', default=os.environ.get('DOCUMENT_DB', str(ROOT / 'data' / 'documents.db')))
    args = parser.parse_args()
    initialize(args.db)
    server = make_server(args.db, port=args.port)
    print(f'Document Search: http://127.0.0.1:{args.port}', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()

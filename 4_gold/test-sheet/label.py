"""Local page for marking a sheet by hand: python label.py [sheet.json] [answers.jsonl]  ->  http://127.0.0.1:8765

Shows one unit at a time inside its review (no model output, no star rating: the person judges blind).
Every change is appended to the answers file at once (the last line of an id wins), so closing the window loses
nothing and an answer can be changed later. Only this PC can open the page (127.0.0.1).
"""
import json
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARGS = sys.argv[1:] if __name__ == '__main__' else []
SHEET = Path(ARGS[0]) if len(ARGS) > 0 else HERE / 'sheet.json'
ANSWERS = Path(ARGS[1]) if len(ARGS) > 1 else HERE / 'answers.jsonl'
PORT = 8765
SENTIMENTS = {'POS', 'NEG', 'NONE', 'SKIP'}
SHOWN = ['id', 'product_name', 'review', 'span', 'unit']
# aspects a person can mark: the word-dictionary names the sheet was started with (aspect-names.json) plus 맛
HUMAN_ONLY_ASPECTS = ['맛']


def latest_answers():
    out = {}
    if ANSWERS.exists():
        for line in ANSWERS.read_text(encoding='utf-8').splitlines():
            if line.strip():
                a = json.loads(line)
                out[a['id']] = a
    return out


class Handler(BaseHTTPRequestHandler):
    items = {it['id']: it for it in json.loads(SHEET.read_text(encoding='utf-8'))['items']}
    aspect_names = HUMAN_ONLY_ASPECTS + json.loads((HERE / 'aspect-names.json').read_text(encoding='utf-8'))

    def send(self, code, body, kind='application/json; charset=utf-8'):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/':
            self.send(200, (HERE / 'page.html').read_bytes(), 'text/html; charset=utf-8')
        elif self.path == '/api/data':
            self.send(200, {'sheet': SHEET.name, 'aspects': self.aspect_names, 'answers': latest_answers(),
                            'items': [{k: it[k] for k in SHOWN} for it in self.items.values()]})
        else:
            self.send(404, {'error': 'not found'})

    def do_POST(self):
        if self.path != '/api/answer':
            return self.send(404, {'error': 'not found'})
        a = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if (a.get('id') not in self.items or a.get('sentiment') not in SENTIMENTS
                or not set(a.get('aspects', [])) <= set(self.aspect_names)):
            return self.send(400, {'error': 'bad answer'})
        row = {'id': a['id'], 'sentiment': a['sentiment'], 'aspects': sorted(a.get('aspects', [])),
               'other_product': bool(a.get('other_product')), 'note': str(a.get('note', '')).strip(),
               'at': time.strftime('%Y-%m-%dT%H:%M:%S')}
        with ANSWERS.open('a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
        self.send(200, {'ok': True, 'row': row})

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', PORT), Handler)
    print(f'http://127.0.0.1:{PORT}  ({SHEET.name} -> {ANSWERS.name}; Ctrl+C to stop)', flush=True)
    webbrowser.open(f'http://127.0.0.1:{PORT}')
    server.serve_forever()

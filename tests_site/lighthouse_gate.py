"""Check the median of three mobile Lighthouse reports against the site budget."""
import gzip
import json
import os
import statistics
import subprocess
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread


class PagesHandler(SimpleHTTPRequestHandler):
    """Serve the unchanged build with gzip for text assets, as on GitHub Pages."""

    def do_GET(self):
        path = Path(self.translate_path(self.path))
        if path.is_dir():
            path = path / 'index.html'
        if (path.suffix not in {'.html', '.css', '.js', '.json', '.svg'}
                or 'gzip' not in self.headers.get('Accept-Encoding', '') or not path.is_file()):
            return super().do_GET()
        data = gzip.compress(path.read_bytes(), compresslevel=6)
        self.send_response(200)
        self.send_header('Content-Type', self.guess_type(str(path)))
        self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def measure_pages(directory, lighthouse):
    directory.mkdir(exist_ok=True)
    handler = partial(PagesHandler, directory='site')
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for n in range(1, 4):
                subprocess.run([
                    lighthouse, f'http://127.0.0.1:{server.server_port}/', '--quiet',
                    '--chrome-flags=--headless', '--output=json',
                    f'--output-path={directory / f"run-{n}.json"}',
                ], check=True, timeout=120)
        finally:
            server.shutdown()
            thread.join()


def check(directory, *, check_lcp=True):
    reports = [json.loads(path.read_text()) for path in sorted(directory.glob('*.json'))]
    assert len(reports) == 3, 'Three reports are required'
    for category, goal in [('performance', .90), ('accessibility', .95), ('best-practices', .90), ('seo', .90)]:
        score = statistics.median(report['categories'][category]['score'] for report in reports)
        print(f'{category}: {score:.2f} (goal {goal:.2f})')
        assert score >= goal
    for audit, goal in [('largest-contentful-paint', 2800), ('cumulative-layout-shift', .1)]:
        value = statistics.median(report['audits'][audit]['numericValue'] for report in reports)
        if audit == 'largest-contentful-paint' and not check_lcp:
            print(f'{audit}: {value:.2f} (uncompressed baseline)')
            continue
        print(f'{audit}: {value:.2f} (goal <= {goal})')
        assert value <= goal


if __name__ == '__main__':
    directory = Path(sys.argv[1])
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        # The workflow's plain http.server does not reproduce Pages transfer sizes.
        check(directory, check_lcp=False)
        lighthouse = Path(os.environ['RUNNER_TEMP']) / 'pydaq-docs/node_modules/.bin/lighthouse'
        measure_pages(directory / 'gzip', lighthouse)
        check(directory / 'gzip')
    else:
        check(directory)

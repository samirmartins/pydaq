"""Validate the exact Zensical build, not an alternative Markdown renderer."""
import json
import os
import re
import struct
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

from test_source import ROOT, DOCS

SITE = Path(os.environ.get('PYDAQ_SITE_DIR', ROOT / 'site')).resolve()
DOMAIN = 'https://pydaq.org'


def route(markdown_path):
    path = Path(markdown_path)
    return SITE / path.parent / ('' if path.stem == 'index' else path.stem) / 'index.html'


def read_html(path):
    assert path.is_file(), f'Missing built page: {path}'
    return BeautifulSoup(path.read_text(encoding='utf-8'), 'html.parser')


def test_routes_and_metadata():
    legacy = json.loads((ROOT / 'tests_site/legacy_routes.json').read_text())
    titles, descriptions = set(), set()
    for source in DOCS.rglob('*.md'):
        relative = source.relative_to(DOCS)
        built = route(relative)
        soup = read_html(built)
        assert soup.html.get('lang', '').startswith('en'), relative
        assert len(soup.select('main h1')) == 1, relative
        title = soup.title.get_text(strip=True)
        description = soup.select_one('meta[name="description"]')['content']
        canonical = soup.select_one('link[rel="canonical"]')['href']
        parent = built.parent.relative_to(SITE).as_posix()
        expected = DOMAIN + ('/' if parent == '.' else f'/{parent}/')
        assert title and title not in titles, relative
        assert description and description not in descriptions, relative
        assert canonical == expected, relative
        titles.add(title)
        descriptions.add(description)
        assert set(legacy.get(relative.as_posix(), [])) <= {x['id'] for x in soup.select('[id]')}, relative


def test_internal_links_and_media():
    pages = {
        p: read_html(p)
        for p in SITE.rglob('*.html')
        if p.relative_to(SITE).parts[:2] != ('simulator', 'pyodide')
    }
    errors = []
    for file, soup in pages.items():
        for tag in soup.select('main [href], main [src], main [poster], header [href], footer [href]'):
            for attr in ('href', 'src', 'poster'):
                value = tag.get(attr)
                if not value:
                    continue
                url = urlsplit(value)
                if url.scheme and url.scheme not in {'http', 'https'}:
                    continue
                if url.netloc and url.netloc not in {'pydaq.org', 'www.pydaq.org'}:
                    continue
                rel = unquote(url.path)
                target = (SITE / rel.lstrip('/')) if rel.startswith('/') else file.parent / rel if rel else file
                target = target.resolve()
                if target.is_dir():
                    target /= 'index.html'
                if not target.is_file():
                    errors.append((file.relative_to(SITE), value, 'missing file'))
                elif url.fragment and target in pages and not pages[target].find(id=unquote(url.fragment)):
                    errors.append((file.relative_to(SITE), value, 'missing fragment'))
    assert not errors, errors


def test_sitemap_and_sharing():
    root = ET.parse(SITE / 'sitemap.xml').getroot()
    urls = {tag.text for tag in root.iter() if tag.tag.endswith('}loc')}
    expected = {DOMAIN + ('/' if route(p.relative_to(DOCS)).parent == SITE else '/' + route(p.relative_to(DOCS)).parent.relative_to(SITE).as_posix() + '/') for p in DOCS.rglob('*.md')}
    assert expected <= urls
    assert (SITE / 'CNAME').read_text().strip() == 'pydaq.org'
    assert f'Sitemap: {DOMAIN}/sitemap.xml' in (SITE / 'robots.txt').read_text()
    assert (SITE / '404.html').is_file()
    image_path = 'img/pydaq_social.png'
    image_url = f'{DOMAIN}/{image_path}'
    width, height = struct.unpack('>II', (SITE / image_path).read_bytes()[16:24])
    assert (width, height) == (1200, 630)
    for page in (SITE / 'index.html', route('data_acquisition_arduino.md')):
        soup = read_html(page)
        assert soup.select_one('meta[property="og:title"]')
        for prop, value in {
            'og:image': image_url,
            'og:image:width': str(width),
            'og:image:height': str(height),
            'og:image:type': 'image/png',
        }.items():
            assert [tag['content'] for tag in soup.select(f'meta[property="{prop}"]')] == [value]
        assert [tag['content'] for tag in soup.select('meta[name="twitter:image"]')] == [image_url]


def test_public_artifact_allowlist():
    allowed = {'.html', '.css', '.js', '.json', '.map', '.xml', '.gz', '.png', '.svg', '.ico', '.jpg', '.jpeg', '.gif', '.webp', '.mp4', '.woff', '.woff2', '.ttf', '.txt', '.wasm', '.webmanifest', '.mjs', '.bin'}
    simulator_only = {'.whl', '.zip', '.ts', '.md'}
    forbidden = re.compile(r'(?i)(?:[A-Z]:\\Users\\[^\\\s]+|/home/[^/\s]+/|/Users/[^/\s]+/|-----BEGIN (?:RSA |OPENSSH )?PRIVATE KEY-----)')
    assert (SITE / 'index.html').exists()
    for item in SITE.rglob('*'):
        if not item.is_file():
            continue
        rel = item.relative_to(SITE)
        assert not any(part.startswith('.') or part in {'private', 'drafts'} for part in rel.parts), rel
        in_simulator = bool(rel.parts and rel.parts[0] == 'simulator')
        suffix = item.suffix.lower()
        assert item.name in {'CNAME', 'LICENSE'} or suffix in allowed or (in_simulator and suffix in simulator_only), rel
        if suffix in {'.html', '.css', '.js'}:
            assert not forbidden.search(item.read_text(encoding='utf-8', errors='replace')), rel


def test_digital_twin_bundle_embedded():
    simulator = SITE / 'simulator'
    for rel in ('index.html', 'runtime-config.json', 'offline-worker.js', 'assets/app.js',
                'assets/app.css', 'assets/pydaq_pkg.zip', 'pyodide/pyodide.asm.wasm'):
        assert (simulator / rel).is_file(), f'Missing simulator artifact: {rel}'
    config = json.loads((simulator / 'runtime-config.json').read_text(encoding='utf-8'))
    for wheel in config['wheels'].values():
        assert (simulator / 'wheels' / wheel).is_file(), f'Missing simulator wheel: {wheel}'


def test_experiment_links():
    home = read_html(SITE / 'index.html').select_one('main .pydaq-home')
    experiments = {
        'data-acquisition': 'data_acquisition',
        'signal-generation': 'signal_generation',
        'step-response-experiments': 'open_loop_experiment',
        'digital-filtering': 'digital_filters',
        'system-identification': 'system_identification',
        'pid-control': 'pid_control',
        'lqr-control': 'lqr_control',
        'data-driven-control': 'data_driven_control',
    }
    for fragment, guide in experiments.items():
        row = home.find(id=fragment)
        assert row is not None, fragment
        for board, suffix in [('Arduino', 'arduino'), ('NI-DAQ', 'nidaq')]:
            link = row.select_one(f'a[href="{guide}_{suffix}/"]')
            assert link is not None, (fragment, board)
            assert link.get_text(strip=True) == board
            assert link['aria-label'] == f'{row.strong.get_text(strip=True)} with {board}'
    assert home.select_one('#screenshots a[href="open_loop_experiment_arduino/"] img[src="img/open_loop_experiment_arduino_gui.png"]')


def test_site_favicon():
    icon = SITE / 'img/favicon.ico'
    for page in [SITE / 'index.html', SITE / 'getting_started/quickstart/index.html']:
        href = read_html(page).select_one('link[rel~="icon"]')['href']
        assert (page.parent / href).resolve() == icon

    data = icon.read_bytes()
    reserved, kind, count = struct.unpack_from('<HHH', data)
    assert (reserved, kind, count) == (0, 1, 4)
    # Each 16-byte ICO directory entry encodes 256 as a zero byte.
    sizes = set()
    for i in range(count):
        width, height, length, offset = struct.unpack_from('<BB6xII', data, 6 + i * 16)
        assert length > 0 and offset + length <= len(data)
        sizes.add((width or 256, height or 256))
    assert sizes == {(n, n) for n in (16, 32, 48, 256)}

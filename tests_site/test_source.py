from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

import markdown
import yaml
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs'
GENERATED_ROUTES = {'/virtual-lab/'}
LEGACY = '''index arduino_firmware performance_benchmark data_driven_control_arduino data_driven_control_nidaq digital_filters_arduino digital_filters_nidaq error_dictionary data_acquisition_arduino data_acquisition_nidaq system_identification_arduino system_identification_nidaq jupyter_notebooks lqr_control_arduino lqr_control_nidaq pid_control_arduino pid_control_nidaq signal_generation_arduino signal_generation_nidaq open_loop_experiment_arduino open_loop_experiment_nidaq'''.split()


def page(path):
    source = path.read_text(encoding='utf-8')
    meta = {}
    if source.startswith('---\n'):
        _, front, source = source.split('---', 2)
        meta = yaml.safe_load(front)
    html = markdown.markdown(source, extensions=['extra', 'toc', 'admonition'])
    return meta, BeautifulSoup(html, 'html.parser')


def nav_paths(nav):
    for item in nav:
        for value in item.values():
            if isinstance(value, list):
                yield from nav_paths(value)
            else:
                yield value


def test_legacy_pages_and_navigation():
    config = yaml.safe_load((ROOT / 'mkdocs.yml').read_text())
    nav = set(nav_paths(config['nav']))
    assert {f'{name}.md' for name in LEGACY} <= nav
    assert GENERATED_ROUTES <= nav
    assert nav - GENERATED_ROUTES == {p.relative_to(DOCS).as_posix() for p in DOCS.rglob('*.md')}


def test_home_entry_points():
    _, home = page(DOCS / 'index.md')
    assert len(home.select('h1')) == 1
    assert home.select_one('.pydaq-hero h1')
    for route in ('https://github.com/samirmartins/pydaq/releases/latest', 'getting_started/quickstart/',
                  'getting_started/simulation/', 'reference/'):
        assert home.select_one(f'.pydaq-hero a[href="{route}"]'), route
    assert 'pip install pydaq' in home.select_one('.pydaq-hero').get_text()
    assert home.select_one('#virtual-lab a[href="/virtual-lab/"]')
    for route in ('getting_started/arduino/', 'getting_started/nidaq/', 'jupyter_notebooks/',
                  'jupyter_notebooks/#offline-control-and-filtering-examples',
                  'jupyter_notebooks/#hardware-experiments-arduino-ni-daq',
                  'getting_started/quickstart/#1-launch-pydaq'):
        assert home.select_one(f'a[href="{route}"]'), route
    assert home.select_one('.pydaq-hero a[href="img/pydaq_overview.gif"] img[data-animated="img/pydaq_overview.gif"]')


def test_metadata_and_headings():
    titles, descriptions = set(), set()
    for path in DOCS.rglob('*.md'):
        meta, soup = page(path)
        assert len(soup.select('h1')) == 1, path
        assert meta.get('title') and meta['title'] not in titles, path
        assert 55 <= len(meta.get('description', '')) <= 165, path
        assert meta['description'] not in descriptions, path
        titles.add(meta['title'])
        descriptions.add(meta['description'])


def test_media_budget_and_alt_text():
    assert sum(p.stat().st_size for p in (DOCS / 'img').rglob('*') if p.is_file()) <= 50 * 1024**2
    for path in DOCS.rglob('*.md'):
        _, soup = page(path)
        for img in soup.select('img'):
            assert img.get('alt', '').strip(), (path, img)


def test_local_markdown_links():
    errors = []
    for path in DOCS.rglob('*.md'):
        _, soup = page(path)
        for tag in soup.select('[href], [src], [poster]'):
            for attr in ('href', 'src', 'poster'):
                value = tag.get(attr)
                if not value:
                    continue
                url = urlsplit(value)
                if url.scheme or url.netloc or not url.path:
                    continue
                if url.path in GENERATED_ROUTES:
                    continue
                rel = unquote(url.path)
                dest = (DOCS / rel.lstrip('/')) if rel.startswith('/') else path.parent / rel
                if dest.is_dir():
                    dest = dest / 'index.md'
                if not dest.exists() and not Path(str(dest).rstrip('/') + '.md').exists():
                    errors.append((path.name, value))
    assert not errors, errors


def test_python_snippets_parse():
    for path in DOCS.rglob('*.md'):
        for code in re.findall(r'^```python\s*\n(.*?)^```', path.read_text(), re.M | re.S):
            compile(code, str(path), 'exec')


def test_legacy_heading_fragments():
    import json
    legacy = json.loads((ROOT / 'tests_site/legacy_routes.json').read_text())
    for filename, anchors in legacy.items():
        _, soup = page(DOCS / filename)
        assert set(anchors) <= {tag['id'] for tag in soup.select('[id]')}, filename


def test_safe_public_source():
    forbidden = re.compile(r'(?i)(?:[A-Z]:\\Users\\[^\\\s]+|/home/[^/\s]+/|/Users/[^/\s]+/|-----BEGIN (?:RSA |OPENSSH )?PRIVATE KEY-----)')
    for path in DOCS.rglob('*'):
        if not path.is_file():
            continue
        assert not any(part.startswith('.') or part in {'private', 'drafts'} for part in path.relative_to(DOCS).parts), path
        if path.suffix in {'.md', '.css', '.js', '.html', '.txt'}:
            assert not forbidden.search(path.read_text()), path


def test_notebook_gallery_matches_repository():
    _, gallery = page(DOCS / 'jupyter_notebooks.md')
    links = {a.get('href') for a in gallery.select('a[href]')}
    for path in (ROOT / 'examples').rglob('*.ipynb'):
        assert 'https://github.com/samirmartins/pydaq/blob/main/' + path.relative_to(ROOT).as_posix() in links
        rendered = DOCS / 'notebooks' / f'{path.stem}.md'
        assert rendered.is_file(), rendered
        assert f'notebooks/{path.stem}.md' in links, path.stem


def test_source_fragment_links():
    for path in DOCS.rglob('*.md'):
        _, soup = page(path)
        for link in soup.select('a[href]'):
            url = urlsplit(link['href'])
            if url.scheme or url.netloc or not url.fragment:
                continue
            target = path.parent / unquote(url.path) if url.path else path
            if target.suffix != '.md':
                continue
            _, destination = page(target)
            assert destination.find(id=unquote(url.fragment)), (path, link['href'])


def test_all_legacy_media_paths_preserved():
    paths = (ROOT / 'tests_site/legacy_media.txt').read_text().splitlines()
    assert paths
    assert all((DOCS / path).is_file() for path in paths)


def test_joss_manuscript_keeps_its_own_figures():
    folder = ROOT / 'papers/martins_JOSS2023'
    figures = re.findall(r'!\[[^\]]*\]\(([^)]+)\)', (folder / 'paper.md').read_text(encoding='utf-8'))
    assert len(figures) == 9
    for figure in figures:
        path = (folder / figure).resolve()
        assert path.is_relative_to(folder) and path.is_file(), figure


def test_brand_assets():
    for variant, filename in [('light', 'logo.png'), ('dark', 'logo-dark.png')]:
        source = ROOT / 'logo/png' / f'symbol-{variant}.png'
        assert (DOCS / 'img' / filename).read_bytes() == source.read_bytes(), filename


def test_interface_gallery_and_v009_demos():
    gallery_path = DOCS / 'interface_gallery.md'
    assert gallery_path.is_file()
    _, gallery = page(gallery_path)
    srcs = {img.get('src') for img in gallery.select('img')}
    demos = sorted((DOCS / 'img/demos').glob('*.gif'))
    assert len(demos) == 14
    for gif in demos:
        assert f'img/demos/{gif.name}' in srcs, gif.name
    _, home = page(DOCS / 'index.md')
    assert home.select_one('a[href="interface_gallery/"]')
    for guide, expected_gif in [
        ('data_acquisition_arduino.md', 'img/demos/data_acquisition.gif'),
        ('digital_filters_arduino.md', 'img/demos/digital_filters.gif'),
        ('signal_generation_arduino.md', 'img/demos/signal_generation.gif'),
        ('open_loop_experiment_arduino.md', 'img/demos/open_loop_step.gif'),
        ('system_identification_arduino.md', 'img/demos/sysid_multiobjective.gif'),
        ('pid_control_arduino.md', 'img/demos/pid_control.gif'),
        ('lqr_control_arduino.md', 'img/demos/lqr_control.gif'),
        ('data_driven_control_arduino.md', 'img/demos/data_driven_control.gif'),
        ('arduino_firmware.md', 'img/demos/firmware_upload.gif'),
        ('performance_benchmark.md', 'img/demos/benchmark.gif'),
        ('data_acquisition_nidaq.md', 'img/demos/data_acquisition.gif'),
        ('digital_filters_nidaq.md', 'img/demos/digital_filters.gif'),
        ('signal_generation_nidaq.md', 'img/demos/signal_generation.gif'),
        ('open_loop_experiment_nidaq.md', 'img/demos/open_loop_step.gif'),
        ('system_identification_nidaq.md', 'img/demos/sysid_multiobjective.gif'),
        ('pid_control_nidaq.md', 'img/demos/pid_control.gif'),
        ('lqr_control_nidaq.md', 'img/demos/lqr_control.gif'),
        ('data_driven_control_nidaq.md', 'img/demos/data_driven_control.gif'),
    ]:
        text = (DOCS / guide).read_text(encoding='utf-8')
        assert expected_gif in text, (guide, expected_gif)
        assert '<video' not in text, guide
        if guide.endswith('_nidaq.md'):
            assert 'Recorded with an Arduino board' in text, guide
    assert '03 Model test' in (DOCS / 'system_identification_arduino.md').read_text(encoding='utf-8')
    assert '[0, 0.2, 0]' in (DOCS / 'data_driven_control_arduino.md').read_text(encoding='utf-8')


def image_size(path):
    head = path.read_bytes()[:30]
    if head.startswith(b'\x89PNG'):
        return int.from_bytes(head[16:20], 'big'), int.from_bytes(head[20:24], 'big')
    if head[8:16] == b'WEBPVP8 ':
        return int.from_bytes(head[26:28], 'little') & 0x3FFF, int.from_bytes(head[28:30], 'little') & 0x3FFF
    assert head.startswith(b'GIF'), path
    return int.from_bytes(head[6:8], 'little'), int.from_bytes(head[8:10], 'little')


def test_bancada_previews():
    overview = 'img/pydaq_overview.gif'
    _, readme = page(ROOT / 'README.md')
    _, home = page(DOCS / 'index.md')
    assert readme.select_one(
        f'img[src^="https://raw.githubusercontent.com/samirmartins/pydaq/"][src$="/docs/{overview}"]'
    )
    # A light first frame paints first; the script swaps in the animation after load.
    hero = home.select_one(f'.pydaq-hero a[href="{overview}"] img[data-animated="{overview}"]')
    poster = DOCS / hero['src']
    # Same shape as the animation and sharp at the figure's 635 px maximum width.
    (width, height), (gif_width, gif_height) = image_size(poster), image_size(DOCS / overview)
    assert poster.suffix == '.webp' and width * gif_height == height * gif_width and width >= 635
    assert poster.stat().st_size < (DOCS / overview).stat().st_size / 5
    for path in DOCS.glob('*.md'):
        _, soup = page(path)
        for image in soup.select('img[width][height]'):
            declared = int(image['width']), int(image['height'])
            assert image_size(DOCS / image['src']) == declared, (path, image['src'])
        for video in soup.select('video'):
            # Arduino recordings are real sessions; NI-DAQ ones are still illustrative.
            expected = 'illustrative' if 'nidaq' in path.stem else 'recorded'
            assert expected in video['aria-label'].lower(), path
            assert video.has_attr('controls') and video.get('preload') == 'none', path
            assert (DOCS / video['poster'].lstrip('/')).is_file(), path
            assert video.select_one('source')['src'] == video.parent.select_one('a')['href'], path

"""Browser gates for the built Zensical artifact. No hardware or network access."""
import functools
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

from test_artifact import SITE


@pytest.fixture(scope='module')
def server():
    assert (SITE / 'index.html').is_file(), 'Run zensical build first'
    handler = functools.partial(SimpleHTTPRequestHandler, directory=SITE)
    with ThreadingHTTPServer(('127.0.0.1', 0), handler) as httpd:
        thread = Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        yield f'http://127.0.0.1:{httpd.server_port}'
        httpd.shutdown()
        thread.join()


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.mark.parametrize('width', [320, 390, 768, 1024, 1440, 1920])
@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_home_layout(browser, server, width, scheme):
    context = browser.new_context(viewport={'width': width, 'height': 844 if width < 800 else 900}, color_scheme='dark' if scheme == 'slate' else 'light')
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(server, wait_until='networkidle')
    page.evaluate('(scheme) => document.body.setAttribute("data-md-color-scheme", scheme)', scheme)
    assert page.locator('.pydaq-hero h1').is_visible()
    assert page.locator('.hero-actions a').count() == 2
    capture(page, f'home-{width}-{scheme}')
    for cta in page.locator('.hero-actions a').all():
        box = cta.bounding_box()
        assert box and box['y'] + box['height'] <= page.viewport_size['height'], (width, box)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), width
    assert page.locator('.hardware-grid .workflow-card').count() == 3
    assert not errors, errors
    context.close()


def capture(page, name):
    if os.environ.get('PYDAQ_SCREENSHOTS'):
        location = Path(os.environ['PYDAQ_SCREENSHOTS'])
        location.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(location / f'{name}.png'), full_page=not name.startswith('drawer-'), animations='disabled')


def test_navigation_copy_and_budget(browser, server):
    context = browser.new_context(viewport={'width': 1440, 'height': 900}, permissions=['clipboard-read', 'clipboard-write'])
    page = context.new_page()
    remote = []
    page.on('request', lambda request: remote.append(request.url) if request.url.startswith('http') and not request.url.startswith(server) else None)
    page.goto(server, wait_until='networkidle')
    size = page.evaluate('performance.getEntriesByType("resource").reduce((n, e) => n + e.encodedBodySize, performance.getEntriesByType("navigation")[0].encodedBodySize)')
    assert size <= 1.5 * 1024**2, size
    print(f'Initial transfer: {size} bytes')
    assert not remote, remote
    repo = page.locator('header a.md-source')
    expect(repo).to_have_attribute('href', 'https://github.com/samirmartins/pydaq')
    expect(repo).to_contain_text('samirmartins/pydaq')
    copy = page.locator('.install-command button[data-md-type="copy"]').first
    page.locator('.install-command pre').hover()
    copy.click()
    assert (page.evaluate('navigator.clipboard.readText()')).strip() == 'pip install pydaq'
    page.locator('.hero-actions a').first.click()
    assert '/getting_started/installation/' in page.url
    assert page.locator('main h1').is_visible()
    page.goto(server + '/step_response_arduino/')
    video = page.locator('main video').first
    assert video.get_attribute('preload') == 'none' and video.get_attribute('controls') is not None
    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
    context.close()


@pytest.mark.parametrize('query, target', [('Arduino data acquisition', 'get_data_arduino'), ('NI-DAQ setup', 'getting_started/nidaq'), ('PRBS', 'get_model_'), ('digital filters', 'digital_filters_'), ('PID', 'pid_control_'), ('LQR', 'lqr_control_'), ('NCbT', 'data_driven_control_'), ('firmware upload', 'arduino_firmware')])
def test_search(browser, server, query, target):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    page.goto(server, wait_until='networkidle')
    page.locator('.md-search__button').click()
    page.get_by_role('combobox', name='Search').fill(query)
    results = page.get_by_role('listbox', name='Search results')
    match = results.locator(f'li:nth-child(-n+5) a[role="option"][href*="{target}"]')
    expect(match.first).to_be_visible(timeout=15000)
    page.close()


@pytest.mark.parametrize('route', ['/', '/getting_started/installation/', '/get_data_arduino/', '/data_driven_control_nidaq/', '/error_dictionary/'])
@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_accessibility(browser, server, route, scheme):
    axe = Path(os.environ['PYDAQ_AXE_JS'])
    assert axe.is_file(), 'Set PYDAQ_AXE_JS to the pinned axe-core script'
    page = browser.new_page()
    page.goto(server + route, wait_until='networkidle')
    if scheme == 'slate':
        page.locator('label[for^="__palette"]:visible').first.click()
    expect(page.locator('body')).to_have_attribute('data-md-color-scheme', scheme)
    page.add_script_tag(path=str(axe))
    issues = page.evaluate("""async () => {
        const results = await axe.run({
            runOnly: {type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21aa']}
        });
        return results.violations
            .filter(v => ['serious', 'critical'].includes(v.impact))
            .map(v => ({id: v.id, nodes: v.nodes.map(n => n.target)}));
    }""")
    page.close()
    assert not issues, issues


def test_code_line_fragment(browser, server):
    page = browser.new_page(reduced_motion='reduce')
    page.goto(server + '/#__codelineno-1-1', wait_until='networkidle')
    line = page.locator('#__span-1-1')
    expect(line).to_be_in_viewport(ratio=1)
    header = page.locator('.md-header').bounding_box()
    assert line.bounding_box()['y'] >= header['y'] + header['height']
    # Empty line markers must still resolve as targets without taking keyboard focus.
    marker = line.locator('a:target')
    marker.evaluate('a => a.focus()')
    expect(marker).not_to_be_focused()
    page.close()


def test_theme_switch_persists(browser, server):
    page = browser.new_page()
    page.goto(server, wait_until='networkidle')
    initial = page.locator('body').get_attribute('data-md-color-scheme')
    page.locator('label[for^="__palette"]:visible').first.click()
    page.wait_for_function('(initial) => document.body.getAttribute("data-md-color-scheme") !== initial', arg=initial)
    selected = page.locator('body').get_attribute('data-md-color-scheme')
    page.reload(wait_until='networkidle')
    assert page.locator('body').get_attribute('data-md-color-scheme') == selected
    page.close()


def test_mobile_drawer(browser, server):
    page = browser.new_page(viewport={'width': 390, 'height': 844})
    page.goto(server, wait_until='networkidle')
    toggle = page.locator('label[for="__drawer"]:visible').first
    toggle.click()
    assert page.locator('#__drawer').is_checked()
    page.keyboard.press('Escape')
    if page.locator('#__drawer').is_checked():
        page.locator('.md-overlay').click(position={'x': 365, 'y': 100})
    assert not page.locator('#__drawer').is_checked()
    page.locator('.hero-actions a').first.click()
    assert '/getting_started/installation/' in page.url
    page.close()


@pytest.mark.parametrize('width', [390, 1440])
def test_brand_theme_switch(browser, server, width):
    page = browser.new_page(viewport={'width': width, 'height': 844})
    mobile = width == 390
    page.goto(server if mobile else server + '/getting_started/installation/', wait_until='networkidle')
    for scheme, filename in [('default', 'logo.png'), ('slate', 'logo-dark.png')]:
        if scheme == 'slate':
            page.locator('label[for^="__palette"]:visible').first.click()
            expect(page.locator('body')).to_have_attribute('data-md-color-scheme', scheme)
            page.reload(wait_until='networkidle')
        expect(page.locator('body')).to_have_attribute('data-md-color-scheme', scheme)
        if mobile:
            page.locator('header label[for="__drawer"]').click()
        link = page.locator('.md-nav__button.md-logo' if mobile else '.md-header__button.md-logo')
        image = link.locator('img')
        expect(image).to_be_in_viewport()
        expect(link).to_have_accessible_name('PYDAQ')
        assert link.evaluate('a => a.href') == server + '/'
        box = image.bounding_box()
        assert abs(box['width'] - box['height']) < 1
        if not mobile:
            assert box['height'] == page.evaluate('2 * parseFloat(getComputedStyle(document.documentElement).fontSize)')
        # CSS can replace an image while leaving its src attribute unchanged.
        url = server + '/img/' + filename
        page.evaluate('async url => { const img = new Image(); img.src = url; await img.decode() }', url)
        actual = image.screenshot(animations='disabled')
        reference = image.screenshot(animations='disabled', style=f'.md-logo img {{ content: url("{url}") !important }}')
        assert actual == reference, (width, scheme)
        if mobile:
            capture(page, f'drawer-{width}-{scheme}')
            page.locator('.md-overlay').click(position={'x': 365, 'y': 100})
    page.close()


@pytest.mark.parametrize('route', ['getting_started/installation', 'get_data_arduino', 'reference'])
@pytest.mark.parametrize('width', [390, 1440])
def test_documentation_layout(browser, server, route, width):
    page = browser.new_page(viewport={'width': width, 'height': 844})
    page.goto(f'{server}/{route}/', wait_until='networkidle')
    for scheme in ['default', 'slate']:
        if scheme == 'slate':
            page.locator('label[for^="__palette"]:visible').first.click()
        expect(page.locator('body')).to_have_attribute('data-md-color-scheme', scheme)
        capture(page, f'{route.split("/")[-1]}-{width}-{scheme}')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), (route, width)
    page.close()

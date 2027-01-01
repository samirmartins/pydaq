"""Browser gates for the built Zensical artifact. No hardware or network access."""
import functools
import json
import os
import re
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
        browser = playwright.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH') or None)
        yield browser
        browser.close()


@pytest.mark.parametrize('width', [320, 390, 768, 800, 801, 1024, 1440, 1920])
@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_home_task_paths(browser, server, width, scheme):
    context = browser.new_context(viewport={'width': width, 'height': 844 if width < 800 else 900}, color_scheme='dark' if scheme == 'slate' else 'light')
    page = context.new_page()
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.goto(server, wait_until='networkidle')
    select_scheme(page, scheme)
    capture(page, f'home-{width}-{scheme}')
    hero = page.locator('.pydaq-hero')
    expect(hero.locator('h1')).to_be_visible()
    for name, route in [('All download options', 'https://github.com/samirmartins/pydaq/releases/latest'),
                        ('Quickstart', 'getting_started/quickstart/'),
                        ('Try a simulation', 'getting_started/simulation/'),
                        ('Python API', 'reference/')]:
        link = hero.get_by_role('link', name=name, exact=True)
        expect(link).to_have_attribute('href', route)
        expect(link).to_be_in_viewport(ratio=1)
    demo = hero.locator('a[href="img/pydaq_overview.gif"] img')
    animation = 'pydaq_overview_poster_mobile.webp' if width <= 540 else 'pydaq_overview.gif'
    expect(demo).to_have_js_property('currentSrc', f'{server}/img/{animation}')
    ratio = demo.evaluate('(img) => img.naturalHeight / img.naturalWidth')
    box = demo.bounding_box()
    assert box and abs(box['height'] - box['width'] * ratio) < 1
    if box['y'] < hero.locator('.hero-actions').bounding_box()['y']:
        assert box['width'] >= 400
    if width == 390:
        assert page.evaluate('document.documentElement.scrollHeight') <= 0.70 * 6571
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), width
    assert not errors, errors
    context.close()



@pytest.mark.parametrize('platform,ua,architecture,bitness,mobile,wow64,name,asset', [
    ('Windows', 'Windows NT 10.0; Win64; x64', 'x86', '64', False, False, 'Download for Windows', 'windows-x86_64.exe'),
    ('Windows', 'Windows NT 10.0; WOW64', 'x86', '32', False, True, 'Download for Windows', 'windows-x86_64.exe'),
    ('Linux', 'X11; Linux x86_64', 'x86', '64', False, False, 'Download AppImage', 'linux-x86_64.AppImage'),
    ('Linux', 'X11; Linux x86_64', 'arm', '64', False, False, 'Install with pip', None),
    ('Windows', 'Windows NT 10.0', 'x86', '32', False, False, 'Install with pip', None),
    ('macOS', 'Macintosh', 'arm', '64', False, False, 'Install with pip', None),
    ('Android', 'Linux; Android 13', 'arm', '64', True, False, 'Install with pip', None),
    ('', 'X11; CrOS x86_64', '', '', False, False, 'Install with pip', None),
    ('', 'X11; Linux aarch64', '', '', False, False, 'Install with pip', None),
    ('', 'X11; Linux x86_64', '', '', False, False, 'Download AppImage', 'linux-x86_64.AppImage'),
    ('', 'Unknown client', '', '', False, False, 'Install with pip', None),
])
def test_home_download_matches_the_platform(browser, server, platform, ua, architecture, bitness, mobile, wow64, name, asset):
    page = browser.new_page(user_agent=ua)
    data = json.dumps(dict(platform=platform, architecture=architecture, bitness=bitness, mobile=mobile, wow64=wow64))
    page.add_init_script(f"""const hints = {data};
        Object.defineProperty(navigator, 'userAgentData', {{
            value: hints.platform ? {{ ...hints, getHighEntropyValues: async () => hints }} : undefined
        }});
    """)
    page.goto(server, wait_until='networkidle')
    action = page.locator('.hero-actions .primary')
    expected = ('https://github.com/samirmartins/pydaq/releases/latest'
                if asset else 'https://pypi.org/project/pydaq/')
    expect(action).to_have_text(name)
    expect(action).to_have_attribute('href', expected)
    expect(page.get_by_role('link', name='All download options')).to_have_attribute('href', 'https://github.com/samirmartins/pydaq/releases/latest')
    page.close()



@pytest.mark.parametrize('ua,asset,status', [
    ('Windows NT 10.0; Win64; x64', 'windows-x86_64.exe', 200),
    ('X11; Linux x86_64', 'linux-x86_64.AppImage', 200),
    ('X11; Linux x86_64', None, 403),
    ('X11; Linux x86_64', None, 200),
])
def test_home_download_resolves_the_latest_release_on_click(browser, server, ua, asset, status):
    page = browser.new_page(user_agent=ua)
    page.add_init_script("Object.defineProperty(navigator, 'userAgentData', {value: undefined})")
    requests = []
    api = 'https://api.github.com/repos/samirmartins/pydaq/releases/latest'
    github = 'https://github.com/samirmartins/pydaq/releases'
    tag = 'v0.0.10'
    filename = f'PYDAQ-{tag}-{asset}'

    def release_response(route):
        requests.append(route.request.url)
        assets = [{'name': filename, 'state': 'uploaded'}] if asset else []
        route.fulfill(status=status, json={'tag_name': tag, 'assets': assets},
                      headers={'access-control-allow-origin': '*'})

    page.route(api, release_response)
    page.route(f'{github}/latest', lambda route: route.fulfill(body='Latest release'))
    page.route(f'{github}/download/{tag}/{filename}', lambda route: route.fulfill(
        body='Binary fixture', headers={'content-disposition': f'attachment; filename="{filename}"'}))
    page.goto(server, wait_until='networkidle')
    action = page.locator('.hero-actions .primary')
    expect(action).to_have_attribute('href', f'{github}/latest')
    assert not requests
    if asset:
        with page.expect_download() as download:
            action.click()
        assert download.value.suggested_filename == filename
    else:
        action.click()
        page.wait_for_url(f'{github}/latest')
    assert requests == [api]
    page.close()


def test_old_installation_url_opens_quickstart(browser, server):
    page = browser.new_page(java_script_enabled=False)
    page.goto(server + '/getting_started/installation/#open-the-interface')
    page.wait_for_url(server + '/getting_started/quickstart/')
    expect(page.locator('main h1')).to_contain_text('Quickstart')
    page.close()


def test_home_download_fallback_without_javascript(browser, server):
    page = browser.new_page(java_script_enabled=False)
    page.goto(server)
    expect(page.get_by_role('link', name='Install with pip', exact=True)).to_have_attribute(
        'href', 'https://pypi.org/project/pydaq/')
    expect(page.get_by_role('link', name='All download options')).to_have_attribute(
        'href', 'https://github.com/samirmartins/pydaq/releases/latest')
    page.locator('.hero-actions').get_by_role('link', name='Quickstart').click()
    expect(page.get_by_role('heading', name='1. Launch PYDAQ')).to_be_visible()
    page.close()


def capture(page, name):
    if os.environ.get('PYDAQ_SCREENSHOTS'):
        location = Path(os.environ['PYDAQ_SCREENSHOTS'])
        location.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(location / f'{name}.png'), full_page=not name.startswith('drawer-'), animations='disabled')


@pytest.mark.parametrize('paint_observer', [True, False])
def test_home_theme_startup(browser, server, paint_observer):
    page = browser.new_page(viewport={'width': 390, 'height': 844})
    if not paint_observer:
        page.add_init_script('window.PerformanceObserver = undefined')
    page.add_init_script("""{
        const observer = new MutationObserver(() => {
            if (document.documentElement.classList.contains('js')) {
                window.themeReady = performance.now();
                observer.disconnect();
            }
        });
        observer.observe(document, {subtree: true, attributes: true, attributeFilter: ['class']});
    }""")
    page.goto(server, wait_until='networkidle')
    expect(page.locator('.pydaq-hero h1')).to_be_in_viewport()
    expect(page.locator('.install-command button[data-md-type="copy"]')).to_have_count(1)
    if paint_observer:
        paint = page.evaluate("performance.getEntriesByName('first-contentful-paint')[0].startTime")
        assert paint <= page.evaluate('window.themeReady')
    for logo in page.locator('.md-logo img').all():
        expect(logo).to_have_attribute('loading', 'lazy')
    page.close()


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
    page.locator('.hero-actions').get_by_role('link', name='Quickstart').click()
    assert '/getting_started/quickstart/' in page.url
    assert page.locator('main h1').is_visible()
    context.close()


def test_open_loop_arduino_recordings(browser, server):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    page.goto(server + '/open_loop_experiment_arduino/')
    for name in ('open_loop_step.gif', 'open_loop_chirp.gif'):
        image = page.locator(f'main img[src$="{name}"]')
        image.scroll_into_view_if_needed()
        expect(image).to_be_visible()
        image.evaluate('(img) => img.decode()')
        assert image.evaluate('(img) => img.naturalWidth > 0')
    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth + 1')
    page.close()


@pytest.mark.parametrize('query, target', [('Arduino data acquisition', 'data_acquisition_arduino'), ('NI-DAQ setup', 'getting_started/nidaq'), ('PRBS', 'system_identification_'), ('digital filters', 'digital_filters_'), ('PID', 'pid_control_'), ('LQR', 'lqr_control_'), ('NCbT', 'data_driven_control_'), ('firmware upload', 'arduino_firmware')])
def test_search(browser, server, query, target):
    page = browser.new_page(viewport={'width': 1440, 'height': 900})
    page.goto(server, wait_until='networkidle')
    page.locator('.md-search__button').click()
    page.get_by_role('combobox', name='Search').fill(query)
    results = page.get_by_role('listbox', name='Search results')
    match = results.locator(f'li:nth-child(-n+5) a[role="option"][href*="{target}"]')
    expect(match.first).to_be_visible(timeout=15000)
    page.close()


def select_scheme(page, scheme):
    if page.locator('body').get_attribute('data-md-color-scheme') != scheme:
        page.locator('label[for^="__palette"]:visible').first.click()
    expect(page.locator('body')).to_have_attribute('data-md-color-scheme', scheme)


@pytest.mark.parametrize('route', [
    '/', '/getting_started/quickstart/', '/data_acquisition_arduino/',
    '/data_driven_control_nidaq/', '/error_dictionary/', '/reference/', '/jupyter_notebooks/',
])
@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_accessibility(browser, server, route, scheme):
    axe = Path(os.environ['PYDAQ_AXE_JS'])
    assert axe.is_file(), 'Set PYDAQ_AXE_JS to the pinned axe-core script'
    page = browser.new_page()
    page.goto(server + route, wait_until='networkidle')
    select_scheme(page, scheme)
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
    page = browser.new_page(color_scheme='dark')
    page.goto(server, wait_until='networkidle')
    body = page.locator('body')
    expect(body).to_have_attribute('data-md-color-scheme', 'default')
    select_scheme(page, 'slate')
    page.evaluate("() => __md_set('__palette', {...__md_get('__palette'), index: 0})")
    page.goto(server + '/getting_started/quickstart/', wait_until='networkidle')
    expect(body).to_have_attribute('data-md-color-scheme', 'slate')
    select_scheme(page, 'default')
    page.reload(wait_until='networkidle')
    expect(body).to_have_attribute('data-md-color-scheme', 'default')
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
    page.locator('.hero-actions').get_by_role('link', name='Quickstart').click()
    assert '/getting_started/quickstart/' in page.url
    page.close()


@pytest.mark.parametrize('width', [390, 1440])
def test_brand_theme_switch(browser, server, width):
    page = browser.new_page(viewport={'width': width, 'height': 844})
    mobile = width == 390
    page.goto(server if mobile else server + '/getting_started/quickstart/', wait_until='networkidle')
    for scheme, filename in [('slate', 'logo-dark.png'), ('default', 'logo.png')]:
        select_scheme(page, scheme)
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


@pytest.mark.parametrize('route', ['getting_started/quickstart', 'data_acquisition_arduino', 'reference'])
@pytest.mark.parametrize('width', [390, 1440])
def test_documentation_layout(browser, server, route, width):
    page = browser.new_page(viewport={'width': width, 'height': 844})
    page.goto(f'{server}/{route}/', wait_until='networkidle')
    for scheme in ['slate', 'default']:
        select_scheme(page, scheme)
        capture(page, f'{route.split("/")[-1]}-{width}-{scheme}')
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), (route, width)
    page.close()


COLORS = {
    'default': dict(ink='rgb(22, 50, 95)', accent='rgb(0, 105, 104)', on_accent='rgb(255, 255, 255)'),
    'slate': dict(ink='rgb(252, 254, 255)', accent='rgb(85, 221, 208)', on_accent='rgb(32, 41, 46)'),
}


@pytest.mark.parametrize('route', ['getting_started/quickstart', 'data_acquisition_arduino'])
@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_documentation_palette(browser, server, scheme, route):
    page = browser.new_page(reduced_motion='reduce')
    page.goto(f'{server}/{route}/', wait_until='networkidle')
    select_scheme(page, scheme)
    expect(page.locator('article h1')).to_have_css('color', COLORS[scheme]['ink'])
    expect(page.locator('body')).to_have_attribute('data-md-color-accent', 'teal')
    if scheme == 'default':
        canvas = 'rgb(231, 240, 244)'
        expect(page.locator('body')).to_have_css('background-color', canvas)
        header = 'rgb(212, 226, 235)'
        expect(page.locator('header')).to_have_css('background-color', header)
        for background in (canvas, header):
            assert contrast_ratio(COLORS[scheme]['accent'], background) >= 4.5
    link = page.locator('article :is(p, td) > a[href]:not(.pydaq-button)').first
    expect(link).to_have_css('color', COLORS[scheme]['accent'])
    expect(link).to_have_css('text-decoration-line', 'underline')
    link.hover()
    expect(link).to_have_css('color', COLORS[scheme]['accent'])
    page.close()


@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_home_palette(browser, server, scheme):
    page = browser.new_page(reduced_motion='reduce', viewport={'width': 1440, 'height': 900})
    page.goto(server, wait_until='networkidle')
    select_scheme(page, scheme)
    colors = COLORS[scheme]
    expect(page.locator('.pydaq-hero h1')).to_have_css('color', colors['ink'])
    expect(page.locator('.hero-actions .primary')).to_have_css('background-color', colors['accent'])
    for selector in ['.hero-actions .secondary', '#simulation', '#system-identification a']:
        expect(page.locator(selector).first).to_have_css('color', colors['accent'])
    page.close()


def contrast_ratio(first, second):
    def luminance(rgb):
        channels = [int(value) / 255 for value in rgb[4:-1].split(',')]
        linear = [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in channels]
        return sum(c * weight for c, weight in zip(linear, (.2126, .7152, .0722), strict=True))

    dark, light = sorted((luminance(first), luminance(second)))
    return (light + .05) / (dark + .05)


@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_interaction_contrast(browser, server, scheme):
    page = browser.new_page(reduced_motion='reduce', viewport={'width': 1440, 'height': 900})
    page.goto(server, wait_until='networkidle')
    select_scheme(page, scheme)
    colors = COLORS[scheme]
    active = page.locator('.md-tabs__item--active .md-tabs__link')
    expect(active).to_have_css('text-decoration-line', 'underline')
    active.focus()
    page.keyboard.press('Tab')
    tab = page.locator('.md-tabs__link').nth(1)
    expect(tab).to_be_focused()
    expect(tab).to_have_css('outline-style', 'solid')
    expect(tab).to_have_css('outline-color', colors['accent'])
    tab.hover()
    expect(tab).to_have_css('text-decoration-line', 'underline')
    background = page.locator('.md-tabs').evaluate('el => getComputedStyle(el).backgroundColor')
    for item in (active, tab):
        expect(item).to_have_css('color', colors['accent'])
        expect(item).to_have_css('background-color', 'rgba(0, 0, 0, 0)')
    assert contrast_ratio(colors['accent'], background) >= 4.5
    primary = page.locator('.hero-actions .primary')
    page.locator('.hero-actions .secondary').focus()
    page.keyboard.press('Shift+Tab')
    expect(primary).to_be_focused()
    expect(primary).to_have_css('outline-style', 'solid')
    expect(primary).to_have_css('outline-color', colors['accent'])
    canvas = page.locator('body').evaluate('body => getComputedStyle(body).backgroundColor')
    assert contrast_ratio(colors['accent'], canvas) >= 3
    assert contrast_ratio(colors['ink'], canvas) >= 3
    primary.hover()
    expect(primary).to_have_css('text-decoration-line', 'underline')
    expect(primary).to_have_css('color', colors['on_accent'])
    expect(primary).to_have_css('background-color', colors['accent'])
    assert contrast_ratio(colors['on_accent'], colors['accent']) >= 4.5
    page.close()


@pytest.mark.parametrize('scheme', ['default', 'slate'])
def test_virtual_lab_entry_points(browser, server, scheme):
    page = browser.new_page(reduced_motion='reduce', viewport={'width': 1440, 'height': 900})
    page.goto(server, wait_until='networkidle')
    select_scheme(page, scheme)
    colors = COLORS[scheme]
    nav_tab = page.locator('.md-tabs__link', has_text='Virtual Lab')
    expect(nav_tab).to_be_visible()
    expect(nav_tab).to_have_attribute('href', '/virtual-lab/')
    expect(nav_tab).to_have_attribute('target', '_blank')
    expect(nav_tab).to_have_attribute('rel', 'noopener noreferrer')
    band = page.locator('#virtual-lab.vlab-band')
    expect(band).to_be_visible()
    cta = band.get_by_role('link', name='Launch Virtual Lab', exact=True)
    expect(cta).to_have_attribute('href', '/virtual-lab/')
    expect(cta).to_have_attribute('target', '_blank')
    expect(cta).to_have_attribute('rel', 'noopener noreferrer')
    expect(cta).to_have_css('background-color', colors['accent'])
    expect(cta).to_have_css('color', colors['on_accent'])
    with page.context.expect_page() as popup_info:
        cta.click()
    popup = popup_info.value
    popup.wait_for_url('**/virtual-lab/')
    expect(popup.locator('#app-root')).to_be_visible()
    popup.close()
    page.close()

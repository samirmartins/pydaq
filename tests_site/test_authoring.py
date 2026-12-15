"""Prove that new public content is buildable and private drafts stay excluded."""
import shutil
import subprocess
from pathlib import Path

import yaml

from test_source import ROOT


def test_new_markdown_page_and_excluded_drafts(tmp_path):
    for folder in ['docs', 'overrides']:
        shutil.copytree(ROOT / folder, tmp_path / folder)
    config = yaml.safe_load((ROOT / 'mkdocs.yml').read_text())
    config['nav'].append({'Authoring fixture': 'authoring_fixture.md'})
    (tmp_path / 'mkdocs.yml').write_text(yaml.safe_dump(config, sort_keys=False))
    (tmp_path / 'docs/authoring_fixture.md').write_text('''---
title: Authoring fixture
description: A temporary documentation fixture that exercises the normal Markdown authoring workflow.
---
# Authoring fixture

## A heading

![Acquisition plot](img/acquired_data_arduino.png)

[Quickstart](getting_started/quickstart.md)

```python
print("authoring fixture")
```
''')
    for folder in ['private', 'drafts']:
        private = tmp_path / 'docs' / folder
        private.mkdir(exist_ok=True)
        (private / 'fixture.md').write_text('# Private fixture\nThis is a synthetic excluded page.')
    for _ in range(2):
        subprocess.run(['zensical', 'build', '--clean', '--strict'], cwd=tmp_path, check=True)
        site = tmp_path / 'site'
        page = site / 'authoring_fixture/index.html'
        assert page.is_file() and 'A heading' in page.read_text()
        assert 'authoring_fixture/' in (site / 'sitemap.xml').read_text()
        assert not (site / 'private').exists() and not (site / 'drafts').exists()

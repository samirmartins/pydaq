# Maintaining the documentation

The static PYDAQ site is built using Zensical. All public content lives in `docs/`; the existing `mkdocs.yml` is the single configuration source. No Python hardware package or physical device is required to build the site.

## Local preview and validation

Use a separate Python 3.13 environment for documentation work:

```console
python -m venv .venv-docs
python -m pip install -r requirements-docs.txt
zensical serve
```

Activate `.venv-docs` before installing. To check a production build:

```console
python -m pytest tests_site/test_source.py
python -m pytest tests_site/test_authoring.py
zensical build --clean --strict
python -m pytest tests_site/test_artifact.py
python -m playwright install chromium
npm install --prefix /tmp/pydaq-docs --no-save axe-core@4.10.3
PYDAQ_AXE_JS=/tmp/pydaq-docs/node_modules/axe-core/axe.min.js python -m pytest tests_site/test_browser.py
```

The browser test suite checks six viewport widths, two color schemes, links, clipboard behavior, search, initial transfer budget and accessibility. Set `PYDAQ_SCREENSHOTS` to a directory outside `docs/` for full-page screenshots. Set `PYDAQ_SITE_DIR` only when checking a different built artifact. Review desktop, tablet and mobile layouts in both themes before publishing. The workflow runs three mobile Lighthouse audits and enforces the median performance, accessibility, best-practices and SEO budgets. The published artifact must pass all gates.

## Adding a page

Create a Markdown file under `docs/` with a unique title and meaningful description:

```markdown
---
title: A new experiment
description: Describe the experiment, hardware requirements and the expected result for a new PYDAQ workflow.
---
# A new experiment

Explain the objective, requirements, steps and expected results. Link related guides.
```

Add an entry in `mkdocs.yml` and use relative Markdown links. Provide image alt text; use short, controlled videos with `preload="none"` and a poster instead of large autoplay GIFs. Never put personal data, unpublished experiment data, credentials, private drafts or local machine details in `docs/`. Keep legacy public routes and heading fragments intact. The existing GUI screenshots and demonstrations were inherited from earlier documentation. Known paths detected in still images have been masked; a complete visual privacy review of images and video is required before any new publication.

## Publishing and rollback

Pull requests validate the site without deploying. Pushes to `main` that touch documentation files automatically deploy the validated Pages artifact once all gates (`tests_site`, `zensical build --strict`, `axe-core`, and Lighthouse) pass. A maintainer can also trigger a manual redeploy from `main` via **Actions -> Documentation -> Run workflow**. Non-`main` branches never deploy.

No DNS change is needed. Verify HTTPS, the root, search, key legacy pages, sitemap and canonical URLs after publishing. To roll back, revert the site-only changes with the maintainer's authorization and rerun the validation and authorized deployment; do not edit generated files or rewrite repository history. Preserve the previous validated artifact for comparison.

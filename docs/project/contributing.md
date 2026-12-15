---
title: Contribute and get support
description: Learn how to report PYDAQ issues, contribute documentation or examples, build the site locally and find licensing information.
---
# Contribute and get support

PYDAQ is open source under the [BSD 3-Clause license](https://github.com/samirmartins/pydaq/blob/main/LICENSE). Contributions to code, experimental examples and documentation are welcome.

- Read the [contribution guide](https://github.com/samirmartins/pydaq/blob/main/CONTRIBUTING.md).
- Report unexpected behavior through [GitHub issues](https://github.com/samirmartins/pydaq/issues). Include your PYDAQ version, operating system, a minimal reproducible example and a sanitized error message. Do not share private paths or credentials.
- To contribute a guide, edit the relevant Markdown in `docs/` and add a navigation entry in `mkdocs.yml` for a new page. Keep existing URLs and headings stable.

## Preview documentation locally

From the repository root, in a separate Python environment:

```console
python -m pip install -r requirements-docs.txt
zensical serve
```

Build the production site with `zensical build --clean --strict`. Run the site checks before proposing changes; see the root `DOCUMENTATION.md` for details.

For academic work, [cite the JOSS article](../research/publications.md).

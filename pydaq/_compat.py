"""Migration notices for the experiment API."""

import warnings


def deprecated(old, new):
    warnings.warn(
        f"{old} is deprecated and will be removed in a future release. Use {new} instead.",
        DeprecationWarning,
        stacklevel=3,
    )

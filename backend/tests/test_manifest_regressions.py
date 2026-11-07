# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""Keep the pip and Poetry dependency floors in sync."""
from pathlib import Path


def test_aiohttp_floor_is_consistent_across_manifests():
    root = Path(__file__).parent.parent
    requirements = (root / 'requirements.txt').read_text()
    pyproject = (root / 'pyproject.toml').read_text()
    assert 'aiohttp>=3.13.3' in requirements
    assert 'aiohttp = ">=3.13.3"' in pyproject

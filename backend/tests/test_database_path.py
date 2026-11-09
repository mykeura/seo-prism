# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-SEO-Prism-Commercial
# SPDX-FileCopyrightText: 2026 Miguel Euraque (mykeura)

"""The default database path is anchored to backend/, not the cwd.

Historic bug: Database() opened the relative path 'scans.db', so the CLI,
API and MCP server each read a different history depending on where the
process was launched, and an unwritable cwd crashed at connect time.
"""
import os

from database import DEFAULT_DB_PATH, Database


class TestResolvePath:
    def test_default_is_next_to_database_py(self, tmp_path, monkeypatch):
        monkeypatch.delenv('SEO_PRISM_DB_PATH', raising=False)
        monkeypatch.chdir(tmp_path)

        resolved = Database.resolve_path(None)

        assert resolved == os.path.join(
            os.path.dirname(os.path.abspath(
                os.path.join(os.path.dirname(__file__), '..', 'database.py'))),
            'scans.db')
        assert os.path.isabs(resolved)

    def test_env_var_wins_over_default(self, tmp_path, monkeypatch):
        monkeypatch.setenv('SEO_PRISM_DB_PATH', str(tmp_path / 'env.db'))

        assert Database.resolve_path(None) == str(tmp_path / 'env.db')

    def test_explicit_arg_wins_over_env(self, tmp_path, monkeypatch):
        monkeypatch.setenv('SEO_PRISM_DB_PATH', str(tmp_path / 'env.db'))

        assert Database.resolve_path(str(tmp_path / 'arg.db')) == \
            str(tmp_path / 'arg.db')

    def test_blank_env_is_ignored(self, tmp_path, monkeypatch):
        monkeypatch.setenv('SEO_PRISM_DB_PATH', '   ')

        assert Database.resolve_path(None) == DEFAULT_DB_PATH

    def test_memory_db_still_works(self, monkeypatch):
        monkeypatch.delenv('SEO_PRISM_DB_PATH', raising=False)
        db = Database(':memory:')
        try:
            assert db.db_path == ':memory:'
        finally:
            db.close()

"""Shared test fixtures: throwaway-schema DB fixtures and the skip-by-fixture-name hook.

CONVENTIONS.md §10: DB tests run against a fresh Postgres schema
(`advisordesk_test_<hex8>`), migrated to head through the production engine
factory (`app.db.make_engine`) and Alembic, then dropped on teardown. When
`TEST_DATABASE_URL` is unset, any test that requests `tmp_engine` or
`db_session` is skipped **by fixture name** in collection — a skip is
recorded (visible in `-q` output), never a silent omission.
"""

from __future__ import annotations

import os
import secrets
import sys
import types
from collections.abc import Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.command import upgrade
from alembic.config import Config
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.db import make_engine, make_session_factory

# Fixture names that require a real database — a test requesting either one
# is skipped (not silently dropped) when TEST_DATABASE_URL is unset.
_DB_FIXTURE_NAMES = {"tmp_engine", "db_session"}

_ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"
_ALEMBIC_SCRIPT_LOCATION = Path(__file__).resolve().parent.parent / "alembic"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip DB-fixture tests when `TEST_DATABASE_URL` is unset (CONVENTIONS.md §10).

    Skips **by fixture name** rather than by test module/marker, so any
    present or future test that merely requests `tmp_engine`/`db_session`
    is covered automatically.
    """
    if os.environ.get("TEST_DATABASE_URL"):
        return
    skip_no_db = pytest.mark.skip(reason="TEST_DATABASE_URL not set")
    for item in items:
        if _DB_FIXTURE_NAMES.intersection(getattr(item, "fixturenames", ())):
            item.add_marker(skip_no_db)


class _BlockedTextEmbedding:
    """Stand-in for `fastembed.TextEmbedding` that fails loudly instead of loading a model."""

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise RuntimeError(
            "conftest guard: a test tried to load the real fastembed model (a ~100 MB download on "
            "a fresh runner). Select a non-local embedder (EMBEDDING_PROVIDER=openai), inject a "
            "stub `fastembed` via monkeypatch.setitem(sys.modules, ...), or mark the test "
            "@pytest.mark.real_fastembed."
        )


@pytest.fixture(autouse=True)
def _block_real_fastembed(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make constructing the real bge-small model inside the suite raise a clear error.

    `EMBEDDING_PROVIDER` now defaults to `local`, so any test that builds an embedder from bare
    `Settings()` would otherwise download/load the real ONNX model (it passes only on a warm
    cache). Mirrors `tests/test_main_guard.py`'s intent. Tests that stub fastembed override this
    entry with their own `monkeypatch.setitem(sys.modules, "fastembed", ...)`; a test that truly
    needs the real model opts in with `@pytest.mark.real_fastembed`.
    """
    if request.node.get_closest_marker("real_fastembed"):
        return
    # Both import paths: `from fastembed import TextEmbedding` and the direct submodule path
    # `from fastembed.text.text_embedding import TextEmbedding` (which would otherwise reach the
    # real class if the real package was imported earlier in the process).
    for name in ("fastembed", "fastembed.text.text_embedding"):
        guard = types.ModuleType(name)
        guard.TextEmbedding = _BlockedTextEmbedding  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, name, guard)


def _require_database_url() -> str:
    """Return `TEST_DATABASE_URL`, or skip the current test if it is unset."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    return url


@pytest.fixture
def tmp_engine() -> Iterator[Engine]:
    """A `sqlalchemy.Engine` bound to a throwaway Postgres schema, migrated to head.

    Creates schema `advisordesk_test_<hex8>`, runs `alembic upgrade head`
    into it (via `alembic.command.upgrade`, programmatically — faster than a
    subprocess) using the production engine factory, yields an engine
    pinned to that schema, then drops the schema (CONVENTIONS.md §10).
    """
    database_url = _require_database_url()
    schema = f"advisordesk_test_{secrets.token_hex(4)}"

    admin_engine = make_engine(database_url)
    with admin_engine.begin() as conn:
        conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    admin_engine.dispose()

    # Everything from here on runs against a schema that now exists, so
    # teardown (schema drop) must be unconditional — a migration failure
    # must not leak the schema.
    try:
        alembic_cfg = Config(str(_ALEMBIC_INI))
        alembic_cfg.set_main_option("script_location", str(_ALEMBIC_SCRIPT_LOCATION))
        # Pin the URL explicitly rather than letting env.py re-resolve it from
        # DATABASE_URL/TEST_DATABASE_URL — if a developer has DATABASE_URL
        # exported too, re-resolution would connect Alembic to the wrong
        # database with a version_table_schema that only exists on this one.
        #
        # `Config` is configparser-backed, which treats a bare `%` as the
        # start of an interpolation token (`%(name)s`) — a percent-encoded
        # password (routine for Supabase, the default target, e.g. `%40` for
        # `@`) would otherwise raise on `set_main_option`/`get_main_option`.
        # Doubling it to `%%` is configparser's own escape sequence;
        # `get_main_option` (called internally when Alembic reads the URL
        # back) de-interpolates it back to a single `%`.
        alembic_cfg.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
        previous_migrate_schema = os.environ.get("MIGRATE_SCHEMA")
        os.environ["MIGRATE_SCHEMA"] = schema
        try:
            upgrade(alembic_cfg, "head")
        finally:
            if previous_migrate_schema is None:
                os.environ.pop("MIGRATE_SCHEMA", None)
            else:
                os.environ["MIGRATE_SCHEMA"] = previous_migrate_schema

        engine = make_engine(database_url, schema=schema)
        try:
            yield engine
        finally:
            engine.dispose()
    finally:
        admin_engine = make_engine(database_url)
        with admin_engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()


@pytest.fixture
def db_session(tmp_engine: Engine) -> Iterator[Session]:
    """A `Session` bound to `tmp_engine`, closed after the test."""
    session_factory = make_session_factory(tmp_engine)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()

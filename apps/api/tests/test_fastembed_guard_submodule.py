"""Pins the conftest fastembed guard's submodule path.

The autouse guard stubs both `fastembed` and `fastembed.text.text_embedding`, so a test that
imports `TextEmbedding` from the direct submodule path gets the blocked stand-in, not the real
model class (which would otherwise be reachable if the real package was imported earlier).
"""

import pytest


def test_submodule_import_gets_the_conftest_guard() -> None:
    from fastembed.text.text_embedding import TextEmbedding

    with pytest.raises(RuntimeError, match="conftest guard"):
        TextEmbedding()

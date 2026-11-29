"""RED (claude-default, test-author): Claude chat + local embeddings are the DEFAULTS; the
OpenAI/NVIDIA path stays as an explicit, opt-in fallback.

Pins four things, all DB-less:
- bare `Settings()` resolves to anthropic / local / haiku chat / sonnet judge / 0.65 threshold;
- an explicit openai/openai pair still resolves to the old gpt defaults and 0.5 threshold;
- `.env.example`'s ACTIVE lines are the Claude/local setup (fallback lines are commented out)
  and build a valid Settings;
- `missing_api_key_errors` on a non-dev default Settings names only ANTHROPIC_API_KEY.

Env isolation: every relevant var is stripped via monkeypatch and Settings is built with
`_env_file=None`. Only dummy keys are used.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.boot_checks import missing_api_key_errors
from app.config import Settings

_ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"

_ENV_VARS = (
    "LLM_PROVIDER",
    "JUDGE_PROVIDER",
    "EMBEDDING_PROVIDER",
    "CHAT_MODEL",
    "JUDGE_MODEL",
    "LLM_BASE_URL",
    "EMBEDDING_MODEL",
    "SIMILARITY_THRESHOLD",
    "OPENAI_API_KEY",
    "NVIDIA_API_KEY",
    "ANTHROPIC_API_KEY",
    "CLAUDE_API_KEY",
    "ENVIRONMENT",
    "SESSION_SECRET",
)


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def _uncommented_env_example() -> dict[str, str]:
    values: dict[str, str] = {}
    for raw in _ENV_EXAMPLE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


# --- new defaults ---------------------------------------------------------------------------


def test_bare_settings_default_providers_are_anthropic_and_local() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.llm_provider == "anthropic"
    assert s.embedding_provider == "local"


def test_bare_settings_default_models_are_haiku_chat_and_sonnet_judge() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.effective_judge_provider == "anthropic"
    assert s.chat_model == "claude-haiku-5-5"
    # DESIGN D7: the judge must be stronger than the answerer.
    assert s.judge_model == "claude-sonnet-5-5"


def test_bare_settings_default_similarity_threshold_is_local_value() -> None:
    assert Settings(_env_file=None).similarity_threshold == 0.65  # type: ignore[call-arg]


# --- fallback intact ------------------------------------------------------------------------


def test_explicit_openai_fallback_keeps_old_defaults() -> None:
    s = Settings(
        llm_provider="openai",
        embedding_provider="openai",
        openai_api_key="sk-test-dummy",
        _env_file=None,
    )
    assert s.chat_model == "gpt-5.4-mini"
    assert s.judge_model == "gpt-5.4"
    assert s.similarity_threshold == 0.5


# --- .env.example ---------------------------------------------------------------------------


def test_env_example_active_providers_are_anthropic_and_local() -> None:
    active = _uncommented_env_example()
    assert active.get("LLM_PROVIDER") == "anthropic"
    assert active.get("EMBEDDING_PROVIDER") == "local"


def test_env_example_has_no_active_openai_fallback_lines() -> None:
    active = _uncommented_env_example()
    for key in ("SIMILARITY_THRESHOLD", "OPENAI_API_KEY", "LLM_BASE_URL", "EMBEDDING_MODEL"):
        assert key not in active, f"{key} must be commented out (fallback block)"
    for key in ("CHAT_MODEL", "JUDGE_MODEL"):
        assert not active.get(key, "").startswith("gpt-"), f"{key} must not be an active gpt id"
    assert not any(v.startswith("gpt-") for v in active.values())


def test_env_example_active_values_build_valid_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key, value in _uncommented_env_example().items():
        if key.endswith("_API_KEY"):
            value = "sk-test-dummy"
        elif key == "SESSION_SECRET":
            value = "test-session-secret"
        if value == "":
            continue  # blank template slots stay unset, as in a fresh dev checkout
        monkeypatch.setenv(key, value)
    s = Settings(_env_file=None)  # type: ignore[call-arg]  # must not raise a model-family error
    assert s.llm_provider == "anthropic"
    assert s.embedding_provider == "local"
    assert s.chat_model == "claude-haiku-5-5"
    assert s.similarity_threshold == 0.65


# --- boot checks ----------------------------------------------------------------------------


def test_missing_key_errors_name_only_anthropic_under_defaults() -> None:
    s = Settings(environment="production", _env_file=None)  # type: ignore[call-arg]
    errors = missing_api_key_errors(s)
    assert len(errors) == 1
    assert "ANTHROPIC_API_KEY" in errors[0]
    assert not any("OPENAI_API_KEY" in e for e in errors)

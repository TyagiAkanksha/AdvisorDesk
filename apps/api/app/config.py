"""Typed application settings — the single config surface (CONVENTIONS.md §7).

PRD §9 defines the full env-var roster and defaults; every later task reads
configuration through `Settings` rather than `os.environ` directly.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

# P7 remediation (fresh-review F2): each provider's own well-known default `llm_base_url` —
# used ONLY to detect the one unambiguous misconfiguration shape (an operator flipped
# `llm_provider` but left `llm_base_url` at the OTHER provider's default), never to validate a
# legitimate custom/self-hosted OpenAI-compatible endpoint. Mirrors the literal values already
# documented on `llm_base_url`'s own field docstring below.
_PROVIDER_DEFAULT_BASE_URLS: dict[str, str] = {
    "openai": "https://api.openai.com/v1",
    "nvidia": "https://integrate.api.nvidia.com/v1",
}


_ANTHROPIC_DEFAULT_CHAT_MODEL = "claude-haiku-5-5"
# DESIGN D7: the eval judge must be STRONGER than the answerer (Haiku), so the Anthropic judge
# default is Sonnet. The adapters send no temperature/top_p/top_k, which Claude rejects.
_ANTHROPIC_DEFAULT_JUDGE_MODEL = "claude-sonnet-5-5"
# bge-small scores off-domain questions 0.52-0.77, so OpenAI's 0.5 would never refuse.
_LOCAL_DEFAULT_SIMILARITY_THRESHOLD = 0.65


def _check_model_family(setting: str, model: str, provider: str) -> None:
    """Reject a model name whose family contradicts `provider` (fail fast at boot)."""
    lowered = model.strip().lower()
    if provider == "anthropic" and lowered.startswith("gpt-"):
        raise ValueError(
            f"{setting}={model!r} is an OpenAI model but its provider is anthropic; "
            f"set {setting.upper()} to a claude-* model or leave it unset."
        )
    if provider != "anthropic" and lowered.startswith("claude-"):
        raise ValueError(
            f"{setting}={model!r} is a Claude model but its provider is {provider}; "
            f"set the provider to anthropic or {setting.upper()} to a matching model."
        )


class Settings(BaseSettings):
    """Application configuration sourced from environment variables (PRD §9).

    Field names are the lower-cased env-var names; pydantic-settings matches
    them case-insensitively by default, so `DATABASE_URL` populates
    `database_url` with no extra configuration.

    `Settings()` must succeed with **zero** environment variables set
    (CONVENTIONS.md §5) — this is what lets `create_app()` build a DB-less
    app for tests and the OpenAPI baseline export. `database_url` therefore
    defaults to `""` rather than being a required field; `app/main.py` is
    the only place that enforces it is non-empty before wiring a real
    engine.

    `nvidia_api_key`/`google_client_secret`/`session_secret`/`database_url`
    are `SecretStr` (phase-2 task-01 Settings hardening; `database_url`
    added in the phase-2 final review, finding C-5 — a Postgres DSN embeds
    the connection password, e.g. `postgresql://user:pw@host/db`, so a naive
    `repr(Settings(...))`/structured-log line leaked it exactly like the
    other three) so a naive `repr(Settings(...))` — e.g. via structured
    logging — never leaks a secret value; call sites read the plaintext via
    `.get_secret_value()`. Empty-string defaults become `SecretStr("")`,
    preserving the zero-env-vars constructibility guarantee above.

    `nvidia_api_key` (v1.5; phase-3 task-02) replaces the earlier
    `openai_api_key` field name: PRD §7.2 pins the NVIDIA NIM
    OpenAI-compatible endpoint (`https://integrate.api.nvidia.com/v1`,
    `NVIDIA_API_KEY`) as the live chat-completion/embedding provider, not
    OpenAI itself — `app.rag.embeddings.OpenAICompatibleEmbedder` talks to
    it via the `openai` SDK purely because that SDK speaks the compatible
    wire protocol, hence the class name staying provider-neutral while the
    settings field name reflects the actual provider.

    `llm_provider`/`openai_api_key` (v1.6; task 6R-14 — production-outage
    remediation) reintroduce a real provider switch: both NVIDIA NIM models
    this app was pinned to (`nvidia/nv-embedqa-e5-v5` embeddings,
    `meta/llama-3.1-8b-instruct` chat) went end-of-life (410 Gone) on
    2026-08-25/26, so OpenAI became the live provider (PRD §7.2
    v1.6); v1.9 (2026-11-28) then made Claude (`llm_provider="anthropic"`) with local embeddings
    (`embedding_provider="local"`) the default and OpenAI/NVIDIA the opt-in fallback.
    `llm_provider: Literal["openai", "nvidia", "anthropic"]` selects which
    credential field `llm_api_key` (below) resolves to; `nvidia_api_key`
    stays in place, unchanged, as the back-compat/future-re-enable branch —
    it is never removed, only no longer the default (nor is `openai_api_key`).
    """

    nvidia_api_key: SecretStr = SecretStr("")
    # v1.6 (task 6R-14): OpenAI's own API key; since v1.9 only the opt-in fallback credential.
    # Empty-`SecretStr` default and repr-hiding mirror every other secret
    # field, `nvidia_api_key` included.
    openai_api_key: SecretStr = SecretStr("")
    # Anthropic (Claude) credential — used when `llm_provider="anthropic"` and by an Anthropic eval
    # judge (`effective_judge_provider == "anthropic"`, which can be set apart from the chat
    # provider via `judge_provider`). The field name is in the choices so
    # `Settings(anthropic_api_key=...)` works; `CLAUDE_API_KEY` is the name the repo's `.env`
    # already uses.
    anthropic_api_key: SecretStr = Field(
        default=SecretStr(""),
        validation_alias=AliasChoices("anthropic_api_key", "ANTHROPIC_API_KEY", "CLAUDE_API_KEY"),
    )
    database_url: SecretStr = SecretStr("")
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    session_secret: SecretStr = SecretStr("")
    admin_emails: str = ""

    # v1.6 (task 6R-14): which provider `llm_api_key`/the embedding+chat/agent
    # clients resolve to. Defaults to `"anthropic"` (Claude; v1.9, 2026-11-28);
    # `"openai"` is the opt-in fallback (both NVIDIA NIM models this app was originally pinned to
    # are end-of-life, 410 Gone, 2026-08-25/26; PRD §7.2 v1.6 amendment). `"nvidia"` stays
    # selectable as a back-compat/future-re-enable branch (a 2048-dim NVIDIA embedding model
    # exists but would need a migration + full corpus re-embed — deliberately deferred, not
    # ruled out).
    llm_provider: Literal["openai", "nvidia", "anthropic"] = "anthropic"

    # Output-token cap sent by the Anthropic chat/agent/judge adapters (env LLM_MAX_TOKENS).
    llm_max_tokens: int = Field(default=2048, gt=0)

    # Claude effort level sent as `output_config.effort` (env LLM_EFFORT).
    llm_effort: Literal["low", "medium", "high", "xhigh", "max"] = "low"

    # Which provider embeds text. Independent of `llm_provider` because Anthropic has no
    # embeddings API: the default `"local"` embeds in-process (`app.rag.local_embeddings`, no key
    # needed); `"openai"`/`"nvidia"` are the opt-in fallback.
    embedding_provider: Literal["openai", "nvidia", "local"] = "local"
    # `embedding_provider="local"` settings (fastembed/ONNX). The model's vectors are
    # zero-padded up to `embedding_dimensions`.
    local_embedding_model: str = "BAAI/bge-small-en-v1.5"
    local_embedding_query_prefix: str = "Represent this sentence for searching relevant passages: "
    local_embedding_cache_dir: str | None = None
    # True = never touch the network for the model (cache must already hold it).
    local_embedding_offline: bool = False
    local_embedding_threads: int = Field(default=2, gt=0)

    # OpenAI-compatible base URL (PRD §7.2). Defaults to OpenAI's own
    # endpoint (v1.6); pointed at NVIDIA NIM's compatible endpoint
    # (`https://integrate.api.nvidia.com/v1`) when `llm_provider="nvidia"`.
    # Config-only so a provider swap never touches code.
    llm_base_url: str = "https://api.openai.com/v1"
    # `text-embedding-3-small` (PRD §7.2, v1.6) — controller-verified live:
    # `dimensions=1024` returns exactly 1024-dim vectors, a drop-in for the
    # existing `chunks.embedding vector(1024)` column (no migration). Unlike
    # the earlier NVIDIA model, OpenAI's embedding model is symmetric — the
    # `input_type` asymmetry (`app.rag.embeddings.embed_texts`) is now
    # NVIDIA-branch-specific.
    embedding_model: str = "text-embedding-3-small"
    # The model's output vector width (PRD §7.2) — also the
    # `chunks.embedding` pgvector column's dimension (migration 0002); a
    # provider/model swap with a different width updates this one value and
    # its matching Alembic migration together. Unchanged by the v1.6
    # provider swap: `text-embedding-3-small@1024` is a drop-in for the
    # prior `nvidia/nv-embedqa-e5-v5@1024`.
    embedding_dimensions: int = 1024

    # Chat-completion model for the client assistant's answer synthesis (PRD
    # §7.5) and the admin agent loop (§5.4) — both talk to the same
    # OpenAI-compatible endpoint (`llm_base_url` above). `gpt-4o-mini` (PRD
    # §7.2, v1.6) — controller-verified live: responds and supports
    # tool-calling (the admin agent needs it).
    #
    # Phase-9 task-05d brief, ruling 3 (owner decision 2026-09-13, after the controller probed the
    # account): switched to `gpt-5.4-mini`. The newer `gpt-5.6-terra`/`-luna`/`-sol` and
    # `gpt-5`/`gpt-5.5` families REJECT `temperature=0` ("Only the default (1) value is
    # supported"), which would end the reproducibility story the whole eval phase rests on
    # (`OpenAICompatibleChatLLM.stream_answer` below pins `temperature=0`); `gpt-5.4-mini` accepts
    # it, answers in ~0.8s on this account (same as `gpt-4o-mini`), and cites `[n]` per sentence.
    # Rate limits are the other win: `gpt-4o`/`gpt-4o-mini` are capped at 30,000 TPM on this
    # account (the ceiling that killed three harness runs with 429s) against 200,000 TPM for
    # `gpt-5.4-mini`. `CHAT_MODEL` env-overridable per PRD §9 so a provider swap never touches
    # code.
    chat_model: str = "gpt-5.4-mini"

    # DESIGN D7 (2026-09-12): recorded eval numbers are judged by a STRONGER model than the
    # answerer (`chat_model`) — a same-family caveat the human-labelled scorecard (task 08)
    # covers.
    #
    # Phase-9 task-05d brief, ruling 3 (owner decision 2026-09-13): switched from `gpt-4o` to
    # `gpt-5.4` for the same reason as `chat_model` above — `gpt-5.4` accepts `temperature=0`
    # (unlike `gpt-5.6-terra`/`-luna`/`-sol`/`gpt-5`/`gpt-5.5`, which reject an explicit
    # temperature outright on this account) and carries a 500,000 TPM ceiling against
    # `gpt-4o`'s 30,000 TPM. Judges in ~1.1s on this account. Zero-env constructible like every
    # other setting (CONVENTIONS.md §5).
    judge_model: str = "gpt-5.4"
    # Which provider runs the eval judge. None = follow `llm_provider`. Set `openai` (with
    # JUDGE_MODEL=gpt-5.4) to keep scores comparable to baselines while chat runs on Claude.
    judge_provider: Literal["openai", "nvidia", "anthropic"] | None = None

    # Phase-9 task-05d brief, ruling 4 (owner decision 2026-09-13): the judge's sampling
    # temperature, independently overridable from the answerer's — the answerer stays hard-pinned
    # at `temperature=0` in `OpenAICompatibleChatLLM.stream_answer`, since only the judge has a
    # genuine cross-check use for a model that forbids an explicit temperature (re-judging the
    # same labels with e.g. `gpt-5.6-terra`). `0.0` is the default so every existing recorded
    # judge call is unchanged (deterministic verdicts); `None` means "omit the `temperature`
    # request parameter entirely" — required for a model that only accepts its own default
    # sampling temperature, and it makes that judge run non-deterministic by definition. Zero-env
    # constructible (CONVENTIONS.md §5).
    judge_temperature: float | None = 0.0

    # Fix wave D1 (t03 review, the 30k-TPM incident's proper fix): a DEDICATED retry budget for
    # the judge client, rather than reusing `embedding_max_retries` below. Task 09's incident
    # (global-constraints.md) needed `EMBEDDING_MAX_RETRIES=12` as an env override on every judge
    # harness run to survive the org's 30,000-TPM ceiling on the (now-retired) `gpt-4o` judge —
    # borrowing a SETTING NAMED FOR EMBEDDINGS to fix a JUDGE rate-limit problem, discoverable only
    # by reading the CLI's own source. `judge_max_retries` gives the judge client its own,
    # correctly-named knob, defaulting to the same `12` the incident already established as
    # sufficient headroom (`gpt-5.4`'s 500,000-TPM ceiling has since removed the pressure that
    # made this urgent, but the setting is the right fix regardless). Zero-env constructible
    # (CONVENTIONS.md §5); `OpenAIJudge.from_settings` uses this instead of
    # `embedding_max_retries`.
    judge_max_retries: int = 12

    # Not part of the PRD §9 env roster (phase-3 task-02 review round 1,
    # finding I1): the `openai` SDK's own defaults for an unconfigured
    # client are `read=600s` with `max_retries=2` (3 attempts total) — since
    # `app.rag.pipeline.EmbeddingChunkPipeline` calls the embedder inside the
    # same DB transaction it's about to `flush()` into (PRD §4 atomicity),
    # those defaults would hold that write transaction open for up to ~30
    # minutes on a stalled/misbehaving provider. `embedding_timeout_seconds`
    # bounds a single embedding request/attempt; `embedding_max_retries`
    # bounds how many times the SDK retries a failed one. Config-only (PRD
    # §7.2 "a provider swap never touches code") so a real deployment can
    # tighten both without a code change — phase-4's query-embedding path
    # (same `Embedder`, on the public chat request path where first-token
    # latency matters) may reuse a lower `embedding_timeout_seconds` than
    # publish-time bulk embedding needs.
    embedding_timeout_seconds: float = 30.0
    embedding_max_retries: int = 2

    # Not part of the PRD §9 env roster: the real `HttpxGoogleOAuthClient`
    # (app.auth.oauth, phase-2 task-01) needs a fixed, Google-console-
    # registered callback URL to exchange a code — this is that URL. Empty
    # by default so `Settings()`/`create_app()` stay zero-env-var
    # constructible; only a real deployment sets it.
    google_redirect_uri: str = ""

    # Also not part of the PRD §9 env roster: the minimal signal
    # `app.auth.sessions.issue_cookie` needs to decide the session cookie's
    # `Secure` flag ("Secure when not dev" — task-01 brief). Defaults to
    # `"development"` so local `docker compose up`/tests (plain HTTP) get a
    # cookie that actually round-trips; a real deployment sets
    # `ENVIRONMENT=production`.
    environment: str = "development"

    # Also not part of the PRD §9 env roster (phase-2 task-01 review M8
    # resolution, amended before task-04): the admin SPA's origin.
    # `app.routes.auth_routes.auth_callback` 303-redirects here on success
    # so the browser lands back in the admin app after Google sign-in
    # instead of dead-ending on a bodyless response on the API's own
    # origin. Defaults to the local admin dev server so
    # `Settings()`/`create_app()` stay zero-env-var constructible; a real
    # deployment sets `ADMIN_APP_URL` to the admin app's real origin.
    admin_app_url: str = "http://localhost:3001"

    # Implementation trap: pydantic-settings JSON-decodes "complex" field
    # types (list[str], dict, ...) from their env-var string BEFORE
    # validation, and raises on a bare comma-separated value like
    # "http://a,http://b" (it is not valid JSON). So this stays a plain
    # `str` field, parsed by hand via the `cors_origin_list` property below.
    cors_origins: str = ""

    # Retuned 0.35 -> 0.5 on 2026-09-06 for the OpenAI text-embedding-3-small
    # provider (PRD §7.3). Measured over seed/eval_questions.yaml against the live
    # corpus: answerable questions score top-similarity 0.645-0.806, unanswerable
    # 0.356-0.403 — a clean gap. The old 0.35 sat BELOW the unanswerable max, so
    # off-topic questions surfaced a spurious chunk (a citation on a refusal); 0.5
    # is centred in the gap (~0.1 margin each side) so answerable keep all their
    # chunks and unanswerable retrieve nothing. Env-configurable.
    similarity_threshold: float = 0.5
    rate_limit_per_min: int = 10
    rate_limit_per_day: int = 50
    session_create_per_day: int = 20
    mcp_http_enabled: bool = False

    # Not part of the PRD §9 env roster: default lifetime for a freshly-minted MCP bearer token
    # (phase-6 remediation task-09, WR-02 residual, migration 0006). `scripts/mint_mcp_token.py
    # ::mint` stamps `expires_at = now() + mcp_token_ttl_days` on every fresh mint; a pre-existing
    # token (minted before migration 0006 ever ran) keeps its `NULL` expires_at — "no expiry" —
    # regardless of this value. 90 days is a sane default for a long-lived connector credential
    # (PRD §3) without being effectively permanent; `MCP_TOKEN_TTL_DAYS` overrides it per
    # deployment.
    mcp_token_ttl_days: int = 90

    # mcp-oauth plan, task-01: an OAuth 2.1 authorization server co-hosted with the existing
    # `/api/v1/mcp` endpoint (docs/plans/mcp-oauth/DESIGN.md §"Token & data model"). All six
    # fields are zero-env-var constructible (CONVENTIONS.md §5); `oauth_issuer_url` is validated
    # below and `mcp_resource_url` (the property further down) derives the canonical MCP resource
    # URI from it.
    oauth_issuer_url: str = "http://localhost:8000"
    oauth_access_token_ttl_minutes: int = 60
    oauth_refresh_token_ttl_days: int = 30
    oauth_auth_code_ttl_seconds: int = 60
    oauth_rate_limit_per_min: int = 30
    oauth_max_clients: int = 200

    @field_validator("oauth_issuer_url")
    @classmethod
    def _validate_oauth_issuer_url(cls, value: str) -> str:
        """`oauth_issuer_url` must be a full `http://`/`https://` URL (mcp-oauth task-01).

        Every OAuth metadata document (`.well-known/oauth-authorization-server`, the RFC 8707
        resource indicator on minted tokens) is built by string-composing onto this value —
        `mcp_resource_url` below does exactly that — so a bare hostname or a relative path would
        silently produce a malformed URI everywhere downstream instead of failing loudly here.

        Strips leading/trailing whitespace first — mirrors this same file's other defensive
        normalizers (`is_dev`'s `self.environment.strip().lower()`, `admin_email_set`'s
        `email.strip().lower()`) — so a hand-edited `.env` value with a stray trailing space (a
        known local gotcha in this repo) is rejected/accepted on its real content, not on
        whitespace. Then strips ALL trailing slashes (final fix round 1, F-14: `removesuffix("/")`
        stripped only one, so a doubled `https://host//` still composed into an accidental
        `//api/v1/mcp` — `rstrip("/")` closes that) so a copy-pasted issuer URL with a trailing
        `/` (however many) doesn't compose into an accidental extra slash.

        mcp-oauth task-03 fix round 1 (review finding M-3, defence-in-depth): after stripping the
        ends, rejects any REMAINING whitespace/control character anywhere in the value — `.strip()`
        alone only trims the two ends, so an embedded `\r\n` (or any other interior whitespace)
        would otherwise survive validation and later be emitted verbatim into the RFC 9728
        `WWW-Authenticate` response header (`app.auth.oauth_discovery.www_authenticate_challenge`,
        `app.mcp.server._auth_required`) and the `.well-known/oauth-*` metadata documents. This
        value is operator-supplied deployment config, not attacker-reachable, and h11/uvicorn
        already reject CR/LF in header values at the wire layer — so this is defence-in-depth, not
        a fix for a reachable vulnerability — but a bad `OAUTH_ISSUER_URL` should fail loudly at
        startup rather than silently propagate into every OAuth-related response.

        Raises:
            ValueError: `value` doesn't start with `http://` or `https://`, or contains any
                whitespace/control character after the ends are stripped — surfaces to the caller
                as a pydantic `ValidationError` with `errors()[0]["type"] == "value_error"`.
        """
        value = value.strip()
        if not (value.startswith("http://") or value.startswith("https://")):
            raise ValueError(
                f"oauth_issuer_url must start with http:// or https://, got {value!r}."
            )
        if any(char.isspace() for char in value):
            raise ValueError(f"oauth_issuer_url must not contain whitespace, got {value!r}.")
        return value.rstrip("/")

    @model_validator(mode="after")
    def _apply_provider_model_defaults_and_guard(self) -> Settings:
        """Provider-aware model/threshold defaults plus a fail-fast family guard.

        `similarity_threshold` defaults to 0.65 (not 0.5) under `embedding_provider="local"`:
        bge-small scores off-domain questions higher than OpenAI does. An explicit value wins.

        The fields keep their gpt defaults; when the value was not explicitly supplied (kwarg OR
        env, i.e. absent from `model_fields_set`) and the governing provider is Anthropic, the
        default becomes `claude-haiku-5-5` (chat) / `claude-sonnet-5-5` (judge, DESIGN D7: stronger
        than the answerer). `chat_model` follows `llm_provider`; `judge_model`
        follows `effective_judge_provider`. An explicit value is never rewritten; a model family
        that contradicts its provider (claude-* under openai/nvidia, gpt-* under anthropic) is
        rejected. Messages name the setting only, never a credential.
        """
        explicit = set(self.model_fields_set)
        if "similarity_threshold" not in explicit and self.embedding_provider == "local":
            self.similarity_threshold = _LOCAL_DEFAULT_SIMILARITY_THRESHOLD
        if "chat_model" not in explicit and self.llm_provider == "anthropic":
            self.chat_model = _ANTHROPIC_DEFAULT_CHAT_MODEL
        if "judge_model" not in explicit and self.effective_judge_provider == "anthropic":
            self.judge_model = _ANTHROPIC_DEFAULT_JUDGE_MODEL
        self.model_fields_set.difference_update(
            {"chat_model", "judge_model", "similarity_threshold"} - explicit
        )
        _check_model_family("chat_model", self.chat_model, self.llm_provider)
        _check_model_family("judge_model", self.judge_model, self.effective_judge_provider)
        return self

    @model_validator(mode="after")
    def _warn_on_provider_base_url_mismatch(self) -> Settings:
        """P7 remediation (fresh-review F2): the provider "switch" is five independently-settable
        fields (`llm_provider`, `llm_base_url`, `embedding_model`, `chat_model`,
        `embedding_dimensions`) with nothing tying them together — flipping `llm_provider` alone
        does not touch the other four, so `llm_provider="nvidia"` with `llm_base_url` left at its
        OpenAI default boots clean and only fails opaquely at the first real request (a
        same-shape auth/format error from the wrong endpoint, task 6R-14's own outage class).

        Deliberately a WARNING, never a validation error: `llm_base_url`'s own field docstring
        allows an arbitrary OpenAI-compatible endpoint (a self-hosted proxy, a third-party
        gateway), so raising here would block a legitimate custom config this field explicitly
        supports — exactly the "don't block valid custom configs" constraint this check must
        respect. It fires ONLY when `llm_base_url` equals the OTHER provider's own well-known
        default (`_PROVIDER_DEFAULT_BASE_URLS`) — the one shape that is unambiguously a mistake
        (an operator flipped `llm_provider` and forgot the companion fields) — never for a
        custom/self-hosted URL, which by construction matches neither literal default.
        """
        if self.llm_provider == "anthropic":
            return self  # Anthropic uses its own SDK; `llm_base_url` is not consulted.
        other_provider = "nvidia" if self.llm_provider == "openai" else "openai"
        if self.llm_base_url == _PROVIDER_DEFAULT_BASE_URLS[other_provider]:
            logger.warning(
                "Settings: llm_provider=%s but llm_base_url=%s is the %s provider's own "
                "default — a provider swap usually also needs LLM_BASE_URL (and "
                "EMBEDDING_MODEL/CHAT_MODEL) updated to match llm_provider.",
                self.llm_provider,
                self.llm_base_url,
                other_provider,
            )
        return self

    @property
    def llm_api_key(self) -> SecretStr:
        """The credential for the active `llm_provider` (v1.6, task 6R-14).

        Returns `anthropic_api_key` for `"anthropic"` (the default),
        `openai_api_key` for `"openai"`, else `nvidia_api_key` — the ONE field
        `OpenAICompatibleEmbedder.from_settings`/`OpenAICompatibleChatLLM.
        from_settings`/`OpenAICompatibleAgentLLM.from_settings` all read,
        so a provider switch never touches which field a call site names.
        Returns the `SecretStr` itself, never the unwrapped plaintext — a
        naive caller that logs `settings.llm_api_key` instead of calling
        `.get_secret_value()` must not leak a real key, same as every other
        secret field.
        """
        if self.llm_provider == "anthropic":
            return self.anthropic_api_key
        if self.llm_provider == "openai":
            return self.openai_api_key
        return self.nvidia_api_key

    @property
    def embedding_api_key(self) -> SecretStr:
        """The credential for `embedding_provider` (never the Anthropic key)."""
        if self.embedding_provider == "local":
            return SecretStr("")
        if self.embedding_provider == "openai":
            return self.openai_api_key
        return self.nvidia_api_key

    @property
    def effective_embedding_model(self) -> str:
        """The embedding model in use: the local model under `local`, else `embedding_model`."""
        if self.embedding_provider == "local":
            return self.local_embedding_model
        return self.embedding_model

    @property
    def embedding_base_url(self) -> str:
        """Embedding endpoint: `llm_base_url` when it serves the same provider, else the
        embedding provider's own default (`""` for local: no endpoint)."""
        if self.embedding_provider == "local":
            return ""
        if self.embedding_provider == self.llm_provider:
            return self.llm_base_url
        return _PROVIDER_DEFAULT_BASE_URLS[self.embedding_provider]

    @property
    def effective_judge_provider(self) -> Literal["openai", "nvidia", "anthropic"]:
        """`judge_provider` when set, else `llm_provider`."""
        return self.judge_provider or self.llm_provider

    @property
    def judge_api_key(self) -> SecretStr:
        """The credential for the effective judge provider."""
        provider = self.effective_judge_provider
        if provider == "anthropic":
            return self.anthropic_api_key
        if provider == "openai":
            return self.openai_api_key
        return self.nvidia_api_key

    @property
    def judge_base_url(self) -> str:
        """`llm_base_url` when the judge shares the chat provider, else the judge provider's
        own default (only used by OpenAI-compatible judges)."""
        provider = self.effective_judge_provider
        if provider == self.llm_provider:
            return self.llm_base_url
        return _PROVIDER_DEFAULT_BASE_URLS.get(provider, self.llm_base_url)

    @property
    def cors_origin_list(self) -> list[str]:
        """The `cors_origins` env value split into an allowlist (PRD §9 CORS).

        Splits on comma, strips whitespace from each entry, and drops empty
        entries (a stray trailing comma or blank env var never produces a
        blank origin).
        """
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def admin_email_set(self) -> set[str]:
        """The `ADMIN_EMAILS` allowlist, parsed once (PRD §5.1/§9).

        Comma-separated, case-insensitively compared (email local/domain
        parts are conventionally treated case-insensitively) — mirrors
        `cors_origin_list`'s parsing shape.
        """
        return {email.strip().lower() for email in self.admin_emails.split(",") if email.strip()}

    @property
    def mcp_resource_url(self) -> str:
        """The canonical MCP resource URI, derived from `oauth_issuer_url` (mcp-oauth task-01).

        This is the RFC 8707 `resource` value every OAuth-issued (and, from this task on, every
        `scripts/mint_mcp_token.py`-minted) token targeting this MCP server is scoped to.
        """
        return f"{self.oauth_issuer_url}/api/v1/mcp"

    @property
    def is_dev(self) -> bool:
        """Whether `ENVIRONMENT` selects local-development defaults (task-01 brief).

        Anything other than `"production"` (case-insensitive) is treated as
        dev — the safer default when the var is unset entirely.
        """
        return self.environment.strip().lower() != "production"

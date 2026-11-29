# Suggestions

Enhancements and ideas noticed during implementation that are out of scope for the current task —
never scope expansion, always a follow-up note (PRD §11 implementer contract).

- Migrate `apps/api`'s dev dependency from `httpx` to `httpx2` for `fastapi.testclient.TestClient`
  — starlette 1.x deprecates `httpx` there (task-03); `httpx` stays for now since CONVENTIONS.md
  §9 names it explicitly and swapping it is a conventions-level change, not a task-scoped one.
- Make `infra/deploy/prod/fetch-secrets.sh` provider-aware: it still hard-requires the
  `/advisordesk/OPENAI_API_KEY` and `/advisordesk/NVIDIA_API_KEY` SSM params under `set -euo
  pipefail` (`:12`) while treating `ANTHROPIC_API_KEY` as optional (`:17-27`), the reverse of what
  the v1.9 defaults need (claude-default review).
- Enforce DESIGN D7 when models are set explicitly: warn or refuse a judge model equal to or weaker
  than the answerer (e.g. `CHAT_MODEL=claude-sonnet-5-5` with `JUDGE_MODEL` unset) (claude-default
  review).
- `compare_runs` / proposal acceptance (`app/services/eval_runs.py:381`,
  `app/services/proposals.py:262`) should refuse or flag comparisons across different
  answerer/judge/embedding models, so a Claude/local run is never silently compared with an
  OpenAI-era baseline in the same database (claude-default review).
- Fail loudly when the stored vectors were produced by a different embedder than the active one
  (e.g. local vectors are zero beyond dim 384, so a corpus with non-zero tail dims queried under
  `local`, or vice versa), such as after a half rollback that sets only `LLM_PROVIDER=openai`
  (claude-default review).
- Stale "OpenAI is the default" wording remains in the do-not-touch adapter docstrings
  `app/rag/embeddings.py:10-12, :101, :118`; fix in a later pass that may edit those modules
  (claude-default review).

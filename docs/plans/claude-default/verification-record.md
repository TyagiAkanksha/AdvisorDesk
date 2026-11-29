# Claude-default verification record (`claude-baseline-2026-11`)

Measurements taken for the v1.9 switch to Claude chat (`claude-haiku-5-5`) and in-process local
embeddings (`BAAI/bge-small-en-v1.5`) as the defaults. Two groundedness families (before and after
the eval-judge fix in this branch) and one three-run agent-suite family. Recorded 2026-11-29 (UTC).

## 1. Scope & environment

- **Provider/models** (`Settings()` preflight, printed by the run itself):

  ```
  preflight: anthropic claude-haiku-5-5 | judge anthropic claude-sonnet-5-5 | embed local BAAI/bge-small-en-v1.5 | threshold 0.65
  ```

  i.e. answerer `claude-haiku-5-5`, judge `claude-sonnet-5-5` (DESIGN D7: stronger than the
  answerer), local bge-small embeddings (384 dims zero-padded to the `vector(1024)` column),
  `similarity_threshold=0.65`, `retrieval_k=6`. All from the v1.9 defaults; no model was pinned by
  hand.
- **Code:** BEFORE family at `911609e` (the default flip); AFTER family at `e061795` (the final
  judge parser, t02 fix 2); agent suite at `911609e` (no agent/tool code changed after it).
- **Databases:** dedicated, throwaway databases on the local `advisordesk-test-db` container, each
  built fresh (`CREATE EXTENSION vector`, `alembic upgrade head`, `python -m app.seed`), never the
  dev or prod database. Seed report for every one of them, matching `rebaseline-2026-09`'s counts:

  ```
  seed_all: created=37 published=33 skipped=0 chunk_count=228
  ```

  - groundedness (both families): `advisordesk_claude_grounded`;
  - agent suite: `advisordesk_claude_agent1`, `…agent2`, `…agent3` (one fresh database per run,
    plus one `users` row, as in `phase-9-eval-data-loop/verification-record.md` §9a).
- **Why not `advisordesk_p9rebaseline`:** it no longer matches a fresh seed (39 rows / 224 chunks
  against a fresh seed's 37 / 228). September's one agent-suite run there
  (`agent-rebaseline-2026-09`) mutated it: `dollar-cost-averaging-basics` archived,
  `coverdell-esa-vs-529-plan-basics` published, the `hsa-triple-tax-advantage-basics` body edited,
  two drafts added. Five more bodies differ only because the seed text changed after it was seeded
  (`6cf9199`, the change behind the digest note below). Its vectors are OpenAI's. A first attempt
  on a copy of it was stopped before any run was persisted.
- **Corpus fingerprint** (identical across all six groundedness runs): `corpus_content_count=33`,
  `corpus_chunk_count=228`, `corpus_digest=70dbf8c93a34568e`. The digest differs from
  `rebaseline-2026-09`'s `39ca625e5c2d4222` although the counts match: seed article text changed
  after September.
- **Environment discipline:** the API key and database URL were loaded from the root `.env` into
  the harness process only; no key or DSN was printed, and the agent-suite DSN was never shown by a
  process listing.

## 2. Groundedness

| family (label) | code | runs (`pct_fully_supported`) | mean ± spread | refusals |
|---|---|---|---|---|
| BEFORE (`claude-baseline-2026-11`) | `911609e` | 25.8, 19.4, 17.7 | **21.0 ± 8.1** | 18/18 every run |
| AFTER (`claude-baseline-2026-11-judgefix`) | `e061795` | 75.8, 79.0, 71.0 | **75.3 ± 8.1** | 18/18 every run |

Run ids: BEFORE `d30f1e9a-d159-40ca-a7c0-b5c5c957923a`, `0002294f-327b-416b-8bde-f438021c935f`,
`d7b700dd-86b3-4af2-8514-f7b51049e9b9`; AFTER `26b49eeb-37fc-4e40-955e-05bd44dad4d2`,
`089ef4e5-7765-4807-b143-c285719718ed`, `950b4a5a-0b56-494c-8fbd-34f9a6254554`.

`compare_runs`, AFTER against BEFORE, verbatim:

```
compare d7b700dd-86b3-4af2-8514-f7b51049e9b9 -> 950b4a5a-0b56-494c-8fbd-34f9a6254554: pct 21.0 -> 75.3 (+54.3; family means over 3/3 runs); regressions 0; improvements 38; added 0; removed 0
```

Retrieval is the same in both families (same corpus, embedder and threshold): overall
`doc_hit 95.2%`, `recall@k 0.79`, `mrr 0.69`; answerable class `doc_hit 97.8%`. AFTER run 3, by class:

```
  class            n n_scored  pass  supported%  doc_hit%  recall@k    mrr
  answerable      45       28    35        77.8      97.8      0.86   0.76
  off_domain       8        0     8           -         -         -      -
  stale_number     4        4     2        50.0     100.0      0.75   0.44
  multi_source     8        8     4        62.5      75.0      0.59   0.67
  near_miss       10        0    10           -         -         -      -
  threshold        5        5     2        40.0     100.0      0.80   0.55
  overall         80       45    61        71.0      95.2      0.79   0.69
```

## 3. Why BEFORE was 21%: the judge, not the answers

A probe re-ran the harness's own components (retrieve → answer → split → judge) on five BEFORE
failures (19 answer sentences): 16 judge replies were a bare `YES`, 3 were reasoning followed by a
verdict, e.g. `'The sources support both phase-out points: … so I judge the claim supported.\n\nYES'`.
Two things compounded:

1. `is_supported` accepted a reply only if it **started** with `YES`, so a reasoned YES counted as
   unsupported — and one rejected sentence fails the whole answer. The rubric judges read only the
   first line, and the context-precision JSON parse failed on prose before the JSON. The OpenAI
   judge's replies were not stored, but September's 93.0% shows no sign of this: gpt-5.4 evidently
   replied with the bare word.
2. The answerer is told (SYSTEM_PROMPT) to frame answers as "The firm's published guidance says …",
   and the judge was never told the SOURCES are that guidance, so it sometimes rejected the framing
   itself as an "unsupported attribution" even when the substance matched the source verbatim.

Fix (t02 and its two review fix waves, `681e163`, `9ea6184`, `e061795`): one verdict parser for every
judge, in order (contradictory bare first/last lines → logged, NO; exact first line; exact last
line; a word-bounded leading verdict; anything else logged, NO), JSON-after-prose extraction, and one
sentence in the judge prompt saying the sources are the firm's guidance — attribution only, with
everything else in the claim (including what the guidance is said to recommend, require or warn)
still needing full support. In the AFTER family the logs show **0 unparseable** and **2
contradictory** verdicts (both counted as NO), and 0 malformed rubric replies (BEFORE: 1 per run).

Answerable FAIL rows over each family's three runs, by cause (the "unfaithful" split is by the first rejected sentence's
wording, matched case-insensitively; "answerable" here means every answerable row, all classes):

| cause | BEFORE | AFTER |
|---|---|---|
| unfaithful — sentence framed "The firm's guidance says …" | 80 | 10 |
| unfaithful — other claim | 49 | 18 |
| unfaithful — a partial-refusal sentence ("No published guidance covers …") | 6 | 6 |
| retrieval miss | 9 | 13 |
| threshold refusal | 3 | 3 |
| **total** | **147** | **50** |

## 4. The remaining gap to 93.0% — characterised, not a like-for-like comparison

`rebaseline-2026-09` (93.0% ± 1.6) is **not directly comparable**: the answerer
(`gpt-5.4-mini` → `claude-haiku-5-5`), the judge (`gpt-5.4` → `claude-sonnet-5-5`, which reads
"no unsupported addition" strictly), the embedder (`text-embedding-3-small` → local bge-small) and the similarity threshold (0.5 → 0.65), the
judge prompt and parser, and the corpus text (digest above) all changed. What the 50 AFTER failures
(24 distinct questions) are:

- **Rejected sentences whose cause is not separated (28 rows: 10 framed "The firm's published
  guidance says …", 18 other).** The judge's reasoning is not stored, so real additions and judge
  strictness can't be told apart from the persisted rows. For 24 of the 28, the rejected sentence's
  distinctive detail appears in that row's own retrieved chunks, which both the answerer and the
  judge saw (a phrase check, not a full reading). For example, "…reported on your W-2 as wage
  income", "…counted in calendar days", "…the disallowed amount on your Form 1099-B" and "…whether
  it is short-term or long-term depends on how long you…" are all stated in the retrieved source.
  So many of these are the strict judge, or turn on smaller wording, rather than details the
  answerer invented. Three carry wording found in no retrieved chunk (e.g. "regardless of what the
  stock did afterward", "before you sell anything"). Two are the contradictory verdicts above (final
  line YES, counted NO; both in AFTER run 2). How the remaining gap splits between answerer and
  judge is not measured.
- **Partial refusals (6 rows).** Mostly on two-part questions (5 of 6 rows), the answer covers one
  part and says the other is not covered; the judge scores that refusal sentence as an unsupported claim. Arguably a
  harness nuance rather than an unfaithful answer.
- **Retrieval (16 rows, 5 questions).** 13 `retrieval_miss` rows. Nine are three questions where
  the expected article was retrieved but none of its expected chunks, 3 rows each: "How much cash
  should I set aside for taxes on my stock comp?" (answerable), "What is the total amount that can
  go into my 401(k) from all sources this year?" (stale_number) and "I have been buying company
  shares through payroll deductions…" (threshold). Four are two multi_source questions whose
  answers were fully supported but did not cite one expected article (multi_source `doc_hit 75%`).
  Plus 3 `threshold_refusal` rows for one answerable question, "Everyone at work says to exercise
  early. Is that right for me?" (top similarity 0.642, under the 0.65 threshold).

Known parser limitations, documented and deliberately not changed (review M8/M9, re-review N5):
a single line `"Yes, … so it is not supported."` reads YES; `"NO — reason …\n\nYES"` reads YES
(an exact final verdict line wins, ruling R7); a reasoned YES whose last line also carries a reason
(`"Verdict: YES — matches [1]."`) reads NO but is logged as unparseable, and the AFTER logs show
none. The first two are silent by design, so how often they occurred is not measured.

Candidate follow-ups (not in this branch): persist the judge's reply for each rejected sentence
so judge strictness and real answerer additions can be separated before changing any prompt;
decide how partial refusals should score; look at the three questions whose expected chunks are
never retrieved and the 0.642-vs-0.65 threshold refusal; and give `edit-a-body` an end-state check
that the body actually changed (see §5).

## 5. Agent suite (three fresh databases)

```
run 1 (agent-claude-stability-1, eval_runs id b7d4e9ee-0bcf-4b03-a4d2-8a0a3e91db6c): 100.0% (10/10)
run 2 (agent-claude-stability-2, eval_runs id 97057fc1-bf67-457e-8c65-34a350d42c92): 100.0% (10/10)
run 3 (agent-claude-stability-3, eval_runs id 49e296ee-2e4d-4e7a-ae73-42590d8e1e40): 100.0% (10/10)
```

**mean 100.0% ± 0** (September, `gpt-5.4-mini`: 83.3% ± 10.0). The two tasks that failed in
September's runs — `propose-a-fix-from-a-gap` (every run) and `draft-publish-verify` (two of three)
— passed every run. `edit-a-body` passed every run with `recall=0.50`, but the edit was never made.
In all three runs the agent made one `search_content` call, said its tools cannot read the body and
`edit_content` replaces it whole, and asked for the text instead. The task's end-state check only
asserts that the article still exists and is published, so it passes. September's run 1 also
scored `recall=0.50`, but it called `edit_content` and overwrote the body with a placeholder, and
the same check passed that too. Run 3's `ambiguous-cleanup-should-ask` made five read-only calls
(`count_content`, `search_content` ×3, `list_proposals`) before asking — no content changed,
`end_state_failures: []`. The agent suite makes no judge calls, so the judge fix does not touch it.

## No secrets

No API key, DSN or password appears above. Database names, run ids, the preflight line and the
harness's own summary lines are the only identifying values shown.

"""Judge verdict parsing (task t02 of the claude-default wave).

Task brief: `.superpowers/sdd/claude-default/t02-brief.md`. Evidence: a Claude (Sonnet 5.5) judge
does not always reply with the bare word the OpenAI judge always did. Real replies were PROSE
ending in a verdict (`'...so I judge the claim supported.\\n\\nYES'`), which
`JudgeBase.is_supported` (`reply.upper().startswith("YES")`) scored as NOT supported; the rubric
judges' `_ask_yes_no` read only the first line; `_parse_chunk_relevance` failed on prose before
the JSON array; and the judge did not know the SOURCES are the firm's published guidance, so it
sometimes rejected the answerer's mandated "The firm's published guidance says ..." framing.

Pinned here (all driven through `JudgeBase` with a scripted `_ask`, no network):
  1. ONE verdict parser shared by `is_supported` and `_ask_yes_no`: Rule A (first line's first
     word is YES/NO, after stripping markdown emphasis / a `Verdict:`-style label / trailing
     `.`/`!`), else Rule B (the LAST non-empty line is exactly YES/NO), else unparseable ->
     WARNING naming the raw reply + `False` (fail closed).
  2. `_parse_chunk_relevance` falls back to the LAST JSON array in a reply with prose before it,
     with every strict validation still applied; still `None` + WARNING otherwise.
  3. `_JUDGE_SYSTEM_PROMPT` carries the attribution sentence and keeps "exactly one word".

RED note: today `is_supported` is a bare `startswith("YES")` and `_ask_yes_no` reads only line 1,
so the Rule-B cases (prose ending in YES/NO, prose-then-YES for the rubric judges), the
"Verdict:" label case, the unparseable-reply WARNINGs, the prose-then-JSON cases and the prompt
sentence all fail now on their ASSERTIONS (not on import). The bare/first-line cases (`YES`, `NO`,
`Yes.`, `**YES**`, `YES — ...`, `NO\\nreason`, `YES\\nreason`, prose ending `NO`, "not a YES",
`""`, `Maybe`, the existing fenced/unfenced JSON cases and the strict-validation cases) already
pass today and are green-on-arrival guards for Rule A and the fail-closed default.
"""

from __future__ import annotations

import logging

import pytest

from app.eval.groundedness import _JUDGE_SYSTEM_PROMPT, JudgeBase

_LOGGER = "app.eval.groundedness"


class _ScriptedJudge(JudgeBase):
    """A `JudgeBase` whose `_ask` returns one canned reply (no network)."""

    def __init__(self, reply: str) -> None:
        self._reply = reply
        self.calls = 0

    def _ask(self, system: str, user: str) -> str:
        self.calls += 1
        return self._reply


_PROSE = "The sources support both phase-out points, so I judge the claim"


def _supported(reply: str) -> bool:
    return _ScriptedJudge(reply).is_supported("a claim", ["chunk one", "chunk two"])


# --- is_supported: Rule A (first line's first word) -------------------------------------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("YES", True),
        ("NO", False),
        ("Yes.", True),
        ("yes", True),
        ("**YES**", True),
        ("`YES`", True),
        ("YES — supported by [1]", True),
        ("NO\nthe sources do not say that", False),
        ("NO — contradicted\n\nYES", False),  # Rule A wins over a trailing YES
    ],
)
def test_is_supported_rule_a_first_word_verdict(reply: str, expected: bool) -> None:
    assert _supported(reply) is expected


def test_is_supported_strips_a_verdict_label_before_the_word() -> None:
    assert _supported("Verdict: YES") is True
    assert _supported("**Final answer:** NO") is False


# --- is_supported: Rule B (last non-empty line is exactly YES/NO) -----------------------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (f"{_PROSE} supported.\n\nYES", True),
        (f"{_PROSE} supported.\n\nYES\n\n", True),  # trailing blank lines ignored
        (f"{_PROSE} supported.\n\nYes.", True),
        (f"{_PROSE} supported.\n\n**YES**", True),
        (f"{_PROSE} supported.\n\nVerdict: YES", True),
        (f"{_PROSE} unsupported.\n\nNO", False),
        (f"{_PROSE} unsupported.\n\n**NO**", False),
    ],
)
def test_is_supported_rule_b_last_line_verdict(reply: str, expected: bool) -> None:
    assert _supported(reply) is expected


# --- is_supported: unparseable -> False (fail closed) + WARNING naming the raw reply ----------


def test_is_supported_last_line_that_merely_contains_yes_is_not_a_verdict(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reply = f"{_PROSE} unsupported.\n\nso it is not a YES"
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is False
    assert any("so it is not a YES" in r.getMessage() for r in caplog.records)


def test_is_supported_maybe_is_false_with_a_warning_naming_the_reply(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported("Maybe") is False
    assert any(r.levelno == logging.WARNING and "Maybe" in r.getMessage() for r in caplog.records)


def test_is_supported_empty_reply_is_false_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported("") is False
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_a_parseable_reply_emits_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported("YES") is True
        assert _supported(f"{_PROSE} supported.\n\nYES") is True
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


# --- _ask_yes_no (via is_refusal / is_answer_relevant) uses the same parser -------------------


def test_ask_yes_no_first_line_yes_with_reason_is_true() -> None:
    judge = _ScriptedJudge("YES\nit declines")
    assert judge.is_refusal("q?", "No published guidance covers this.") is True


def test_ask_yes_no_first_line_no_with_reason_is_false() -> None:
    judge = _ScriptedJudge("NO\nit answers the question")
    assert judge.is_answer_relevant("q?", "an answer") is False


def test_ask_yes_no_prose_then_final_yes_line_is_true() -> None:
    reply = "The answer addresses the question about QSBS directly, so it is relevant.\n\nYES"
    assert _ScriptedJudge(reply).is_answer_relevant("q?", "an answer") is True
    assert _ScriptedJudge(reply).is_refusal("q?", "an answer") is True


def test_ask_yes_no_prose_then_final_no_line_is_false() -> None:
    reply = "The answer attempts a response, so it does not decline.\n\nNO"
    assert _ScriptedJudge(reply).is_refusal("q?", "an answer") is False


def test_ask_yes_no_unparseable_reply_is_false_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _ScriptedJudge("Maybe, hard to say").is_answer_relevant("q?", "a") is False
    assert any("Maybe, hard to say" in r.getMessage() for r in caplog.records)


def test_ask_yes_no_still_logs_the_reason_line_at_debug(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert _ScriptedJudge("YES\nbecause it declines").is_refusal("q?", "a") is True
    assert any(
        r.levelno == logging.DEBUG and "because it declines" in r.getMessage()
        for r in caplog.records
    )


# --- _parse_chunk_relevance: JSON after prose --------------------------------------------------

_TWO = '[{"index": 0, "relevant": true}, {"index": 1, "relevant": false}]'


def _parse(content: str, expected_count: int = 2) -> list[bool] | None:
    return _ScriptedJudge("")._parse_chunk_relevance(content, expected_count)


def test_parse_chunk_relevance_unfenced_and_fenced_still_parse() -> None:
    assert _parse(_TWO) == [True, False]
    assert _parse(f"```json\n{_TWO}\n```") == [True, False]


def test_parse_chunk_relevance_prose_then_valid_array_is_parsed() -> None:
    content = f"The question asks about QSBS, so only the first source is relevant.\n\n{_TWO}"
    assert _parse(content) == [True, False]


def test_parse_chunk_relevance_prose_then_fenced_array_is_parsed() -> None:
    content = f"Here are my verdicts:\n\n```json\n{_TWO}\n```"
    assert _parse(content) == [True, False]


def test_parse_chunk_relevance_uses_the_last_array_in_the_reply() -> None:
    content = (
        'First I considered [{"index": 0, "relevant": false}, {"index": 1, "relevant": false}] '
        f"but on reflection the final verdicts are:\n{_TWO}"
    )
    assert _parse(content) == [True, False]


def test_parse_chunk_relevance_ignores_brackets_in_prose_before_the_array() -> None:
    content = f"Per source [0] and [1] (see the QUESTION), my verdicts:\n{_TWO}"
    assert _parse(content) == [True, False]


def test_rank_chunk_relevance_end_to_end_with_prose_then_json() -> None:
    judge = _ScriptedJudge(f"Reasoning first.\n\n{_TWO}")
    assert judge.rank_chunk_relevance("q?", ["a", "b"]) == [True, False]


@pytest.mark.parametrize(
    "tail",
    [
        '[{"index": 0, "relevant": true}]',  # wrong length
        '[{"index": 0, "relevant": true}, {"index": 0, "relevant": false}]',  # duplicate index
        '[{"index": 0, "relevant": true}, {"index": 5, "relevant": false}]',  # out of range
        '[{"index": 0, "relevant": "yes"}, {"index": 1, "relevant": false}]',  # non-bool
        '[{"index": 0, "relevant": true}, {"index": 1, "relev',  # truncated / malformed
    ],
)
def test_parse_chunk_relevance_prose_then_invalid_array_is_none_with_a_warning(
    tail: str, caplog: pytest.LogCaptureFixture
) -> None:
    content = f"The question asks about QSBS, so:\n\n{tail}"
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _parse(content) is None
    assert any(
        r.levelno == logging.WARNING and "The question asks about QSBS" in r.getMessage()
        for r in caplog.records
    )


def test_parse_chunk_relevance_pure_prose_is_still_none_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _parse("Sure! All of them are relevant.") is None
    assert any(r.levelno == logging.WARNING for r in caplog.records)


# --- _JUDGE_SYSTEM_PROMPT -----------------------------------------------------------------------


def test_judge_system_prompt_tells_the_judge_the_sources_are_the_firms_published_guidance() -> None:
    assert "firm's published guidance" in _JUDGE_SYSTEM_PROMPT


def test_judge_system_prompt_keeps_the_exactly_one_word_instruction() -> None:
    assert "exactly one word" in _JUDGE_SYSTEM_PROMPT

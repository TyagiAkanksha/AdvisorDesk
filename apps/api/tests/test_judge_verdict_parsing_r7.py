"""Fix-wave 1 (ruling R7) RED tests for the judge verdict parser, `_last_json_array` and the prompt.

Brief: `.superpowers/sdd/claude-default/t02-fix-1-brief.md`. New order: (1) first non-empty line
exactly YES/NO after normalisation, (2) last non-empty line exactly YES/NO, (3) first line BEGINS
with a word-bounded YES/NO then end-of-line or one of `. , ! : ; ) - en-dash em-dash`, (4) else
WARNING naming the raw reply and False. All driven through `JudgeBase` with a scripted `_ask`.
"""

from __future__ import annotations

import logging

import pytest

from app.eval.groundedness import _JUDGE_SYSTEM_PROMPT, JudgeBase

_LOGGER = "app.eval.groundedness"


class _ScriptedJudge(JudgeBase):
    def __init__(self, reply: str) -> None:
        self._reply = reply

    def _ask(self, system: str, user: str) -> str:
        return self._reply


def _supported(reply: str) -> bool:
    return _ScriptedJudge(reply).is_supported("a claim", ["chunk"])


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.levelno >= logging.WARNING]


# --- Rule order: a final exact verdict line beats a reasoned reply's first word ----------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("No source names a firm, but the substance matches [1].\n\nYES", True),
        ("Yes — the sources state X, but the claim adds Y.\n\nNO", False),
        (
            "Yes the sources mention QSBS, however the claim's dollar cap is not in them.\n\nNO",
            False,
        ),
    ],
)
def test_final_exact_verdict_line_beats_a_misleading_first_word(
    reply: str, expected: bool, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is expected
    assert _warnings(caplog) == []


def test_is_refusal_rules_one_to_three() -> None:
    # Rule 2: refusal-style prose opening "No ..." but ending in a bare YES -> True (today False).
    prose_yes = "No published guidance covers this, so the answer declines.\n\nYES"
    assert _ScriptedJudge(prose_yes).is_refusal("q?", "a") is True
    # Rule 2, other direction: opens "Yes ..." but ends NO -> False (today True).
    prose_no = "Yes, it quotes the guidance, but it does answer the question.\n\nNO"
    assert _ScriptedJudge(prose_no).is_refusal("q?", "a") is False
    # Rule 1: first line exactly the verdict, reason after it.
    assert _ScriptedJudge("YES\nit declines").is_refusal("q?", "a") is True
    assert _ScriptedJudge("NO\nit answers").is_refusal("q?", "a") is False
    # Rule 3: first line begins with the verdict word + punctuation.
    assert _ScriptedJudge("YES, it declines to answer.").is_refusal("q?", "a") is True
    assert _ScriptedJudge("NO, it does not decline.").is_refusal("q?", "a") is False


# --- Rule 3 (B-I2): verdict word followed by punctuation, and a first line with a label --------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("YES, the claim is supported.", True),
        ("YES: supported by [1]", True),
        ("YES;", True),
        ("NO, it does not decline.", False),
        ("NO — reason", False),
        ("NO\nreason", False),
        ("Yes, it addresses the question.\nIt answers directly.", True),
    ],
)
def test_leading_verdict_word_with_punctuation_is_read_without_a_warning(
    reply: str, expected: bool, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is expected
    assert _warnings(caplog) == []


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("Verdict: YES\nreason", True),
        ("**Verdict:** YES\nreason", True),
        ("Answer: NO\nIt answers a different question.", False),
        ("Final verdict: YES", True),
        ("Final answer: NO\nreason", False),
        ("**Final answer:** YES\nreason", True),
    ],
)
def test_label_on_a_multi_line_first_line_is_stripped(reply: str, expected: bool) -> None:
    assert _supported(reply) is expected


def test_label_on_first_line_via_is_answer_relevant() -> None:
    reply = "Verdict: YES\nThe answer addresses the question."
    assert _ScriptedJudge(reply).is_answer_relevant("q?", "a") is True


@pytest.mark.parametrize("reply", ["YES", "NO", "Yes.", "**YES**"])
def test_bare_verdicts_are_unchanged(reply: str) -> None:
    assert _supported(reply) is (reply.upper().strip("*.") == "YES")


@pytest.mark.parametrize(
    "reply",
    ["YESTERDAY's guidance said so", "NOT supported by the sources", "NONE of it is supported"],
)
def test_word_boundary_is_enforced_and_unparseable_warns(
    reply: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is False
    assert any(reply in r.getMessage() for r in _warnings(caplog))


def test_a_no_followed_by_prose_word_is_not_a_leading_verdict() -> None:
    # "No source names ..." with no final verdict line: Rule 3 must not match (no boundary char).
    reply = "No source names a firm."
    assert _supported(reply) is False


# --- B-m1: _last_json_array ---------------------------------------------------------------------

_TWO = '[{"index": 0, "relevant": true}, {"index": 1, "relevant": false}]'


def _parse(content: str) -> list[bool] | None:
    return _ScriptedJudge("")._parse_chunk_relevance(content, 2)


def test_trailing_citation_array_does_not_shadow_the_verdict_array() -> None:
    assert _parse(f"{_TWO}\n\nSource [0] is the only one on QSBS.") == [True, False]


def test_trailing_bare_zero_array_after_the_verdict_array() -> None:
    assert _parse(f"Verdicts:\n{_TWO}\nSee [0]") == [True, False]


def test_nested_inner_array_does_not_shadow_the_verdict_array() -> None:
    nested = (
        '[{"index": 0, "relevant": true, "sources": [0]}, '
        '{"index": 1, "relevant": false, "sources": [1]}]'
    )
    assert _parse(nested) == [True, False]


def test_empty_trailing_array_does_not_shadow_the_verdict_array() -> None:
    assert _parse(f"{_TWO}\n\nNotes: []") == [True, False]


def test_only_a_non_object_array_is_still_none_with_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _parse("Sources [0] and [1] matter.") is None
    assert _warnings(caplog) != []


# --- B-m3: the judge system prompt ---------------------------------------------------------------


def test_prompt_keeps_the_strict_criterion_phrases() -> None:
    assert "fully and directly supported" in _JUDGE_SYSTEM_PROMPT
    assert "no unsupported addition" in _JUDGE_SYSTEM_PROMPT
    assert "exactly one word" in _JUDGE_SYSTEM_PROMPT


def test_prompt_attribution_sentence_is_scoped_to_attribution_only() -> None:
    assert "is not, by itself, an unsupported addition" in _JUDGE_SYSTEM_PROMPT
    assert "firm's published guidance" in _JUDGE_SYSTEM_PROMPT
    # The old loose gist wording must be gone.
    assert "judge only whether the substance is supported" not in _JUDGE_SYSTEM_PROMPT

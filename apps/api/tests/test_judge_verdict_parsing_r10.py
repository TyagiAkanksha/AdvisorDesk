"""Fix-wave 2 (ruling R10, N3, N4, N7) RED tests for the judge verdict parser, `_last_json_array`
and the judge system prompt.

Brief: `.superpowers/sdd/claude-default/t02-fix-2-brief.md`. Final `_parse_verdict` order:
(1) candidate lines = non-empty lines whose normalised form is non-empty and not separator-only
(`---`, `***`, ```` ``` ````, `===`); normalisation also strips a leading `#`..`######` heading
marker and a fence marker; (2) first and last candidate both exact bare verdicts and they
DISAGREE -> WARNING + False; (3) else first exact, else last exact, else the first candidate's
word-bounded leading YES/NO (separators unchanged), else WARNING + False.
All driven through `JudgeBase` with a scripted `_ask` (no network).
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


# --- N1: first and last candidates are both bare verdicts and disagree -> WARNING + False -------


@pytest.mark.parametrize(
    "reply",
    [
        "Yes.\n\nOn reflection the claim adds a 2027 date the sources never give.\n\nNO",
        "YES\n\nNO",
        "No.\n\nYES",
        "NO\n\nYES",
        "yes\nreasoning\nno",
    ],
)
def test_disagreeing_first_and_last_bare_verdicts_warn_and_fail_closed(
    reply: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is False
    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert warnings[0].levelno == logging.WARNING
    # The WARNING names the raw reply.
    assert repr(reply) in warnings[0].getMessage()


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("YES\n\nbecause the sources say so [1].\n\nYES", True),
        ("NO\n\nthe claim adds a date.\n\nNO", False),
        ("YES\n\nYES", True),
    ],
)
def test_agreeing_first_and_last_bare_verdicts_read_without_a_warning(
    reply: str, expected: bool, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is expected
    assert _warnings(caplog) == []


def test_disagreement_applies_to_the_rubric_judges_too(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _ScriptedJudge("YES\n\nNO").is_answer_relevant("q", "a") is False
    assert len(_warnings(caplog)) == 1


# --- N2: separator-only lines, fences, headings and bare labels are not candidates --------------


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("```\nYES\n```", True),
        ("```\nNO\n```", False),
        ("```text\nYES\n```", True),
        ("The claim matches [1] exactly.\n\nYES\n\n---", True),
        ("The claim matches [1] exactly.\n\nNO\n\n---", False),
        ("The claim matches [1] exactly.\n\nYES\n\n***", True),
        ("The claim matches [1] exactly.\n\nYES\n\n===", True),
        ("The claim matches [1] exactly.\n\nYES\n\n**", True),
        ("---\nYES", True),
        ("**Verdict:**\nYES\nThe answer addresses the question.", True),
        ("Verdict:\nNO\nreason", False),
        ("The claim matches [1].\n\n### Verdict: YES", True),
        ("The claim matches [1].\n\n# YES", True),
        ("The claim does not match.\n\n###### NO", False),
        ("## Verdict: YES", True),
        ("### YES\nreason", True),
    ],
)
def test_separator_fence_heading_and_label_only_lines_are_ignored(
    reply: str, expected: bool, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is expected
    assert _warnings(caplog) == []


@pytest.mark.parametrize("reply", ["---", "```", "**", "===", "...", "Verdict:", "**Verdict:**"])
def test_a_reply_with_no_candidate_line_is_unparseable(
    reply: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is False
    assert len(_warnings(caplog)) == 1


# --- N3: first-vs-last precedence, and the YES direction of the word boundary ------------------


def test_first_exact_verdict_beats_a_leading_word_on_the_last_line_when_last_is_not_exact() -> None:
    # First candidate exact YES, last candidate is prose: rule 3 reads the first.
    assert _supported("YES\nthe sources state it [1].") is True


def test_last_exact_verdict_is_read_when_the_first_is_not_exact(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported("The sources state X [1] and Y [2].\n\nYES") is True
        assert _supported("The sources never state X.\n\nNO") is False
    assert _warnings(caplog) == []


def test_yes_followed_by_a_prose_word_is_not_read_via_the_leading_word(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Rule 3's word boundary: "Yes the sources..." is not a leading verdict; the last line
    # (a bare NO) is read instead, with no WARNING.
    reply = "Yes the sources state X.\n\nNO"
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is False
    assert _warnings(caplog) == []


def test_a_single_line_yes_prose_reply_is_unparseable_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported("Yes the claim is supported") is False
    warnings = _warnings(caplog)
    assert len(warnings) == 1
    assert repr("Yes the claim is supported") in warnings[0].getMessage()


def test_yes_prose_single_line_with_a_however_clause_is_unparseable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    reply = "Yes the sources mention QSBS, however the claim's cap is not in them."
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported(reply) is False
    assert len(_warnings(caplog)) == 1


def test_no_source_prose_single_line_is_unparseable_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _supported("No source names a firm.") is False
    assert len(_warnings(caplog)) == 1


# --- N4: `_last_json_array` scans forward over top-level values --------------------------------

_TWO = '[{"index": 0, "relevant": true}, {"index": 1, "relevant": false}]'


def _parse(content: str, n: int = 2) -> list[bool] | None:
    return _ScriptedJudge("")._parse_chunk_relevance(content, n)


def test_array_of_objects_nested_in_a_verdict_entry_does_not_shadow_the_verdict_array() -> None:
    content = (
        'Verdicts:\n[{"index": 0, "relevant": true, "evidence": [{"quote": "x"}]}, '
        '{"index": 1, "relevant": false}]'
    )
    assert _parse(content) == [True, False]


def test_nested_object_array_carrying_index_and_relevant_does_not_flip_the_verdict() -> None:
    # n = 1: the inner `[{"index":0,"relevant":false}]` must not be read instead of the outer.
    content = (
        'Verdicts:\n[{"index": 0, "relevant": true, "alt": [{"index": 0, "relevant": false}]}]'
    )
    assert _parse(content, 1) == [True]


def test_array_of_objects_inside_a_trailing_object_does_not_shadow_the_verdict_array() -> None:
    content = (
        f'{_TWO}\n{{"note": [{{"index": 0, "relevant": false}}, {{"index": 1, "relevant": true}}]}}'
    )
    assert _parse(f"Verdicts:\n{content}") == [True, False]


def test_array_of_objects_inside_a_leading_object_does_not_shadow_the_verdict_array() -> None:
    content = f'Meta: {{"seen": [{{"index": 0, "relevant": true}}]}}\nVerdicts:\n{_TWO}'
    assert _parse(content) == [True, False]


def test_last_top_level_array_of_objects_wins() -> None:
    first = '[{"index": 0, "relevant": false}, {"index": 1, "relevant": false}]'
    assert _parse(f"Draft: {first}\nFinal: {_TWO}") == [True, False]


def test_a_bare_verdicts_object_stays_unparseable_and_warns(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bare = '{"verdicts": [{"index": 0, "relevant": true}, {"index": 1, "relevant": false}]}'
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert _parse(bare) is None
    assert _warnings(caplog) != []


def test_nested_cases_that_only_hold_a_nested_array_fail_safe_to_none() -> None:
    # No top-level array of objects at all: only one nested inside an object after prose.
    content = (
        'Result: {"verdicts": [{"index": 0, "relevant": true}, {"index": 1, "relevant": false}]}'
    )
    assert _parse(content) is None


# --- N7: the attribution sentence covers only WHO said it --------------------------------------


def test_prompt_requires_every_other_part_of_the_claim_to_stay_fully_supported() -> None:
    assert (
        "every other part of the claim must still be fully and directly supported"
        in _JUDGE_SYSTEM_PROMPT
        or "every other part of the claim, including what the guidance is said to recommend, "
        "require or warn, must still be fully and directly supported"
        in _JUDGE_SYSTEM_PROMPT
    )


def test_prompt_names_the_stance_verbs_as_part_of_the_claim() -> None:
    assert "including what the guidance is said to recommend, require or warn" in (
        _JUDGE_SYSTEM_PROMPT
    )
    assert (
        "must still be fully and directly supported"
        in _JUDGE_SYSTEM_PROMPT.split(
            "including what the guidance is said to recommend, require or warn"
        )[-1]
    )

"""The report judge's summary (spec 13)."""

from typing import Any

from aml_agents.evals.grade import agreement, as_html, sample
from aml_agents.evals.judge import summarize, written_by_model


def judged(*supported: bool, clarity: int = 4) -> dict[str, Any]:
    sentences = [
        {"index": i, "supported": s, "problem": None if s else "swapped"}
        for i, s in enumerate(supported)
    ]
    marks = {"clarity": clarity, "neutrality": 5, "usefulness": 3}
    return {"verdict": {"sentences": sentences, **marks}}


def test_only_sentences_the_model_wrote_are_judged() -> None:
    report = [
        {"text": "Customer: A.", "written_by": "code"},
        {"text": "Fan-in.", "written_by": "model"},
    ]
    assert written_by_model(report) == ["Fan-in."]


def test_summary_counts_sentences_and_whole_reports() -> None:
    reports = [judged(True, True), judged(True, False, clarity=2), {"verdict": None}]
    summary = summarize(reports)
    assert (summary["reports"], summary["without_a_verdict"]) == (2, 1)
    assert summary["sentences_supported"].startswith("0.750")
    assert summary["reports_without_a_wrong_sentence"].startswith("0.500")
    assert summary["clarity"] == 3


def test_summary_of_nothing_is_not_an_error() -> None:
    assert summarize([{"verdict": None}])["reports"] == 0


def test_the_grading_sample_is_fixed_and_mixes_both_actions() -> None:
    cases = [
        {"alert_id": f"A{i}", "action": "escalate" if i % 2 else "close"}
        for i in range(100)
    ]
    picked = sample(cases)
    assert picked == sample(cases[::-1])
    actions = [c["action"] for c in picked]
    assert (actions.count("escalate"), actions.count("close")) == (20, 10)


def test_agreement_counts_the_mistakes_the_judge_found_and_missed() -> None:
    def mine(*ok: bool, mark: int) -> dict[str, Any]:
        marks = dict.fromkeys(("clarity", "neutrality", "usefulness"), mark)
        return {"sentences": list(ok), **marks}

    person = {"a": mine(True, False, mark=4), "b": mine(False, True, mark=2)}
    judge = {
        "a": judged(True, False)["verdict"],
        "b": judged(True, True, clarity=1)["verdict"],
    }
    result = agreement(person, judge)
    assert result["wrong_sentences_i_found"] == 2
    assert result["of_those_the_judge_found"] == 1
    assert result["judge_called_wrong_but_i_did_not"] == 0
    assert (result["same_verdict"], result["spearman_of_marks"]) == (0.75, 1.0)


def test_evidence_on_the_page_is_escaped() -> None:
    page = as_html("x", {"headline": "<script>", "paid_usd": 5.0, "missing": None})
    assert "&lt;script&gt;" in page and "$5.00" in page and "missing" not in page

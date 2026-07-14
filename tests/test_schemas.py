from recom_poc.schemas import Candidate, CandidateSet, RequestContext


def test_candidate_set_top_k_sorts_and_truncates():
    cs = CandidateSet(
        candidates=[
            Candidate(item_id="a", score=0.1, source="x"),
            Candidate(item_id="b", score=0.9, source="x"),
            Candidate(item_id="c", score=0.5, source="x"),
        ]
    )
    top2 = cs.top_k(2)
    assert [c.item_id for c in top2.candidates] == ["b", "c"]


def test_candidate_set_with_trace_appends():
    cs = CandidateSet(candidates=[], stage_trace=["a"])
    cs2 = cs.with_trace("b")
    assert cs2.stage_trace == ["a", "b"]
    assert cs.stage_trace == ["a"]  # original untouched


def test_request_context_defaults():
    ctx = RequestContext(user_id="u1")
    assert ctx.k == 10
    assert ctx.variant == "control"
    assert ctx.remaining_budget_s() > 0

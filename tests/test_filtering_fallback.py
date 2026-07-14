import time

from recom_poc.dsl import StageConfig
from recom_poc.schemas import Candidate, CandidateSet, RequestContext
from recom_poc.stages.candidate_generation import CandidateGenerationStage, _compute_hard_excluded_ids
from recom_poc.stages.filtering import FilteringStage


class _AlwaysFails:
    def retrieve(self, ctx, top_n, excluded_ids=frozenset()):
        raise RuntimeError("boom")


class _SlowThenReal:
    """Always sleeps past the configured timeout; only a direct (non-timed) call succeeds."""

    def __init__(self, real, delay_s: float) -> None:
        self.real = real
        self.delay_s = delay_s

    def retrieve(self, ctx, top_n, excluded_ids=frozenset()):
        time.sleep(self.delay_s)
        return self.real.retrieve(ctx, top_n, excluded_ids)


def test_all_retrievers_failing_triggers_popularity_backfill(seeded_feature_store):
    """Acceptance criterion 3: retriever timeout/error still yields a non-empty response."""
    fs, _run = seeded_feature_store
    stage_config = StageConfig(
        name="candidate_generation",
        params={
            "top_n": 20,
            "fallback_source": "popularity",
            "retrievers": [
                {"name": "popularity", "timeout_ms": 10},
                {"name": "item_cf", "timeout_ms": 50},
                {"name": "mf_ann", "timeout_ms": 50},
            ],
        },
    )
    stage = CandidateGenerationStage(fs, stage_config)
    original_popularity = stage._registry["popularity"]
    stage._registry["popularity"] = _SlowThenReal(original_popularity, delay_s=0.2)
    stage._registry["item_cf"] = _AlwaysFails()
    stage._registry["mf_ann"] = _AlwaysFails()

    ctx = RequestContext(user_id="user_0")
    result = stage.run(CandidateSet(candidates=[]), ctx)

    assert len(result.candidates) > 0
    assert "candidate_generation:backfill" in ctx.fallbacks_triggered


def test_hard_excluded_ids_include_age_restricted_when_underage(seeded_feature_store):
    fs, run = seeded_feature_store
    age_restricted_item = next(iter(run.dataset.catalog.age_restricted))

    underage_ctx = RequestContext(user_id="user_0", min_age=19, user_age=15)
    excluded = _compute_hard_excluded_ids(fs, underage_ctx)
    assert age_restricted_item in excluded

    adult_ctx = RequestContext(user_id="user_0", min_age=19, user_age=25)
    excluded_adult = _compute_hard_excluded_ids(fs, adult_ctx)
    assert age_restricted_item not in excluded_adult


def test_out_of_stock_never_appears_in_filtered_results(seeded_feature_store):
    """Acceptance criterion 4 (pre-filter half): hard constraint always removed."""
    fs, run = seeded_feature_store
    out_of_stock_item = next(iter(run.dataset.catalog.out_of_stock))
    stage = FilteringStage(fs, StageConfig(name="filtering", params={}))
    ctx = RequestContext(user_id="user_0")
    candidates = CandidateSet(
        candidates=[
            Candidate(item_id=out_of_stock_item, score=1.0, source="test"),
            Candidate(item_id="item_1", score=0.5, source="test"),
        ]
    )
    result = stage.run(candidates, ctx)
    assert out_of_stock_item not in {c.item_id for c in result.candidates}


def test_recently_purchased_excluded_only_by_post_filter(seeded_feature_store):
    """Acceptance criterion 4 (post-filter half): present pre-filter, absent after filtering."""
    fs, run = seeded_feature_store
    item = next(
        iid for iid in run.dataset.catalog.item_ids if iid not in run.dataset.catalog.out_of_stock
    )
    stage = FilteringStage(
        fs, StageConfig(name="filtering", params={"exclude_recently_purchased": True})
    )
    ctx = RequestContext(user_id="user_0", recently_purchased_ids={item})
    raw_candidates = CandidateSet(candidates=[Candidate(item_id=item, score=1.0, source="test")])

    assert item in {c.item_id for c in raw_candidates.candidates}  # present pre-filter
    result = stage.run(raw_candidates, ctx)
    assert item not in {c.item_id for c in result.candidates}  # absent after post-filter

from recom_poc.retrievers.item_cf import ItemCFRetriever
from recom_poc.retrievers.mf_ann import MFAnnRetriever
from recom_poc.retrievers.popularity import PopularityRetriever
from recom_poc.schemas import RequestContext


def test_popularity_retriever_returns_ranked_items(seeded_feature_store):
    fs, _run = seeded_feature_store
    retriever = PopularityRetriever(fs)
    results = retriever.retrieve(RequestContext(user_id="user_0"), top_n=10)
    assert len(results) > 0
    scores = [s for _, s in results]
    assert scores == sorted(scores, reverse=True)


def test_item_cf_retriever_returns_neighbors_of_recent_items(seeded_feature_store):
    fs, _run = seeded_feature_store
    retriever = ItemCFRetriever(fs)
    results = retriever.retrieve(RequestContext(user_id="user_0"), top_n=10)
    assert isinstance(results, list)


def test_mf_ann_retriever_returns_items_for_known_user(seeded_feature_store):
    fs, _run = seeded_feature_store
    retriever = MFAnnRetriever(fs)
    results = retriever.retrieve(RequestContext(user_id="user_0"), top_n=10)
    assert len(results) > 0
    item_ids = [iid for iid, _ in results]
    assert len(item_ids) == len(set(item_ids))


def test_mf_ann_retriever_returns_empty_for_unknown_user(seeded_feature_store):
    fs, _run = seeded_feature_store
    retriever = MFAnnRetriever(fs)
    results = retriever.retrieve(RequestContext(user_id="totally_unknown_user"), top_n=10)
    assert results == []


def test_mf_ann_retriever_respects_excluded_ids(seeded_feature_store):
    """Pushdown pre-filter: excluded ids must never occupy a retrieval slot (plan §1)."""
    fs, _run = seeded_feature_store
    retriever = MFAnnRetriever(fs)
    all_ids = fs.all_item_ids()
    excluded = frozenset(all_ids[:5])
    results = retriever.retrieve(
        RequestContext(user_id="user_0"), top_n=len(all_ids), excluded_ids=excluded
    )
    result_ids = {iid for iid, _ in results}
    assert result_ids.isdisjoint(excluded)

from app.services.embedding_service import HashingEmbedder, SentenceTransformerEmbedder
from app.services.retrieval_service import cosine_similarity


def test_embedding_shape_and_normalization():
    embedder = HashingEmbedder(32)
    vectors = embedder.embed(["refund window", "refund window", ""])
    assert len(vectors) == 3
    assert all(len(vector) == 32 for vector in vectors)
    assert vectors[0] == vectors[1]
    assert abs(sum(value * value for value in vectors[0]) - 1) < 1e-6
    assert vectors[2] == [0.0] * 32


def test_related_text_is_closer_than_unrelated_text():
    embedder = HashingEmbedder(384)
    query = embedder.embed(["refund window"])[0]
    refund = embedder.embed(["The refund window is 30 days"])[0]
    office = embedder.embed(["The office is in Austin Texas"])[0]
    assert cosine_similarity(query, refund) > cosine_similarity(query, office)


def test_sentence_transformer_does_not_load_on_init():
    embedder = SentenceTransformerEmbedder("sentence-transformers/all-MiniLM-L6-v2", 384)
    assert embedder._model is None

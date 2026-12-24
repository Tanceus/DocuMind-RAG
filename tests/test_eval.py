from eval.run_eval import evaluate


def test_strict_eval_cases_pass_with_hashing_embedder():
    report = evaluate("hashing")
    failed = [case["id"] for case in report["cases"] if case["strict"] and not case["passed"]]
    assert failed == []
    assert report["chunk_count"] >= 5


def test_failure_case_is_reported():
    report = evaluate("hashing")
    failure_ids = {case["id"] for case in report["failure_cases"]}
    assert "paraphrase-refund" in failure_ids
    paraphrase = next(case for case in report["cases"] if case["id"] == "paraphrase-refund")
    assert paraphrase["strict"] is False


def test_most_unanswerable_dev_questions_are_refused():
    # MiniLM refuses all 9. The hashing embedder scores one wrong chunk just above 0.5.
    summary = evaluate("hashing")["summary"]["dev"]
    assert summary["unanswerable_total"] == 9
    assert summary["unanswerable_refused"] >= 8


def test_holdout_split_is_reported_separately():
    summary = evaluate("hashing")["summary"]["holdout"]
    assert summary["answerable_total"] == 8
    assert summary["unanswerable_total"] == 8


def test_unanswerable_cases_do_not_count_as_retrieval_hits():
    cases = evaluate("hashing")["cases"]
    assert all((case["retrieval_hit"] is None) == case["expect_abstain"] for case in cases)


def test_eval_uses_the_same_top_k_as_the_api():
    from app.config import Settings

    assert evaluate("hashing")["top_k"] == Settings.model_fields["top_k"].default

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

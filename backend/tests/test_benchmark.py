import json

import pytest

from evaluation.benchmark import (
    load_topics,
    main,
    median,
    percentile,
    retrieval_metrics,
    run_benchmark,
    write_results,
)

MANDATORY = {
    "How pollution affects the ozone layer",
    "Artificial intelligence in education",
    "Electric vehicle battery technologies",
    "Solar energy versus wind energy",
    "Causes of climate change",
    "History of quantum computing",
    "Impact of social media on students",
    "Generative AI versus traditional machine learning",
    "Global semiconductor supply chains",
    "Water pollution and its environmental effects",
}


def test_topics_dataset_has_25_diverse_topics_and_mandatory_questions():
    topics = load_topics()
    assert len(topics) == 25
    assert len({topic["id"] for topic in topics}) == 25
    assert len({topic["category"] for topic in topics}) >= 10
    assert MANDATORY <= {topic["question"] for topic in topics}
    for topic in topics:
        assert len(topic["expected_angles"]) >= 4
        assert topic["rubric"]["evidence"]


def test_retrieval_metrics_and_percentiles():
    metrics = retrieval_metrics(["a", "x", "b"], {"a", "b", "c"})
    assert metrics["precision"] == round(2 / 3, 4)
    assert metrics["recall"] == round(2 / 3, 4)
    assert metrics["mrr"] == 1.0
    assert median([1, 3, 2]) == 2
    assert percentile(list(range(1, 101)), 95) == 95
    assert percentile([], 95) is None


def test_mock_benchmark_is_fair_and_offline():
    topics = load_topics()[:3]
    results = run_benchmark(topics)
    assert results["mode"] == "mock"
    assert results["live_calls_made"] is False
    for topic in topics:
        hashes = {
            row["evidence_hash"]
            for row in results["rows"]
            if row["topic_id"] == topic["id"] and row["benchmark"] != "retrieval"
        }
        assert len(hashes) == 1
    assert all(row["estimated_cost_usd"] is None for row in results["rows"])
    assert all(
        item["median_latency_seconds"] is not None
        and item["p95_latency_seconds"] is not None
        for item in results["aggregate"]
    )


def test_write_results_json_csv_markdown(tmp_path):
    results = run_benchmark(load_topics()[:2])
    paths = write_results(results, tmp_path)
    assert json.loads(paths["json"].read_text())["topics"] == 2
    assert "evidence_hash" in paths["csv"].read_text()
    markdown = paths["markdown"].read_text()
    assert "Mock" not in markdown or "mock" in markdown
    assert "unavailable" in markdown


def test_live_requires_double_opt_in(monkeypatch, tmp_path):
    monkeypatch.delenv("ARA_BENCHMARK_LIVE", raising=False)
    with pytest.raises(SystemExit):
        main(["--live", "--out-dir", str(tmp_path)])
    monkeypatch.setenv("ARA_BENCHMARK_LIVE", "1")
    with pytest.raises(SystemExit):
        main(["--live", "--out-dir", str(tmp_path)])


def test_mock_cli_writes_outputs(tmp_path):
    assert main(["--mock", "--limit", "2", "--out-dir", str(tmp_path)]) == 0
    assert (tmp_path / "benchmark.json").exists()
    assert (tmp_path / "benchmark.csv").exists()
    assert (tmp_path / "benchmark.md").exists()

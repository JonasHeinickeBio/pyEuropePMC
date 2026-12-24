"""``pyeuropepmc benchmark`` commands run against local files in ``tmp_path``.

``report``, ``profile`` and ``profile-memory`` output is covered in
tests/benchmark/test_benchmark_cli_and_runner_fixes.py.
"""

from __future__ import annotations

import json

import pytest

from pyeuropepmc.benchmark import DATASETS
from pyeuropepmc.utils.dependencies import is_dependency_available

pytestmark = pytest.mark.skipif(not is_dependency_available("typer"), reason="needs typer")

ARTICLE = """<?xml version="1.0"?>
<article>
<front><article-meta>
<article-id pub-id-type="pmcid">PMC9999999</article-id>
<title-group><article-title>Benchmark Test Article</article-title></title-group>
</article-meta></front>
<body><sec><title>Introduction</title><p>Some <italic>marked up</italic> text.</p></sec></body>
</article>
"""


@pytest.fixture
def xml_dir(tmp_path):
    path = tmp_path / "xml"
    path.mkdir()
    for number in ("1111111", "2222222"):
        (path / f"PMC{number}.xml").write_text(
            ARTICLE.replace("9999999", number), encoding="utf-8"
        )
    return path


def invoke(*args, **kwargs):
    from typer.testing import CliRunner

    from pyeuropepmc.cli import app

    return CliRunner().invoke(app, ["benchmark", *map(str, args)], **kwargs)


class TestListDatasets:
    def test_lists_every_registered_dataset(self):
        result = invoke("list-datasets")

        assert result.exit_code == 0, result.output
        for name, info in DATASETS.items():
            assert name in result.output
            assert info.description not in result.output

    def test_verbose_adds_descriptions(self):
        result = invoke("list-datasets", "--verbose")

        assert result.exit_code == 0, result.output
        for info in DATASETS.values():
            assert info.description in result.output

    def test_dataset_info(self):
        result = invoke("dataset-info", "pmc_sample_1943")

        assert result.exit_code == 0, result.output
        assert "Dataset: PMC_sample_1943" in result.output
        assert "File pattern : *.nxml" in result.output
        assert "Articles     : 1,943" in result.output

    def test_dataset_info_unknown_name(self):
        result = invoke("dataset-info", "no_such_dataset")

        assert result.exit_code == 1
        assert "Unknown dataset: 'no_such_dataset'" in result.output


class TestRunLocal:
    def test_run_prints_summary(self, xml_dir):
        result = invoke("run", "local", "--local-path", xml_dir)

        assert result.exit_code == 0, result.output
        assert "Articles available: 2" in result.output
        assert "Composite score  :" in result.output
        assert "Articles 2/2 successful (0 errors)" in result.output
        assert "Report saved to" not in result.output

    def test_limit_and_output_file(self, xml_dir, tmp_path):
        output = tmp_path / "reports" / "run.json"

        result = invoke("run", "local", "-l", xml_dir, "--limit", "1", "--output", output)

        assert result.exit_code == 0, result.output
        assert "Limit: 1 articles" in result.output
        assert f"Report saved to: {output}" in result.output
        saved = json.loads(output.read_text(encoding="utf-8"))
        assert [entry["article"] for entry in saved["article_results"]] == ["PMC1111111"]
        assert saved["metadata"]["stats"]["successful"] == 1

    def test_profiling_summary(self, xml_dir):
        result = invoke("run", "local", "-l", xml_dir, "--profile", "--profile-memory")

        assert result.exit_code == 0, result.output
        assert "Function-level profiling: enabled" in result.output
        assert "Memory profiling: enabled" in result.output
        assert "--- Function-Level Profiling ---" in result.output
        assert "--- Memory Profile ---" in result.output

    def test_empty_directory(self, tmp_path):
        result = invoke("run", "local", "--local-path", tmp_path)

        assert result.exit_code == 0, result.output
        assert "Composite score  : N/A" in result.output
        assert "Articles 0/0 successful" in result.output

    def test_local_without_path(self):
        result = invoke("run", "local")

        assert result.exit_code == 1
        assert "--local-path is required" in result.output

    def test_missing_directory(self, tmp_path):
        result = invoke("run", "local", "--local-path", tmp_path / "missing")

        assert result.exit_code == 1
        assert isinstance(result.exception, FileNotFoundError)
        assert "Dataset directory not found" in str(result.exception)

    def test_declining_the_download_aborts(self, tmp_path, monkeypatch):
        from pyeuropepmc.benchmark import BenchmarkDataset

        def no_download(*args, **kwargs):
            raise AssertionError("download() must not be called")

        monkeypatch.setattr(BenchmarkDataset, "download", no_download)

        result = invoke("run", "PLOS_1000", "--data-dir", tmp_path, input="n\n")

        assert result.exit_code == 1
        assert "not downloaded yet" in result.output
        assert "Aborting." in result.output


class TestRunFile:
    def test_writes_metrics_json(self, xml_dir, tmp_path):
        output = tmp_path / "metrics.json"

        result = invoke("run-file", xml_dir / "PMC1111111.xml", "--output", output)

        assert result.exit_code == 0, result.output
        assert "Benchmark Results: PMC1111111.xml" in result.output
        metrics = json.loads(output.read_text(encoding="utf-8"))
        assert f"Composite score  : {metrics['composite_score']:.4f}" in result.output
        for name in metrics["per_metric"]:
            assert name in result.output

    def test_without_output_writes_nothing(self, xml_dir, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)

        result = invoke("run-file", xml_dir / "PMC1111111.xml")

        assert result.exit_code == 0, result.output
        assert "Results saved to" not in result.output
        assert list(tmp_path.iterdir()) == [xml_dir]


class TestRunExtra:
    def test_writes_speed_and_coverage_results(self, xml_dir, tmp_path):
        output = tmp_path / "out" / "extra.json"

        result = invoke("run-extra", "--xml-dir", xml_dir, "--output", output)

        assert result.exit_code == 0, result.output
        saved = json.loads(output.read_text(encoding="utf-8"))
        assert saved["parse_speed"]["count"] == 2
        assert saved["parse_speed"]["errors"] == 0
        assert set(saved["parse_speed"]["all_times"]) == {"PMC1111111", "PMC2222222"}
        assert saved["content_coverage"]["article_count"] == 2
        # per article: the title section and the body section
        assert saved["content_coverage"]["total_sections"] == 4
        assert saved["content_coverage"]["block_types"] == {"heading": 2, "paragraph": 2}
        assert saved["content_coverage"]["inline_types"] == {"italic": 2}

    def test_broken_file_is_counted(self, xml_dir, tmp_path):
        (xml_dir / "PMC3333333.xml").write_text("<article><unclosed>", encoding="utf-8")
        output = tmp_path / "extra.json"

        result = invoke("run-extra", "--xml-dir", xml_dir, "--output", output)

        assert result.exit_code == 0, result.output
        assert "PMC3333333 — ERROR" in result.output
        assert "Errors:         1" in result.output
        assert json.loads(output.read_text(encoding="utf-8"))["parse_speed"]["errors"] == 1

    def test_no_parsable_file(self, tmp_path):
        (tmp_path / "PMC3333333.xml").write_text("<article><unclosed>", encoding="utf-8")
        output = tmp_path / "extra.json"

        result = invoke("run-extra", "--xml-dir", tmp_path, "--output", output)

        assert result.exit_code == 1
        assert "No successful parses!" in result.output
        assert not output.exists()


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ("run-file", "File not found"),
        ("profile", "File not found"),
        ("profile-memory", "File not found"),
        ("report", "Report not found"),
    ],
)
def test_missing_input_file(command, message, tmp_path):
    result = invoke(command, tmp_path / "missing")

    assert result.exit_code == 1
    assert message in result.output


def test_run_extra_missing_directory(tmp_path):
    result = invoke("run-extra", "--xml-dir", tmp_path / "missing")

    assert result.exit_code == 1
    assert "XML directory not found" in result.output


def test_run_extra_directory_without_articles(tmp_path):
    result = invoke("run-extra", "--xml-dir", tmp_path)

    assert result.exit_code == 1
    assert "No PMC*.xml files found" in result.output

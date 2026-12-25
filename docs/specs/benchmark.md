# Benchmark

Status: as built (main d90f3da1)

Source paths (under `src/pyeuropepmc/benchmark/`): `dataset.py`, `metrics.py`, `runner.py`, `report.py`, `profiler.py`, `memory.py`

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Measures how completely and how fast `FullTextXMLParser` extracts content from JATS XML. CLI commands are in [cli.md](cli.md).

## Public interface

```python
class BenchmarkDataset:
    def __init__(self, name: str, data_dir: str | Path | None = None, source: str | None = None,
                 local_path: str | Path | None = None)
    info / is_downloaded / article_count              # properties
    def download(self, force: bool = False, progress_callback: Any | None = None) -> Path
    def iter_articles(self) -> Iterator[Path]
    def get_article_paths(self, limit: int | None = None) -> list[Path]
    reset_cache() / to_dict()
def dataset_info(name: str) -> DatasetInfo | None

class BenchmarkRunner:
    def __init__(self, dataset: BenchmarkDataset | list[BenchmarkDataset], limit: int | None = None,
                 config: Any = None, report_title: str | None = None, skip_errors: bool = True,
                 profile: bool = False, profile_memory: bool = False, profile_top_n: int = 20)
    def run_all(self) -> BenchmarkReport

class BenchmarkReport:
    def __init__(self, title: str = "pyEuropePMC Benchmark Report")
    add_article_result, add_dataset_summary, set_metadata, aggregate_by_dataset,
    aggregate_overall, to_dict, to_json(indent=2), save_json(path, indent=2),
    load_json(path), print_summary(include_articles=False)

compute_all_metrics(parser, xml_content) -> dict[str, Any]
profile_text(xml_content), time_function, time_et_parse
MemoryTracker(nframe: int = 3), profile_memory(xml_content), profile_memory_blocks, profile_memory_fulltext
```

## Inputs and outputs

- Datasets: `PMC_sample_1943`, `biorxiv-10k-test-2000`, `PLOS_1000`, `eLife_984`, downloaded from the Hugging Face dataset `sciencialab/grobid-evaluation` into `~/pyeuropepmc_benchmark_data` by default. `local_path` uses a local XML folder.
- Metrics: `element_coverage`, `text_fidelity`, `section_accuracy`, `inline_recall`, `metadata_accuracy`, each with a `score`; `composite_score` is their unweighted mean (4 decimals); `per_metric` repeats the scores.
- Download needs the `benchmark` extra; token from `HUGGINGFACE_API_KEY` or `HF_TOKEN` (`dataset.py:362`), read only when `python-dotenv` imports.

## Invariants and error behaviour

`skip_errors=True` leaves out articles that fail to read or parse; `False` stops at the first. XML is parsed with `core.xml_parsing.parse_xml`.

## Limits and measured figures

No measured figure for this component in this specification. Published results are written into the repository README by `.github/workflows/benchmark.yml`.

## Tests

`tests/benchmark/` (`test_benchmark_suite.py`, `test_benchmark_cli_and_runner_fixes.py`, `test_archive_extraction_paths.py`). Items named as benchmarks are marked `benchmark` and are outside the default run.

## Known gaps on main

No defect shown by static reading.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).

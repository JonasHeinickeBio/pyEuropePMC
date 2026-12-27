# Citation walking

Status: as built (main d90f3da1)

Source paths: `src/pyeuropepmc/features/citations/walker.py`; related: `features/literature/article.py` (Europe PMC citations and references)

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Walk the citation graph from a seed paper through Semantic Scholar (cited-by, references or both) and deduplicate the result. Europe PMC citation and reference lists are in [article.md](article.md).

## Public interface

```python
class SnowballingStrategy:  FORWARD = "forward", BACKWARD = "backward", BOTH = "both"

class CitationWalker:                                       # walker.py:55
    def __init__(self, rate_limit_delay: float = 1.0, timeout: int = 30,
                 cache_config: CacheConfig | None = None, api_key: str | None = None,
                 skip_dedup: bool = False, dedup_mode: DedupMode = DedupMode.BALANCED) -> None
    def snowball(self, identifier: str, strategy: str = SnowballingStrategy.FORWARD,
                 max_papers: int = 100, max_depth: int = 1,
                 min_citations: int = 0) -> tuple[list[LiteratureResult], MergeReport]
    def get_citations(self, identifier: str, limit: int = 100) -> list[LiteratureResult]
    def get_references(self, identifier: str, limit: int = 100) -> list[LiteratureResult]
```

## Inputs and outputs

- `identifier`: DOI, PMID or Semantic Scholar paper id; `DOI:` and `PMID:` prefixes disambiguate.
- `strategy`: `forward` (papers citing the seed), `backward` (its references), `both`. Visited ids are tracked per direction.
- `snowball` returns records plus a `MergeReport`; an unresolved seed, a seed without a Semantic Scholar id or an empty walk gives `([], MergeReport())`.
- `LiteratureResult` fields are listed in [sources-unified-search.md](sources-unified-search.md).

## Invariants and error behaviour

- Internally uses `SemanticScholarClient` with the given delay, timeout, cache config and key ([enrichment.md](enrichment.md)).
- Citation and reference pages are fetched with `requests.get` directly (`walker.py:349,391`) with `timeout`; failures there return an empty list instead of raising.
- A strategy string other than the three values walks nothing and returns an empty result.

## Limits and measured figures

Defaults `max_papers=100`, `max_depth=1`. `max_depth=0` fetches the seed's direct citations or references only; the default 1 adds a second level, depth first. This also applies to `get_citations` and `get_references`, which call `snowball` with the default, so `limit` counts records of both levels together. Each paper is expanded with one request of at most 100 records (`_S2_PAGE_SIZE`, offset 0); there is no paging. No measured figure.

## Tests

`tests/features/citations/unit/test_citation_walker.py`; MCP tools `get_paper_citations`, `citation_snowball` under `tests/mcp/unit/`.

## Known gaps on main

- The direct `requests.get` calls bypass the shared session, its retries. The walker sleeps `rate_limit_delay` only after a successful page request.
- Failed page requests are indistinguishable from "no citations" in the returned list.
- The walker depends on Semantic Scholar only.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).

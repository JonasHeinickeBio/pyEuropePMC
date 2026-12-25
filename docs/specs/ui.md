# Web UI

Status: as built (main d90f3da1)

Source paths: `src/pyeuropepmc/ui/app.py`, `ui/__init__.py`, `ui/templates/` (`index.html`, `review.html`, `results.html`, `error.html`)

Back to [ARCHITECTURE.md](../ARCHITECTURE.md) and the [spec index](README.md).

## Purpose

Flask front end for the claim verification workflow: enter text, review claims, accept or reject, read the rewritten text and download a bibliography.

## Public interface

```python
def create_app(testing: bool = False) -> Flask      # ui/app.py:72
```

Started by `pyeuropepmc claim serve` ([cli.md](cli.md)) or `python -m pyeuropepmc.ui.app` (`127.0.0.1:5000`).

| Route | Method | Behaviour |
|---|---|---|
| `/` | GET | input form |
| `/workflow/<id>/review` | GET | claim review; 404 unknown id, 500 failed workflow |
| `/workflow/<id>/results` | GET | rewritten text and bibliography |
| `/api/workflow/start` | POST | runs the workflow synchronously (`llm_enabled=True`, `use_checkpointer=False`) |
| `/api/workflow/<id>/status` | GET | `workflow_id, status, progress, claims_count, output_complete` |
| `/api/workflow/<id>/decisions` | POST | runs `ClaimWriter(llm_enabled=True).write_report` |
| `/api/workflow/<id>/bibliography` | GET | `{content, filename, mimetype}` |
| `/api/workflow/<id>/claims` | GET | `{claims, review, decisions}` |

## Configuration

| Key | Default |
|---|---|
| `PYEUROPEPMC_UI_SECRET_KEY` | random per process |
| `PYEUROPEPMC_UI_DEBUG` | off; `1` enables debug for `python -m pyeuropepmc.ui.app` |

LLM settings are those of [agentic.md](agentic.md).

## Inputs and outputs

- Start: `{"text": str, "auto_accept": false, "bib_format": "bibtex"}`; answer `workflow_id`, `status` (`complete`, `needs_review`, `error`) and `redirect`.
- Decisions: `{"decisions": {claim_id: bool}}`.
- State is the module dictionary `_workflows` guarded by a lock. Workflow ids are 12 hex characters.

## Invariants and error behaviour

- Empty text or empty decisions: HTTP 400. Unknown workflow: 404.
- Workflow exceptions are logged; the client gets a generic message with HTTP 500. A workflow whose `supervisor_phase` is `failed` returns its `errors` list.
- `create_app` raises `ImportError` without Flask.

## Limits and measured figures

State is lost on restart and grows without a bound. No measured figure.

## Tests

`tests/unit/gui/test_ui_app.py`, `tests/unit/gui/test_ui_app_coverage.py` (marked `gui` by path).

## Known gaps on main

- No authentication and no CSRF protection on the routes.
- `_bib_to_ris` writes the `TY  - JOUR` line once for the whole file instead of once per record (`ui/app.py`, `_bib_to_ris`).
- `pyeuropepmc.__init__` treats `create_app` as optional (`None` when unavailable), but `ui/app.py:35-42` guards the Flask import itself, so without Flask the call raises `ImportError` instead.
- `ui/app.py` imports the LangGraph workflow at module level.
- `tornado` is listed in the `ui` extra; no import of it was found.
- mypy errors are ignored for `ui.*`.

See ARCHITECTURE.md, section [2.8 Partial or broken on main](../ARCHITECTURE.md#28-partial-or-broken-on-main).

"""
Web UI for the multi-agent claim verification workflow.

Provides a Flask web application that wraps the LangGraph-based
``SupervisorClaimWorkflow`` with:

- Text input page: enter sentences/paragraphs for analysis
- Claim review page: browse claims with evidence, accept/reject
- Results page: view improved text, download bibliography
- REST API for programmatic access and async workflow execution

The UI stores workflow state in memory (suitable for single-user or
development use).  For production, replace with a database backend.

The UI has no authentication.  Requests addressed to a host name other than
``127.0.0.1``, ``localhost`` or ``::1`` are refused (``pyeuropepmc claim serve
--host`` with another address lifts this; behind your own server set
``app.config["UI_ALLOWED_HOSTS"]`` to your host names, or to ``None``).
A request body is limited to 256 KiB and the input text to 50,000 characters,
two workflows run at once (further ones get HTTP 429) and the newest 100 are
kept.

Usage
-----
Start the development server::

    python -m pyeuropepmc.ui.app

Or programmatically within an existing Flask app::

    from pyeuropepmc.ui.app import create_app
    app = create_app()
    app.run()
"""

from pyeuropepmc.ui.app import create_app

__all__ = ["create_app"]

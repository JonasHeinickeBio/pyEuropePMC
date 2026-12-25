"""Request limits of the review UI and escaping in its BibTeX download."""

from threading import BoundedSemaphore

import pytest
from typer.testing import CliRunner

pytest.importorskip("flask")

from pyeuropepmc.cli.claim import claim_app
from pyeuropepmc.ui import app as ui_app

pytestmark = pytest.mark.gui


class FakeGraph:
    def invoke(self, **kwargs):
        return {"source_text": kwargs["source_text"], "supervisor_phase": "done"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(ui_app, "build_supervisor_graph", lambda **kwargs: FakeGraph())
    monkeypatch.setattr(ui_app, "_workflows", {})
    with ui_app.create_app(testing=True).test_client() as test_client:
        yield test_client


def start(client, payload, **kwargs):
    return client.post("/api/workflow/start", json=payload, **kwargs)


@pytest.mark.parametrize("host", ["127.0.0.1:5000", "localhost:5000", "[::1]:5000"])
def test_local_host_names_are_served(client, host):
    assert client.get("/", headers={"Host": host}).status_code == 200


def test_other_host_name_is_refused(client):
    response = start(client, {"text": "A claim."}, headers={"Host": "ui.example.org:5000"})

    assert response.status_code == 400
    assert ui_app._workflows == {}


@pytest.mark.parametrize("payload", [["A claim."], {"text": 5}])
def test_body_of_the_wrong_shape_is_refused(client, payload):
    assert start(client, payload).status_code == 400


def test_long_text_is_refused(client):
    response = start(client, {"text": "a" * (ui_app.MAX_TEXT_CHARS + 1)})

    assert response.status_code == 413
    assert response.get_json()["status"] == "error"


def test_large_body_is_refused(client):
    response = start(client, {"text": "A claim.", "pad": "a" * ui_app.MAX_REQUEST_BYTES})

    assert response.status_code == 413
    assert response.get_json()["status"] == "error"


def test_runs_beyond_the_limit_are_refused(client, monkeypatch):
    slots = BoundedSemaphore(1)
    monkeypatch.setattr(ui_app, "_run_slots", slots)

    with slots:
        assert start(client, {"text": "A claim."}).status_code == 429
    # A finished run gives its slot back.
    assert start(client, {"text": "A claim."}).status_code == 200
    assert start(client, {"text": "A claim."}).status_code == 200


def test_oldest_workflows_are_dropped(client, monkeypatch):
    monkeypatch.setattr(ui_app, "MAX_WORKFLOWS", 2)

    ids = [start(client, {"text": "A claim."}).get_json()["workflow_id"] for _ in range(3)]

    assert list(ui_app._workflows) == ids[1:]


@pytest.mark.parametrize(
    ("host", "allowed"), [("127.0.0.1", ui_app.LOCAL_HOSTS), ("0.0.0.0", None)]
)
def test_serve_limits_host_names_only_on_a_local_address(monkeypatch, host, allowed):
    apps = []
    monkeypatch.setattr("flask.Flask.run", lambda self, **kwargs: apps.append(self))

    result = CliRunner().invoke(claim_app, ["serve", "--host", host])

    assert result.exit_code == 0, result.output
    assert apps[0].config["UI_ALLOWED_HOSTS"] == allowed


def test_bibtex_download_escapes_record_text():
    bibtex = ui_app._bib_to_bibtex(
        [
            {
                "title": "50% of A_B & C}",
                "author": "Smith J",
                "url": "https://example.org/a_b}\\c",
            }
        ]
    )

    assert "title = {50\\% of A\\_B \\& C\\%7D}," in bibtex
    assert "url = {https://example.org/a_b%7D%5Cc}," in bibtex
    assert "author = {Smith J}," in bibtex

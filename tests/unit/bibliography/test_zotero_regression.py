"""ZoteroClient against the real pyzotero client with canned HTTP responses."""

from functools import partial
import importlib.util
import json
import sys
from unittest.mock import patch

import pytest

from pyeuropepmc.features.bibliography import zotero
from pyeuropepmc.features.bibliography.models import Reference
from pyeuropepmc.features.bibliography.zotero import ZoteroClient

httpx2 = pytest.importorskip("httpx2")
pyzotero = pytest.importorskip("pyzotero")
errors = pytest.importorskip("pyzotero.errors")

RESOLVER = "pyeuropepmc.features.bibliography.reference.ReferenceResolver"

ITEM = {
    "key": "ABCD1234",
    "version": 7,
    "data": {
        "key": "ABCD1234",
        "itemType": "journalArticle",
        "title": "Zotero test paper",
        "creators": [
            {"creatorType": "author", "lastName": "Curie", "firstName": "Marie"},
            {"creatorType": "author", "name": "The Consortium"},
            {"creatorType": "author", "lastName": "Plato"},
            {"creatorType": "author"},
            "not a dict",
        ],
        "DOI": "10.1000/xyz",
        "extra": "Cited: 3\nPMID: 12345",
        "date": "March 2024",
        "publicationTitle": "Journal of Tests",
        "volume": "4",
        "issue": "2",
        "pages": "1-9",
        "collections": ["OLD00000"],
    },
}
BIBTEX = "@article{curie2024zotero,\n  title = {Zotero test paper},\n}\n"


class FakeZotero:
    """Records requests and answers them from a queue of responses."""

    def __init__(self):
        self.requests = []
        self.responses = []

    def __call__(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def reply(self, payload=None, status=200, **kwargs):
        if payload is not None:
            kwargs["json"] = payload
        self.responses.append(httpx2.Response(status, **kwargs))

    @property
    def last_url(self):
        return self.requests[-1].url


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("ZOTERO_LIBRARY_ID", "ZOTERO_API_KEY", "ZOTERO_LOCAL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def server(monkeypatch):
    fake = FakeZotero()
    http = httpx2.Client(transport=httpx2.MockTransport(fake))
    monkeypatch.setattr(zotero, "_PyZotero", partial(pyzotero.Zotero, client=http))
    monkeypatch.setattr(zotero, "ZOTERO_AVAILABLE", True)
    yield fake
    http.close()


@pytest.fixture
def client(server):
    return ZoteroClient(library_id="42", api_key="secret")


class TestConfiguration:
    def test_remote_user_library(self, server, client):
        server.reply([])
        client.get_collections()
        request = server.requests[0]
        assert request.url.host == "api.zotero.org"
        assert request.url.path == "/users/42/collections"
        assert request.headers["Authorization"] == "Bearer secret"

    def test_group_library(self, server):
        server.reply([])
        ZoteroClient(library_id="9", library_type="group", api_key="k").get_collections()
        assert server.last_url.path == "/groups/9/collections"

    def test_credentials_from_environment(self, server, monkeypatch):
        monkeypatch.setenv("ZOTERO_LIBRARY_ID", "77")
        monkeypatch.setenv("ZOTERO_API_KEY", "env-key")
        server.reply([])
        ZoteroClient().get_collections()
        assert server.last_url.path == "/users/77/collections"
        assert server.requests[0].headers["Authorization"] == "Bearer env-key"

    @pytest.mark.parametrize("env_value", [None, "1", "TRUE"])
    def test_local_library_sends_no_api_key(self, server, monkeypatch, env_value):
        if env_value:
            monkeypatch.setenv("ZOTERO_LOCAL", env_value)
        server.reply([])
        ZoteroClient(library_id="0", api_key="secret", local=env_value is None).get_collections()
        request = server.requests[0]
        assert (request.url.host, request.url.port) == ("127.0.0.1", 23119)
        assert request.url.path == "/api/users/0/collections"
        assert "Authorization" not in request.headers

    def test_underlying_client_is_created_once(self, server, client):
        assert client._client is client._client


class TestRetrieval:
    def test_search_sends_filters_and_limit(self, server, client):
        server.reply([ITEM])
        items = client.search(
            "curie", limit=5, item_type="book", tag=["to read", "physics"], qmode="everything"
        )
        assert items == [ITEM]
        params = server.last_url.params
        assert server.last_url.path == "/users/42/items"
        assert params["limit"] == "5"
        assert params["q"] == "curie"
        assert params["qmode"] == "everything"
        assert params["itemType"] == "book"
        assert params.get_list("tag") == ["to read", "physics"]

    def test_search_with_single_tag(self, server, client):
        server.reply([])
        client.search(tag="to read")
        assert server.last_url.params.get_list("tag") == ["to read"]

    def test_search_caps_limit_at_100(self, server, client):
        server.reply([])
        client.search("x", limit=500)
        assert server.last_url.params["limit"] == "100"

    def test_search_without_filters_lists_top_level_items(self, server, client):
        server.reply([ITEM])
        assert client.search(limit=3) == [ITEM]
        assert server.last_url.path == "/users/42/items/top"
        assert server.last_url.params["limit"] == "3"

    def test_search_within_collection(self, server, client):
        server.reply([ITEM])
        assert client.search("curie", limit=2, collection_key="COLL0001") == [ITEM]
        assert server.last_url.path == "/users/42/collections/COLL0001/items"
        assert server.last_url.params["q"] == "curie"
        assert server.last_url.params["limit"] == "2"

    def test_get_item(self, server, client):
        server.reply([ITEM])
        assert client.get_item("ABCD1234") == ITEM
        assert server.last_url.params["itemKey"] == "ABCD1234"

    def test_get_missing_item(self, server, client):
        server.reply([])
        assert client.get_item("NOPE0000") is None

    def test_get_collections(self, server, client):
        collection = {"key": "COLL0001", "data": {"name": "Reading"}}
        server.reply([collection])
        assert client.get_collections() == [collection]

    @pytest.mark.parametrize("collection_key", [None, "COLL0001"])
    def test_get_tags(self, server, client, collection_key):
        server.reply([{"tag": "a"}, {"tag": "b"}])
        assert client.get_tags(collection_key) == ["a", "b"]
        assert server.last_url.path == "/users/42/tags"
        assert server.last_url.params.get("collectionKey") == collection_key

    def test_get_recent(self, server, client):
        server.reply([ITEM])
        assert client.get_recent(limit=200) == [ITEM]
        params = server.last_url.params
        assert (params["sort"], params["direction"], params["limit"]) == (
            "dateAdded",
            "desc",
            "100",
        )


class TestBibtexExport:
    @pytest.mark.parametrize(
        ("keys", "sent"), [("AAAA1111", "AAAA1111"), (["AAAA1111", "BBBB2222"], None)]
    )
    def test_returns_bibtex_source(self, server, client, keys, sent):
        server.reply(text=BIBTEX, headers={"Content-Type": "application/x-bibtex"})
        assert client.get_bibtex(keys) == BIBTEX
        assert server.last_url.params["format"] == "bibtex"
        assert server.last_url.params["itemKey"] == (sent or "AAAA1111,BBBB2222")

    def test_extra_parameters_are_sent(self, server, client):
        server.reply(text=BIBTEX, headers={"Content-Type": "application/x-bibtex"})
        client.get_bibtex("AAAA1111", sort="title")
        assert server.last_url.params["sort"] == "title"
        assert server.last_url.params["format"] == "bibtex"

    def test_list_results_are_joined(self, client):
        with patch.object(zotero, "_PyZotero") as mock_zotero:
            mock_zotero.return_value.items.return_value = ["@a{x,}", "@b{y,}"]
            assert client.get_bibtex(["x", "y"]) == "@a{x,}\n\n@b{y,}"


class TestConversion:
    def test_item_to_reference(self, client):
        ref = client.item_to_reference(ITEM)
        assert ref.source == "zotero"
        assert ref.title == "Zotero test paper"
        assert ref.authors == ["Curie, Marie", "The Consortium", "Plato"]
        assert (ref.year, ref.pmid, ref.doi) == (2024, "12345", "10.1000/xyz")
        assert (ref.entry_type, ref.journal) == ("article", "Journal of Tests")

    def test_bare_data_dict_with_unknown_type(self, client):
        ref = client.item_to_reference({"itemType": "letter", "journalName": "Old Journal"})
        assert (ref.entry_type, ref.journal) == ("misc", "Old Journal")
        assert (ref.year, ref.pmid, ref.authors) == (None, None, [])

    @pytest.mark.parametrize(
        ("date", "year"),
        [("2021-05-01", 2021), ("12 May 1999", 1999), ("n.d.", None), ("vol 12", None)],
    )
    def test_year_from_date(self, client, date, year):
        assert client.item_to_reference({"date": date}).year == year

    def test_pmid_mentioned_mid_line_is_ignored(self, client):
        assert client.item_to_reference({"extra": "see PMID: 1"}).pmid is None

    def test_item_to_bibentry(self, client):
        entry = client.item_to_bibentry(ITEM, citation_key="key1")
        assert (entry.citation_key, entry.entry_type) == ("key1", "article")
        assert entry.fields["doi"] == "10.1000/xyz"
        assert entry.fields["number"] == "2"


class TestApiFailures:
    @pytest.mark.parametrize(
        ("status", "error"),
        [
            (403, errors.UserNotAuthorisedError),
            (404, errors.ResourceNotFoundError),
            (500, errors.HTTPError),
        ],
    )
    @pytest.mark.parametrize(
        ("method", "args"),
        [
            ("search", ("x",)),
            ("get_item", ("ABCD1234",)),
            ("get_collections", ()),
            ("get_tags", ()),
            ("get_recent", ()),
            ("get_bibtex", ("ABCD1234",)),
        ],
    )
    def test_http_errors_reach_the_caller(self, server, client, method, args, status, error):
        server.reply(status=status, text="denied")
        with pytest.raises(error):
            getattr(client, method)(*args)

    def test_zotero_not_running(self, server):
        server.responses.append(httpx2.ConnectError("connection refused"))
        with pytest.raises(httpx2.ConnectError):
            ZoteroClient(library_id="0", local=True).get_collections()


REF = Reference(
    title="Zotero test paper",
    authors=["Curie, Marie", "The Consortium"],
    year=2024,
    pmid="12345",
    doi="10.1000/xyz",
    entry_type="inproceedings",
)
CREATED = {
    "successful": {"0": ITEM},
    "success": {"0": "ABCD1234"},
    "unchanged": {},
    "failed": {},
}


class TestAddPaper:
    def test_creates_item_and_adds_it_to_collection(self, server, client):
        server.reply(CREATED)
        server.reply(status=204)
        with patch(RESOLVER) as resolver:
            resolver.return_value.resolve_doi.return_value = REF
            assert client.add_paper(doi="10.1000/xyz", collection_key="NEW00000") == CREATED

        create, patch_request = server.requests
        assert (create.method, create.url.path) == ("POST", "/users/42/items")
        (sent,) = json.loads(create.content)
        assert sent["itemType"] == "conferencePaper"
        assert sent["date"] == "2024"
        assert sent["extra"] == "PMID: 12345"
        assert sent["creators"] == [
            {"creatorType": "author", "lastName": "Curie", "firstName": "Marie"},
            {"creatorType": "author", "name": "The Consortium"},
        ]
        assert patch_request.method == "PATCH"
        assert patch_request.url.path == "/users/42/items/ABCD1234"
        assert json.loads(patch_request.content) == {"collections": ["OLD00000", "NEW00000"]}
        assert patch_request.headers["If-Unmodified-Since-Version"] == "7"

    def test_by_arxiv_id(self, server, client):
        server.reply(CREATED)
        with patch(RESOLVER) as resolver:
            resolver.return_value.resolve_arxiv.return_value = REF
            assert client.add_paper(arxiv_id="2401.00001") == CREATED
        resolver.return_value.resolve_arxiv.assert_called_once_with("2401.00001")
        assert len(server.requests) == 1

    def test_by_title(self, server, client):
        server.reply(CREATED)
        with patch(RESOLVER) as resolver:
            resolver.return_value.search_by_title.return_value = [REF]
            assert client.add_paper(title="Zotero test paper") == CREATED
        resolver.return_value.search_by_title.assert_called_once_with("Zotero test paper", limit=1)

    @pytest.mark.parametrize("kwargs", [{}, {"title": "unknown"}])
    def test_unresolved_paper_is_not_written(self, server, client, kwargs):
        with patch(RESOLVER) as resolver:
            resolver.return_value.search_by_title.return_value = []
            assert client.add_paper(**kwargs) is None
        assert server.requests == []

    def test_local_library_is_read_only(self, server):
        with patch(RESOLVER) as resolver:
            assert ZoteroClient(library_id="0", local=True).add_paper(doi="10.1/x") is None
        resolver.assert_not_called()
        assert server.requests == []

    def test_rejected_write_returns_none_and_logs(self, server, client, caplog):
        server.reply(status=403, text="Write access denied")
        with patch(RESOLVER) as resolver:
            resolver.return_value.resolve_doi.return_value = REF
            assert client.add_paper(doi="10.1000/xyz") is None
        assert "Failed to add paper to Zotero" in caplog.text


class TestMissingPyzotero:
    def test_module_imports_and_client_refuses(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "pyzotero", None)
        # A separate copy, so the module other tests use is left alone.
        spec = importlib.util.spec_from_file_location("_zotero_without_extra", zotero.__file__)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        assert module.ZOTERO_AVAILABLE is False
        with pytest.raises(ImportError, match=r"pyeuropepmc\[zotero\]"):
            module.ZoteroClient(library_id="1", api_key="k")

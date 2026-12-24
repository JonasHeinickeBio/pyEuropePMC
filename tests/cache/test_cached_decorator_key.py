"""The default key of the cached() decorator."""

import pytest

from pyeuropepmc.cache.cache import CacheBackend, CacheConfig, cached

pytestmark = pytest.mark.unit


def test_reordered_positional_arguments_are_cached_separately():
    backend = CacheBackend(CacheConfig())

    @cached(backend, "sub")
    def subtract(a, b):
        return a - b

    assert subtract(5, 2) == 3
    assert subtract(2, 5) == -3
    assert subtract(5, 2) == 3


def test_reordered_list_keyword_is_cached_separately():
    backend = CacheBackend(CacheConfig())

    @cached(backend, "first")
    def first(items=()):
        return items[0]

    assert first(items=[1, 2]) == 1
    assert first(items=[2, 1]) == 2


def test_arguments_differing_only_in_whitespace_are_cached_separately():
    backend = CacheBackend(CacheConfig())

    @cached(backend, "length")
    def length(text):
        return len(text)

    assert length("a b") == 3
    assert length("a  b") == 4


def test_each_instance_has_its_own_method_entries():
    backend = CacheBackend(CacheConfig())

    class Source:
        def __init__(self, name):
            self.name = name

        def __repr__(self):
            return "Source()"

        @cached(backend, "fetch")
        def fetch(self, key):
            return f"{self.name}:{key}"

    first, second = Source("a"), Source("b")
    assert first.fetch(1) == "a:1"
    assert second.fetch(1) == "b:1"


def test_wrapped_bound_methods_have_their_own_entries():
    backend = CacheBackend(CacheConfig())

    class Source:
        def __init__(self, name):
            self.name = name

        def fetch(self, key):
            return f"{self.name}:{key}"

    first = cached(backend, "fetch")(Source("a").fetch)
    second = cached(backend, "fetch")(Source("b").fetch)
    assert first(1) == "a:1"
    assert second(1) == "b:1"


def test_a_new_object_does_not_reuse_the_entry_of_a_collected_one():
    backend = CacheBackend(CacheConfig())

    class Item:
        def __init__(self, value):
            self.value = value

    @cached(backend, "read")
    def read(item):
        return item.value

    # CPython usually gives the next object the address of the one just freed.
    assert [read(Item(value)) for value in range(20)] == list(range(20))


def test_functions_with_the_same_name_do_not_share_entries():
    backend = CacheBackend(CacheConfig())

    class First:
        @staticmethod
        @cached(backend, "shared")
        def load(key):
            return "first"

    class Second:
        @staticmethod
        @cached(backend, "shared")
        def load(key):
            return "second"

    assert First.load(1) == "first"
    assert Second.load(1) == "second"


@pytest.mark.parametrize(
    "one, other",
    [
        (((1,), {}), ((), {"key": 1})),
        (((1,), {}), ((1, "x"), {})),
        ((({"a": 1, "b": 2},), {}), (({"b": 2, "a": 1},), {})),
        ((({0, 8},), {}), (({8, 0},), {})),
    ],
    ids=["keyword", "default", "dict-order", "set-order"],
)
def test_equivalent_calls_share_one_entry(one, other):
    backend = CacheBackend(CacheConfig())
    calls = []

    @cached(backend, "lookup")
    def lookup(key, mode="x"):
        calls.append(key)
        return "value"

    lookup(*one[0], **one[1])
    lookup(*other[0], **other[1])

    assert len(calls) == 1

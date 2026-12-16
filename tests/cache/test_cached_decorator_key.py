"""The default key of the cached() decorator depends on the order of the arguments."""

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

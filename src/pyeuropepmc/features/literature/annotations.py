"""
AnnotationsClient for Europe PMC Annotations API.

This module provides access to text-mining annotations from Europe PMC,
supporting retrieval of entities, sentences, and relationships in JSON-LD format
according to the W3C Open Annotation Data Model.
"""

import logging
import re
from typing import Any

from pyeuropepmc.cache.cache import CacheBackend, CacheConfig
from pyeuropepmc.core.base import BaseAPIClient
from pyeuropepmc.core.error_codes import ErrorCodes
from pyeuropepmc.core.exceptions import APIClientError, ParsingError, ValidationError
from pyeuropepmc.features.fulltext.annotation_parser import normalize_annotations_response

# annotationsByEntity answers any pageSize outside 1-8 with HTTP 400.
_ENTITY_MAX_PAGE_SIZE = 8
# Europe PMC documents at most 8 IDs in `articleIds` of annotationsByArticleIds.
_MAX_IDS_PER_REQUEST = 8
# A PMID, a PMCID or "SOURCE:ID" such as "PMC:123" or "PPR:PPR1".
_ARTICLE_ID = re.compile(r"\d+|PMC\d+|[A-Z]{3}:[A-Za-z0-9]+")

__all__ = ["AnnotationsClient"]


class AnnotationsClient(BaseAPIClient):
    """
    Client for text-mining annotations via Europe PMC Annotations API.

    Provides methods to retrieve:
    - Annotations by article IDs
    - Annotations by entity types (CHEBI, GO, Disease, etc.)
    - Annotations by provider (Europe PMC, Pubtator, etc.)
    - Entity mentions, sentences, and relationships

    All annotations are returned in JSON-LD format following the
    W3C Open Annotation Data Model.

    Supports optional response caching to improve performance.
    """

    ANNOTATIONS_BASE_URL: str = "https://www.ebi.ac.uk/europepmc/annotations_api/"

    def __init__(
        self,
        rate_limit_delay: float = 1.0,
        cache_config: CacheConfig | None = None,
    ) -> None:
        """
        Initialize the AnnotationsClient.

        Args:
            rate_limit_delay: Delay between requests in seconds (default: 1.0)
            cache_config: Optional cache configuration. If None, caching is disabled.

        Examples:
            >>> client = AnnotationsClient()
            >>> # With caching enabled
            >>> from pyeuropepmc.cache.cache import CacheConfig
            >>> client = AnnotationsClient(cache_config=CacheConfig(enabled=True))
        """
        super().__init__(rate_limit_delay=rate_limit_delay)
        self.logger = logging.getLogger(__name__)

        # Initialize cache (disabled by default for backward compatibility)
        if cache_config is None:
            cache_config = CacheConfig(enabled=False)

        self._cache = CacheBackend(cache_config)
        cache_status = "enabled" if cache_config.enabled else "disabled"
        self.logger.info(f"AnnotationsClient initialized with cache {cache_status}")

    def __enter__(self) -> "AnnotationsClient":
        """Enter the runtime context related to this object."""
        return self

    def __repr__(self) -> str:
        """Return a string representation of the client."""
        status = "closed" if self.is_closed else "active"
        return (
            f"{self.__class__.__name__}(rate_limit_delay={self.rate_limit_delay}, status={status})"
        )

    def close(self) -> None:
        """Close the client and release resources including cache."""
        if self._cache:
            self._cache.close()
        return super().close()

    def get_annotations_by_article_ids(
        self,
        article_ids: list[str],
        section: str | None = None,
        provider: str | None = None,
        annotation_type: str | None = None,
        format: str = "JSON-LD",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Retrieve annotations for specific article IDs.

        Args:
            article_ids: List of article identifiers (e.g., ['PMC1234567', 'PMC2345678'])
            section: Section to retrieve annotations from - 'abstract', or 'fulltext'.
                If omitted or None, retrieves annotations from the entire article.
            provider: Filter by annotation provider (e.g., 'Europe PMC', 'Pubtator')
            annotation_type: Filter by annotation type (e.g., 'Gene', 'Disease', 'Chemical')
            format: Response format - 'JSON-LD' (default), 'JSON', or 'XML'
            **kwargs: Additional query parameters

        Returns:
            Dict containing annotations in JSON-LD format

        Raises:
            ValidationError: If article_ids are invalid or empty
            APIClientError: If the API request fails

        Examples:
            >>> client = AnnotationsClient()
            >>> annotations = client.get_annotations_by_article_ids(['PMC1234567'])
            >>> # Filter by entity type
            >>> annotations = client.get_annotations_by_article_ids(
            ...     ['PMC1234567'],
            ...     annotation_type='Gene'
            ... )
        """
        if not article_ids or not isinstance(article_ids, list):
            context = {"article_ids": article_ids}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="article_ids",
                actual_value=article_ids,
            )

        self._validate_section(section)
        if format:
            self._validate_format(format)

        params = self._build_annotation_params(
            article_ids=article_ids,
            section=section,
            provider=provider,
            annotation_type=annotation_type,
            format=format,
            **kwargs,
        )

        return self._get_annotations_with_cache(
            endpoint="annotationsByArticleIds",
            params=params,
            article_ids_str=params["articleIds"],
        )

    def get_annotations_batch(self, article_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        """
        Retrieve the annotations of many articles, grouped by article ID.

        The IDs are requested 8 at a time, one request after the other.

        Args:
            article_ids: PMIDs (``"16004729"``), PMCIDs (``"PMC3359311"``) or
                ``"SOURCE:ID"`` strings (``"PPR:PPR12345"``)

        Returns:
            Dict from each ID, as given apart from surrounding whitespace, to the list of
            its annotations as the API returns them with ``format="JSON"``. An ID the
            API sent no record for has no key; a record without annotations gives an
            empty list. An empty ``article_ids`` gives ``{}`` without a request.

        Raises:
            ValidationError: If article_ids is not a list or holds an unreadable ID;
                raised before any request
            APIClientError: If a request fails; results of earlier requests are not returned
            ParsingError: If a response is not a list of article records

        Examples:
            >>> client = AnnotationsClient()
            >>> found = client.get_annotations_batch(["16004729", "PMC3359311"])
            >>> missing = {"16004729", "PMC3359311"} - found.keys()
        """
        if not isinstance(article_ids, list):
            raise ValidationError(
                ErrorCodes.VALID001,
                context={"article_ids": article_ids},
                field_name="article_ids",
                actual_value=article_ids,
            )

        # Request ID ("MED:1", "PMC:2") -> the spellings the caller used for it.
        requested: dict[str, list[str]] = {}
        for article_id in article_ids:
            given = str(article_id).strip()
            if not _ARTICLE_ID.fullmatch(given):
                raise ValidationError(
                    ErrorCodes.VALID001,
                    context={"article_id": article_id},
                    field_name="article_ids",
                    actual_value=article_id,
                )
            key = f"MED:{given}" if given.isdigit() else self._normalize_article_ids([given])[0]
            requested.setdefault(key, []).append(given)

        keys = list(requested)
        grouped: dict[str, list[dict[str, Any]]] = {}
        for start in range(0, len(keys), _MAX_IDS_PER_REQUEST):
            chunk = keys[start : start + _MAX_IDS_PER_REQUEST]
            records = self.get_annotations_by_article_ids(chunk, format="JSON")["raw"]
            if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
                raise ParsingError(ErrorCodes.PARSE004, {"article_ids": chunk})
            for record in records:
                for key in self._record_ids(record).intersection(chunk):
                    for given in requested[key]:
                        grouped[given] = record.get("annotations") or []
        return grouped

    @staticmethod
    def _record_ids(record: dict[str, Any]) -> set[str]:
        """Request IDs that an article record of an annotations response answers."""
        source, ext_id = record.get("source"), str(record.get("extId"))
        ids = {f"{source}:{ext_id}"}
        if source == "PMC":
            ids.add(f"PMC:{ext_id.removeprefix('PMC')}")
        if record.get("pmcid"):
            ids.add(f"PMC:{str(record['pmcid']).removeprefix('PMC')}")
        return ids

    def _build_annotation_params(
        self,
        article_ids: list[str],
        section: str | None,
        provider: str | None,
        annotation_type: str | None,
        format: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Build parameters dictionary for annotation API calls.

        Args:
            article_ids: List of article identifiers
            section: Section to retrieve annotations from
            provider: Filter by annotation provider
            annotation_type: Filter by annotation type
            format: Response format
            **kwargs: Additional query parameters

        Returns:
            Dictionary of API parameters
        """
        normalized_ids = self._normalize_article_ids(article_ids)
        article_ids_str = ",".join(normalized_ids)

        params: dict[str, Any] = {
            "articleIds": article_ids_str,
            "format": format,
            **kwargs,
        }

        if section is not None and section != "all":
            params["section"] = section

        if provider:
            params["provider"] = provider
        if annotation_type:
            params["type"] = annotation_type

        return params

    def _normalize_article_ids(self, article_ids: list[str]) -> list[str]:
        """Normalize article IDs to ensure proper format.

        Args:
            article_ids: List of article identifiers

        Returns:
            List of normalized article IDs
        """
        normalized = []
        for aid in article_ids:
            aid_str = str(aid).strip()
            if aid_str.startswith("PMC") and ":" not in aid_str:
                aid_str = f"PMC:{aid_str[3:]}"
            normalized.append(aid_str)
        return normalized

    def _get_annotations_with_cache(
        self,
        endpoint: str,
        params: dict[str, Any],
        article_ids_str: str,
    ) -> dict[str, Any]:
        """Retrieve annotations with caching support.

        Args:
            endpoint: API endpoint name
            params: Request parameters
            article_ids_str: String of article IDs for logging

        Returns:
            Raw JSON response as dict
        """
        cache_key = self._cache._normalize_key("annotations_by_ids", **params)
        try:
            cached_result = self._cache.get(cache_key)
            if cached_result is not None:
                self.logger.info(f"Cache hit for annotations: {article_ids_str[:50]}")
                return dict(cached_result)
        except Exception as e:
            self.logger.warning(f"Cache lookup failed: {e}. Proceeding with API request.")

        self.logger.info(f"Retrieving annotations for article IDs: {article_ids_str[:50]}...")

        try:
            response = self._get_annotations(endpoint, params=params)
            result = response.json()
            result_dict = normalize_annotations_response(result)

            try:
                self._cache.set(cache_key, result_dict, tag="annotations")
            except Exception as e:
                self.logger.warning(f"Failed to cache annotations: {e}")

            return result_dict
        except APIClientError:
            # _get's error already names the failure (HTTP404, RATE429, ...).
            self.logger.error("Failed to retrieve annotations for article IDs")
            raise
        except Exception as e:
            error_context: dict[str, Any] = {
                "article_ids": article_ids_str,
                "endpoint": endpoint,
            }
            self.logger.error("Failed to retrieve annotations for article IDs")
            raise APIClientError(ErrorCodes.NET001, error_context) from e

    def get_annotations_by_entity(
        self,
        entity_id: str,
        entity_type: str | None = None,
        provider: str | None = None,
        section: str | None = None,
        page: int = 1,
        page_size: int = 8,
        format: str = "JSON-LD",
        cursor_mark: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Retrieve annotations for a specific entity across all articles.

        Args:
            entity_id: Entity identifier (e.g., 'CHEBI:16236') or a name (e.g., 'ethanol').
                Sent as the API's ``entity`` parameter.
            entity_type: Optional type of entity (e.g., 'Chemicals', 'Diseases'); sent as
                the API's ``type`` parameter. An empty string is rejected.
            provider: Filter by annotation provider
            section: Section to retrieve annotations from - 'abstract', or 'fulltext'.
                If omitted or None, retrieves annotations from the entire article.
            page: Validated but not sent: the API pages with a cursor, see ``cursor_mark``.

            Note:
                Checked against the live API in October 2026, ``annotationsByEntity``
                returned the same articles whatever ``type``, ``provider`` and ``section``
                were sent. Filter the returned annotations yourself if you need that.
            page_size: Number of articles per page, 1 to 8 (default: 8). The API rejects
                anything larger with HTTP 400, so the old default of 25 always failed.
            format: Response format - 'JSON-LD' (default), 'JSON', or 'XML'
            cursor_mark: ``nextCursorMark`` of the previous page; omit for the first page
            **kwargs: Additional query parameters

        Returns:
            Dict containing annotations matching the entity

        Raises:
            ValidationError: If entity_id or entity_type are invalid
            APIClientError: If the API request fails

        Examples:
            >>> client = AnnotationsClient()
            >>> # Get all annotations for a specific chemical (ethanol)
            >>> annotations = client.get_annotations_by_entity(
            ...     entity_id='CHEBI:16236',
            ...     entity_type='Chemicals'
            ... )
        """
        if not entity_id or not isinstance(entity_id, str):
            context = {"entity_id": entity_id}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="entity_id",
                actual_value=entity_id,
            )

        if entity_type is not None and (not entity_type or not isinstance(entity_type, str)):
            context = {"entity_type": entity_type}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="entity_type",
                actual_value=entity_type,
            )

        self._validate_section(section)
        self._validate_format(format)
        self._validate_pagination(page, page_size, max_page_size=_ENTITY_MAX_PAGE_SIZE)

        endpoint = "annotationsByEntity"
        # The API takes `entity` and `type` and pages with `cursorMark`. This method used
        # to send `entityId`, `entityType` and `page`, which it answers with HTTP 400.
        params: dict[str, Any] = {
            "entity": entity_id,
            "pageSize": page_size,
            "format": format,
            **kwargs,
        }

        if entity_type:
            params["type"] = entity_type

        if cursor_mark:
            params["cursorMark"] = cursor_mark

        if section:
            params["section"] = section

        if provider:
            params["provider"] = provider

        # Check cache first
        cache_key = self._cache._normalize_key("annotations_by_entity", **params)
        try:
            cached_result = self._cache.get(cache_key)
            if cached_result is not None:
                self.logger.info(f"Cache hit for entity annotations: {entity_id}")
                return dict(cached_result)
        except Exception as e:
            self.logger.warning(f"Cache lookup failed: {e}. Proceeding with API request.")

        self.logger.info(f"Retrieving annotations for entity: {entity_id} ({entity_type})")

        try:
            response = self._get_annotations(endpoint, params=params)
            result = response.json()
            result_dict = normalize_annotations_response(result)

            # Cache the result
            try:
                self._cache.set(cache_key, result_dict, tag="annotations")
            except Exception as e:
                self.logger.warning(f"Failed to cache entity annotations: {e}")

            return result_dict
        except APIClientError:
            # _get's error already names the failure (HTTP404, RATE429, ...).
            self.logger.error("Failed to retrieve entity annotations")
            raise
        except Exception as e:
            error_context: dict[str, Any] = {
                "entity_id": entity_id,
                "entity_type": entity_type,
                "endpoint": endpoint,
            }
            self.logger.error("Failed to retrieve entity annotations")
            raise APIClientError(ErrorCodes.NET001, error_context) from e

    def get_annotations_by_provider(
        self,
        provider: str,
        article_ids: list[str] | None = None,
        section: str | None = None,
        annotation_type: str | None = None,
        format: str = "JSON-LD",
        **kwargs: Any,
    ) -> dict[str, Any]:
        """
        Retrieve annotations filtered by provider.

        Args:
            provider: Annotation provider name (e.g., 'Europe PMC', 'Pubtator')
            article_ids: Optional list of article IDs to filter
            section: Section to retrieve annotations from - 'abstract', or 'fulltext'.
                If omitted or None, retrieves annotations from the entire article.
            annotation_type: Filter by annotation type (e.g., 'Gene', 'Disease')
            format: Response format - 'JSON-LD' (default), 'JSON', or 'XML'
            **kwargs: Additional query parameters

        Returns:
            Dict containing annotations from the specified provider

        Raises:
            ValidationError: If provider is invalid
            APIClientError: If the API request fails

        Examples:
            >>> client = AnnotationsClient()
            >>> # Get Europe PMC annotations
            >>> annotations = client.get_annotations_by_provider('Europe PMC')
        """
        if not provider or not isinstance(provider, str):
            context = {"provider": provider}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="provider",
                actual_value=provider,
            )

        self._validate_section(section)
        self._validate_format(format)

        endpoint = "annotationsByProvider"
        params: dict[str, Any] = {
            "provider": provider,
            "format": format,
            **kwargs,
        }

        if section:
            params["section"] = section

        if article_ids:
            params["articleIds"] = ",".join(str(aid) for aid in article_ids)
        if annotation_type:
            params["type"] = annotation_type

        # Check cache first
        cache_key = self._cache._normalize_key("annotations_by_provider", **params)
        try:
            cached_result = self._cache.get(cache_key)
            if cached_result is not None:
                self.logger.info(f"Cache hit for provider annotations: {provider}")
                return dict(cached_result)
        except Exception as e:
            self.logger.warning(f"Cache lookup failed: {e}. Proceeding with API request.")

        self.logger.info(f"Retrieving annotations from provider: {provider}")

        try:
            response = self._get_annotations(endpoint, params=params)
            result = response.json()
            result_dict = normalize_annotations_response(result)

            # Cache the result
            try:
                self._cache.set(cache_key, result_dict, tag="annotations")
            except Exception as e:
                self.logger.warning(f"Failed to cache provider annotations: {e}")

            return result_dict
        except APIClientError:
            # _get's error already names the failure (HTTP404, RATE429, ...).
            self.logger.error("Failed to retrieve provider annotations")
            raise
        except Exception as e:
            error_context: dict[str, Any] = {"provider": provider, "endpoint": endpoint}
            self.logger.error("Failed to retrieve provider annotations")
            raise APIClientError(ErrorCodes.NET001, error_context) from e

    def _get_annotations(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        """
        Make a GET request to the Annotations API.

        This is a wrapper around the base _get method that uses the
        annotations-specific base URL.

        Args:
            endpoint: API endpoint (without base URL)
            params: Query parameters

        Returns:
            Response object from the request
        """
        # Temporarily override BASE_URL for annotations API
        original_base_url = self.BASE_URL
        try:
            self.BASE_URL = self.ANNOTATIONS_BASE_URL
            return self._get(endpoint, params=params)
        finally:
            # Restore original BASE_URL
            self.BASE_URL = original_base_url

    def _validate_section(self, section: str | None) -> None:
        """Validate section parameter."""
        if section is None:
            return
        valid_sections = {"abstract", "fulltext", "all"}
        if section not in valid_sections:
            context = {"section": section, "valid_sections": list(valid_sections)}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="section",
                actual_value=section,
            )

    def _validate_format(self, format: str) -> None:
        """Validate format parameter."""
        valid_formats = {"JSON-LD", "JSON", "XML", "json-ld", "json", "xml"}
        if format not in valid_formats:
            context = {"format": format, "valid_formats": ["JSON-LD", "JSON", "XML"]}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="format",
                actual_value=format,
            )

    def _validate_pagination(self, page: int, page_size: int, max_page_size: int = 1000) -> None:
        """Validate pagination parameters."""
        if page < 1:
            context = {"page": page}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="page",
                actual_value=page,
            )

        if page_size < 1 or page_size > max_page_size:
            context = {"page_size": page_size, "max_page_size": max_page_size}
            raise ValidationError(
                ErrorCodes.VALID001,
                context=context,
                field_name="page_size",
                actual_value=page_size,
            )

    # Cache Management Methods

    def clear_cache(self) -> bool:
        """
        Clear all cached annotations.

        Returns:
            True if cache was cleared successfully, False otherwise.

        Examples:
            >>> client = AnnotationsClient(cache_config=CacheConfig(enabled=True))
            >>> client.clear_cache()
            True
        """
        return self._cache.clear()

    def get_cache_stats(self) -> dict[str, Any]:
        """
        Get cache statistics including hits, misses, and size.

        Returns:
            Dictionary containing cache statistics.

        Examples:
            >>> client = AnnotationsClient(cache_config=CacheConfig(enabled=True))
            >>> stats = client.get_cache_stats()
            >>> print(f"Hit rate: {stats['hit_rate']:.2%}")
        """
        return self._cache.get_stats()

    def get_cache_health(self) -> dict[str, Any]:
        """
        Get cache health status and warnings.

        Returns:
            Dictionary containing cache health information.

        Examples:
            >>> client = AnnotationsClient(cache_config=CacheConfig(enabled=True))
            >>> health = client.get_cache_health()
            >>> if health['status'] != 'healthy':
            ...     print(f"Cache warnings: {health['warnings']}")
        """
        return self._cache.get_health()

    def invalidate_annotations_cache(self, pattern: str = "*:annotations_*") -> int:
        """
        Invalidate cached annotations matching a pattern.

        Cache keys are ``{data_type}:v{version}:{prefix}:{hash}``, for example
        ``general:v1:annotations_by_ids:6950a79a94574e15``, so a pattern
        selects entries by their prefix. Request parameters such as the entity
        name are hashed into the key and cannot be matched.

        Args:
            pattern: Glob pattern to match cache keys. The default
                ``"*:annotations_*"`` matches every annotations entry.

        Returns:
            Number of cache entries invalidated.

        Examples:
            >>> # Clear every cached annotation response
            >>> client.invalidate_annotations_cache()
            >>> # Clear only the by-entity entries
            >>> client.invalidate_annotations_cache("*:annotations_by_entity:*")
        """
        return self._cache.invalidate_pattern(pattern)

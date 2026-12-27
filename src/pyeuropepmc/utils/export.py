import json
import logging
import tempfile
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd

_MISSING_PANDAS = (
    "The 'pandas' package is required for DataFrame / CSV / Excel / Markdown export. "
    "Install it with: pip install pyeuropepmc[analytics]"
)


_XLSX = {"options": {"strings_to_formulas": False}}

_MISSING_EXPORT_EXTRAS = "Install the export extras with: pip install pyeuropepmc[export]"


#: A spreadsheet reads a cell that starts with one of these as a formula.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def neutralize_formula(value: Any) -> Any:
    """``value`` with a leading apostrophe if a spreadsheet would evaluate it.

    Only strings change, and not those that are a plain number such as ``"-5"``.
    """
    if not isinstance(value, str) or not value.startswith(_FORMULA_PREFIXES):
        return value
    try:
        float(value)
    except ValueError:
        return f"'{value}"
    return value


def _pandas() -> "Any":
    """Import pandas on demand so it stays an optional dependency."""
    try:
        import pandas as pd
    except ImportError as exc:  # pragma: no cover - exercised only without pandas
        raise ImportError(_MISSING_PANDAS) from exc
    return pd


def to_dataframe(results: list[dict[str, Any]]) -> "pd.DataFrame":
    """Convert parsed results to a pandas DataFrame."""
    pd = _pandas()
    try:
        df = pd.DataFrame(results)
        return df
    except Exception as e:
        logging.error(f"Failed to convert results to DataFrame: {e}")
        raise


def to_csv(results: list[dict[str, Any]], path: str | None = None) -> str:
    """Export results to CSV. If path is given, write to file, else return as string.

    A text value that a spreadsheet would read as a formula is prefixed with an apostrophe.
    """
    try:
        df = to_dataframe(results).apply(lambda column: column.map(neutralize_formula))
        csv_str: str = df.to_csv(index=False)
        if path is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(csv_str)
        return csv_str
    except Exception as e:
        logging.error(f"Failed to export results to CSV: {e}")
        raise


def to_excel(results: list[dict[str, Any]], path: str | None = None) -> bytes:
    """Export results to Excel. If path is given, write to file, else return bytes.

    Text is stored as text: a value starting with ``=`` is not turned into a formula.
    """
    try:
        pd = _pandas()
        df = to_dataframe(results)
        if path is not None:
            with pd.ExcelWriter(path, engine="xlsxwriter", engine_kwargs=_XLSX) as writer:
                df.to_excel(writer, index=False)
            with open(path, "rb") as f:
                excel_bytes = f.read()
            return excel_bytes
        else:
            with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
                tmp_path = tmp.name
            try:
                with pd.ExcelWriter(tmp_path, engine="xlsxwriter", engine_kwargs=_XLSX) as writer:
                    df.to_excel(writer, index=False)
                with open(tmp_path, "rb") as f:
                    excel_bytes = f.read()
            finally:
                import os

                os.remove(tmp_path)
            return excel_bytes
    except Exception as e:
        logging.error(f"Failed to export results to Excel: {e}")
        raise


def to_json(results: list[dict[str, Any]], path: str | None = None, pretty: bool = False) -> str:
    """Export results to JSON. If path is given, write to file, else return as string."""
    try:
        json_str: str = (
            json.dumps(results, indent=2, ensure_ascii=False)
            if pretty
            else json.dumps(results, ensure_ascii=False)
        )
        if path is not None:
            with open(path, "w", encoding="utf-8") as f:
                f.write(json_str)
        return json_str
    except Exception as e:
        logging.error(f"Failed to export results to JSON: {e}")
        raise


def to_markdown_table(results: list[dict[str, Any]]) -> str:
    """Export results to a Markdown table string.

    An empty list of results gives an empty string. A failure is raised, not turned into an
    empty string: ``ImportError`` when pandas or tabulate is missing, and whatever pandas
    raises for results it cannot convert.
    """
    if not results:
        return ""
    try:
        df = to_dataframe(results)
        markdown: str = df.to_markdown(index=False)
        return markdown
    except ImportError as e:
        # pandas names a missing tabulate itself; _pandas() already carries the install hint
        logging.error(f"Failed to export results to Markdown table: {e}")
        raise ImportError(f"{e} {_MISSING_EXPORT_EXTRAS}") from e
    except Exception as e:
        logging.error(f"Failed to export results to Markdown table: {e}")
        raise


def filter_fields(results: list[dict[str, Any]], fields: list[str]) -> list[dict[str, Any]]:
    """Return results with only specified fields."""
    try:
        filtered = [{k: v for k, v in r.items() if k in fields} for r in results]
        return filtered
    except Exception as e:
        logging.error(f"Failed to filter fields: {e}")
        raise


def map_fields(results: list[dict[str, Any]], field_map: dict[str, str]) -> list[dict[str, Any]]:
    """Return results with fields renamed according to field_map."""
    try:
        mapped = [{field_map.get(k, k): v for k, v in r.items()} for r in results]
        return mapped
    except Exception as e:
        logging.error(f"Failed to map fields: {e}")
        raise

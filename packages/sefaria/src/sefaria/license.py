"""Non-commercial Sefaria license filtering and attribution records."""

import dataclasses
import re
from collections.abc import Mapping
from typing import Any

__all__ = [
    "ALLOWED_LICENSES",
    "Attribution",
    "attribution_from_dict",
    "attribution_from_version",
    "attribution_to_dict",
    "license_is_allowed",
]

ALLOWED_LICENSES: frozenset[str] = frozenset(
    {
        "Public Domain",
        "CC0",
        "CC-BY",
        "CC-BY-NC",
    }
)


@dataclasses.dataclass(frozen=True)
class Attribution:
    """Source and license attribution for a Sefaria text version."""

    version_title: str
    license: str
    version_source: str | None = None
    url: str | None = None


def license_is_allowed(license_name: str | None) -> bool:
    """Return True only for redistributable non-commercial Sefaria licenses.

    Fails closed on ``Copyrighted``, empty, missing, or unrecognized licenses.
    """
    if not license_name:
        return False
    normalized = _normalize_license(license_name)
    if not normalized or "copyright" in normalized or "nd" in normalized.split("-"):
        return False
    return bool(_ALLOWED_PATTERN.fullmatch(normalized))


def attribution_from_version(
    version_data: Mapping[str, Any],
    *,
    url: str | None = None,
) -> Attribution:
    """Extract attribution metadata from a Sefaria API v3 version object."""
    title = str(version_data.get("versionTitle") or "")
    license_name = str(version_data.get("license") or "")
    source_raw = version_data.get("versionSource")
    source = str(source_raw) if source_raw else None
    return Attribution(
        version_title=title,
        license=license_name,
        version_source=source,
        url=url,
    )


def attribution_to_dict(attribution: Attribution) -> dict[str, str | None]:
    """Serialize an Attribution record for JSON storage or API responses."""
    return {
        "version_title": attribution.version_title,
        "license": attribution.license,
        "version_source": attribution.version_source,
        "url": attribution.url,
    }


def attribution_from_dict(data: Mapping[str, Any]) -> Attribution:
    """Deserialize an Attribution record from a stored JSON dictionary."""
    source_raw = data.get("version_source")
    url_raw = data.get("url")
    return Attribution(
        version_title=str(data.get("version_title") or ""),
        license=str(data.get("license") or ""),
        version_source=str(source_raw) if source_raw else None,
        url=str(url_raw) if url_raw else None,
    )


_ALLOWED_PATTERN = re.compile(
    r"^(?:public-domain|cc0(?:-1\.0)?|cc-by(?:-nc)?(?:-sa)?(?:-[0-9]+\.[0-9]+)?)$"
)


def _normalize_license(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9.]+", "-", raw.strip().lower()).strip("-")
    return re.sub(r"-+", "-", cleaned)

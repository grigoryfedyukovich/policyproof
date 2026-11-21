"""Literal indicator facts from a complete pinned World Bank response."""

from __future__ import annotations

import re
from decimal import Decimal

from bench.answer_specific_catalogue_records import CatalogueFact, load_json
from bench.answer_specific_policy_qa_v1 import FactReply

_COUNTRY_CODE = re.compile(r"[A-Z]{3}")
_ANNUAL_DATE = re.compile(r"[0-9]{4}")


def _value(raw: object) -> Decimal | None:
    if raw is None:
        return None
    if type(raw) is int:
        return Decimal(raw)
    if isinstance(raw, Decimal) and raw.is_finite():
        return raw
    raise ValueError("World Bank indicator values must be finite numbers or null")


def _threshold(value: Decimal) -> str:
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("World Bank thresholds require finite Decimal values")
    text = format(value, ",f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _indicators(raw: object, code: str, year: str) -> dict[str, Decimal | None]:
    if not isinstance(raw, list) or len(raw) != 2:
        raise ValueError("World Bank response must contain one metadata and data envelope")
    meta, rows = raw
    if not isinstance(meta, dict) or not isinstance(rows, list):
        raise ValueError("invalid World Bank response envelope")
    pagination = ("page", "pages", "total", "per_page")
    if (
        any(type(meta.get(key)) is not int for key in pagination)
        or meta["page"] != 1
        or meta["pages"] != 1
        or meta["total"] != len(rows)
        or meta["per_page"] < len(rows)
    ):
        raise ValueError("World Bank response must contain all records on one page")

    values = {}
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("indicator"), dict):
            raise ValueError("invalid World Bank indicator record")
        country_code, row_year = row.get("countryiso3code"), row.get("date")
        indicator = row["indicator"].get("id")
        if (
            not isinstance(country_code, str)
            or (country_code and _COUNTRY_CODE.fullmatch(country_code) is None)
            or not isinstance(row_year, str)
            or _ANNUAL_DATE.fullmatch(row_year) is None
            or row_year == "0000"
            or not isinstance(indicator, str)
            or not indicator
            or indicator != indicator.strip()
        ):
            raise ValueError("invalid World Bank entity, annual date or indicator ID")
        value = _value(row.get("value"))
        if not country_code:
            # Publisher aggregates may share a blank country code.
            continue
        identity = (country_code, row_year, indicator)
        if identity in seen:
            raise ValueError(f"ambiguous World Bank indicator record {identity!r}")
        seen.add(identity)
        if (country_code, row_year) == (code, year):
            values[indicator] = value
    return values


def indicator_facts(
    raw: bytes,
    *,
    snapshot_sha256: str,
    country_code: str,
    year: int,
    scope: str,
    min_internet_percent: Decimal,
    min_electricity_percent: Decimal,
    min_gdp_usd: Decimal,
) -> tuple[CatalogueFact, CatalogueFact, CatalogueFact]:
    """Check internet use, electricity access and GDP per person for one entity-year."""
    if not isinstance(country_code, str) or _COUNTRY_CODE.fullmatch(country_code) is None:
        raise ValueError("World Bank lookup requires an exact three-letter entity code")
    if type(year) is not int or not 1 <= year <= 9999:
        raise ValueError("World Bank lookup requires an annual year")
    if not isinstance(scope, str) or not scope.strip():
        raise ValueError("World Bank lookup requires a nonempty scope")

    annual_date = f"{year:04d}"
    values = _indicators(load_json(raw, snapshot_sha256), country_code, annual_date)
    subject = f"{country_code}/{annual_date}"
    heading = f"Does the World Bank entry for {country_code} in {annual_date} report that"

    def fact(identifier: str, label: str, threshold: Decimal, unit: str) -> CatalogueFact:
        cutoff = _threshold(threshold)
        value = values.get(identifier)
        reply: FactReply = "unknown" if value is None else "yes" if value >= threshold else "no"
        return CatalogueFact(
            "World Bank entity-year record",
            subject,
            identifier,
            scope,
            f"{heading} {label} is at least {cutoff} {unit}?",
            snapshot_sha256,
            reply,
        )

    return (
        fact("IT.NET.USER.ZS", "internet use", min_internet_percent, "percent"),
        fact("EG.ELC.ACCS.ZS", "electricity access", min_electricity_percent, "percent"),
        fact("NY.GDP.PCAP.CD", "GDP per person", min_gdp_usd, "current US dollars"),
    )

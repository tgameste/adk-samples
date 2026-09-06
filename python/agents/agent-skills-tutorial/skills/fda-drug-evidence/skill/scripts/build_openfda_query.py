#!/usr/bin/env python3
"""Build deterministic openFDA drug endpoint URLs without making network calls."""

from __future__ import annotations

import argparse
from urllib.parse import urlencode

ENDPOINTS = {
    "label": "https://api.fda.gov/drug/label.json",
    "event": "https://api.fda.gov/drug/event.json",
    "ndc": "https://api.fda.gov/drug/ndc.json",
    "enforcement": "https://api.fda.gov/drug/enforcement.json",
    "drugsfda": "https://api.fda.gov/drug/drugsfda.json",
}

IDENTIFIER_FIELDS = {
    "label": {
        "rxcui": "openfda.rxcui",
        "ndc": "openfda.product_ndc",
        "application_number": "openfda.application_number",
        "generic_name": "openfda.generic_name",
        "brand_name": "openfda.brand_name",
    },
    "event": {
        "rxcui": "patient.drug.openfda.rxcui",
        "ndc": "patient.drug.openfda.product_ndc",
        "application_number": "patient.drug.openfda.application_number",
        "generic_name": "patient.drug.openfda.generic_name",
        "brand_name": "patient.drug.openfda.brand_name",
    },
    "ndc": {
        "rxcui": "openfda.rxcui",
        "ndc": "product_ndc",
        "application_number": "application_number",
        "generic_name": "generic_name",
        "brand_name": "brand_name",
    },
    "enforcement": {
        "rxcui": "openfda.rxcui",
        "ndc": "openfda.product_ndc",
        "application_number": "openfda.application_number",
        "generic_name": "openfda.generic_name",
        "brand_name": "openfda.brand_name",
    },
    "drugsfda": {
        "rxcui": "openfda.rxcui",
        "ndc": "openfda.product_ndc",
        "application_number": "application_number",
        "generic_name": "openfda.generic_name",
        "brand_name": "openfda.brand_name",
    },
}


def quote_term(value: str) -> str:
    escaped = value.replace('\\', '\\\\').replace('"', '\\"')
    return f'"{escaped}"'


def identifier_search(endpoint: str, identifier_type: str, identifier_value: str) -> str:
    try:
        field = IDENTIFIER_FIELDS[endpoint][identifier_type]
    except KeyError as exc:
        raise ValueError(f"Unsupported identifier {identifier_type!r} for endpoint {endpoint!r}") from exc
    return f"{field}:{quote_term(identifier_value)}"


def build_url(endpoint: str, search: str | None, count: str | None, limit: int, api_key: str | None) -> str:
    if endpoint not in ENDPOINTS:
        raise ValueError(f"Unsupported endpoint: {endpoint}")
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")
    params: list[tuple[str, str]] = []
    if search:
        params.append(("search", search))
    if count:
        params.append(("count", count))
    params.append(("limit", str(limit)))
    if api_key:
        params.append(("api_key", api_key))
    return f"{ENDPOINTS[endpoint]}?{urlencode(params)}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("endpoint", choices=sorted(ENDPOINTS))
    parser.add_argument("--search")
    parser.add_argument("--identifier-type", choices=["rxcui", "ndc", "application_number", "generic_name", "brand_name"])
    parser.add_argument("--identifier-value")
    parser.add_argument("--count")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--api-key")
    args = parser.parse_args()

    if bool(args.identifier_type) != bool(args.identifier_value):
        parser.error("--identifier-type and --identifier-value must be supplied together")
    if args.search and args.identifier_type:
        parser.error("use either --search or --identifier-type/--identifier-value")

    search = args.search
    if args.identifier_type:
        search = identifier_search(args.endpoint, args.identifier_type, args.identifier_value)
    print(build_url(args.endpoint, search, args.count, args.limit, args.api_key))


if __name__ == "__main__":
    main()

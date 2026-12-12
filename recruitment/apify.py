"""Shared bounded Apify dataset transport."""

import json
from decimal import Decimal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_RESPONSE_BYTES = 5 * 1024 * 1024


class SourceError(Exception):
    """Import source failed or returned an unexpected response."""


class InvalidToken(SourceError):
    """Apify rejected the credential before starting an Actor."""


class NoRedirects(HTTPRedirectHandler):
    """Keep authorization scoped to the fixed API endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def decode_dataset(payload: bytes) -> list:
    if len(payload) > MAX_RESPONSE_BYTES:
        raise SourceError("Dataset exceeds the 5 MiB import limit.")
    try:
        records = json.loads(payload)
    except (ValueError, UnicodeError):
        raise SourceError("Dataset is not valid JSON.") from None
    if not isinstance(records, list):
        raise SourceError("Expected an Apify dataset JSON array.")
    return records


def run_actor(actor, token, query, *, fields, limit, max_charge: Decimal, opener=None):
    if not token.strip() or any(char.isspace() for char in token):
        raise ValueError("Set APIFY_TOKEN to a valid token in your shell.")
    if not max_charge.is_finite() or not Decimal("0") < max_charge <= Decimal("5"):
        raise ValueError("Set a per-run charge cap greater than $0 and at most $5.")
    params = urlencode({
        "format": "json", "limit": limit, "maxItems": limit,
        "maxTotalChargeUsd": str(max_charge), "timeout": 120,
        "fields": ",".join(fields),
    })
    request = Request(
        f"https://api.apify.com/v2/actors/{actor}/run-sync-get-dataset-items?{params}",
        data=json.dumps(query).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    transport = opener if opener is not None else build_opener(NoRedirects())
    try:
        with transport.open(request, timeout=150) as response:
            return decode_dataset(response.read(MAX_RESPONSE_BYTES + 1))[:limit]
    except HTTPError as error:
        code = error.code
        error.close()
        if code == 401:
            raise InvalidToken("Apify rejected the token (HTTP 401). Run save-token with a valid token.") from None
        if code == 403:
            raise SourceError("Apify denied Actor access (HTTP 403). Check account permissions.") from None
        raise SourceError(f"Apify returned HTTP {code}. Check run status before retrying.") from None
    except (URLError, OSError):
        raise SourceError("Could not reach Apify or the connection timed out. Check run status before retrying.") from None

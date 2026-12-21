
"""
AI ESTATE AGENT
STEP 9 - LIVE ACCEPTANCE TESTS

Runs against the actual locally hosted FastAPI
application, normally running inside Docker.

Tests:
1. Health endpoint
2. Swagger documentation
3. Required API routes
4. Agency authentication (3 endpoints)
5. Customer chat authentication
6. Invalid agency credentials
7. HTTP security headers
8. Cache-control protection

Total: 10 pytest cases.

IMPORTANT:
- No real credentials required.
- No customer records are created.
- No OpenAI API calls are made.
- No database writes are performed.
- Local proxy settings are bypassed.
- Tests run only when explicitly enabled.

PowerShell:

    $env:RUN_LIVE_ACCEPTANCE = "1"
    python -m pytest tests/test_live_acceptance.py -v
    Remove-Item Env:\\RUN_LIVE_ACCEPTANCE
"""

import json
import os
import urllib.error
import urllib.request

import pytest


# ==========================================
# 1. CONFIGURATION
# ==========================================

BASE_URL = "http://127.0.0.1:8000"

RUN_LIVE = (
    os.getenv("RUN_LIVE_ACCEPTANCE") == "1"
)

pytestmark = pytest.mark.skipif(
    not RUN_LIVE,
    reason=(
        "Live acceptance testing is disabled. "
        "Set RUN_LIVE_ACCEPTANCE=1 to enable."
    ),
)


# ==========================================
# 2. HTTP REQUEST HELPER
# ==========================================

def request_api(
    path,
    method="GET",
    payload=None,
    headers=None,
):
    """
    Send a real HTTP request to the local API.

    Returns:
        status_code, response_headers, body

    Uses a proxy-free opener to ensure
    localhost requests stay local.
    """

    if not path.startswith("/"):
        raise ValueError(
            "API path must begin with '/'."
        )

    request_headers = dict(headers or {})

    body = None

    if payload is not None:

        body = json.dumps(
            payload
        ).encode("utf-8")

        request_headers[
            "Content-Type"
        ] = "application/json"

    request = urllib.request.Request(
        BASE_URL + path,
        data=body,
        headers=request_headers,
        method=method,
    )

    # IMPORTANT FIX:
    # Disable proxy handling for local requests.

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({})
    )

    try:

        with opener.open(
            request,
            timeout=10,
        ) as response:

            status_code = response.status

            response_headers = response.headers

            response_body = (
                response.read().decode(
                    "utf-8",
                    errors="replace",
                )
            )

            return (
                status_code,
                response_headers,
                response_body,
            )

    except urllib.error.HTTPError as error:

        return (
            error.code,
            error.headers,
            error.read().decode(
                "utf-8",
                errors="replace",
            ),
        )

    except (
        urllib.error.URLError,
        ConnectionError,
        TimeoutError,
        OSError,
    ) as error:

        pytest.fail(
            "Cannot connect to the local "
            f"AI Estate Agent API at {BASE_URL}. "
            "Check that Docker Desktop is running "
            "and the container is healthy. "
            "Try: docker compose up -d. "
            f"Original error: {error}",
            pytrace=False,
        )


# ==========================================
# TEST 1 - DOCKER API HEALTH
# ==========================================

def test_docker_api_health():

    status_code, _, response_body = (
        request_api("/health")
    )

    assert status_code == 200

    data = json.loads(response_body)

    assert data["status"] == "ok"

    assert (
        data["service"]
        == "ai-estate-agent"
    )

    assert "version" in data


# ==========================================
# TEST 2 - SWAGGER DOCUMENTATION
# ==========================================

def test_swagger_available():

    status_code, _, response_body = (
        request_api("/docs")
    )

    assert status_code == 200

    assert (
        "Swagger UI"
        in response_body
    )


# ==========================================
# TEST 3 - REGISTERED API ROUTES
# ==========================================

def test_all_main_routes_registered():

    status_code, _, response_body = (
        request_api("/openapi.json")
    )

    assert status_code == 200

    schema = json.loads(
        response_body
    )

    paths = schema["paths"]

    expected_paths = {
        "/health",
        "/v1/agency/me",
        "/v1/properties",
        "/v1/chat",
        "/v1/customer/register",
        "/v1/customer/login",
        "/v1/handoffs",
        "/v1/handoffs/mine",
    }

    missing = (
        expected_paths - set(paths)
    )

    assert not missing, (
        "The following API routes are missing: "
        f"{sorted(missing)}"
    )

    assert (
        "get"
        in paths["/v1/properties"]
    )

    assert (
        "post"
        in paths["/v1/chat"]
    )

    assert (
        "post"
        in paths["/v1/handoffs"]
    )


# ==========================================
# TEST 4 - AGENCY AUTH REQUIRED
# ==========================================

@pytest.mark.parametrize(
    "path",
    [
        "/v1/agency/me",
        "/v1/properties",
        "/v1/dashboard",
    ],
)
def test_agency_credentials_required(path):

    status_code, _, _ = request_api(
        path
    )

    assert status_code == 401


# ==========================================
# TEST 5 - CHAT AUTH REQUIRED
# ==========================================

def test_customer_token_required():

    status_code, _, _ = request_api(
        "/v1/chat",
        method="POST",
        payload={
            "message": "Hello",
            "session_id": None,
        },
        headers={
            "Authorization": (
                "Bearer invalid-test-key"
            ),
        },
    )

    # The agency key is deliberately invalid.
    # The request must be rejected before
    # OpenAI is called.

    assert status_code == 401


# ==========================================
# TEST 6 - INVALID AGENCY KEY
# ==========================================

def test_invalid_agency_key_rejected():

    status_code, _, _ = request_api(
        "/v1/agency/me",
        headers={
            "Authorization": (
                "Bearer definitely-invalid-key"
            ),
        },
    )

    assert status_code == 401


# ==========================================
# TEST 7 - SECURITY RESPONSE HEADERS
# ==========================================

def test_security_headers():

    status_code, headers, _ = request_api(
        "/v1/agency/me"
    )

    assert status_code == 401

    assert (
        headers.get(
            "x-content-type-options"
        )
        == "nosniff"
    )

    assert (
        headers.get(
            "x-frame-options"
        )
        == "DENY"
    )

    assert (
        headers.get(
            "referrer-policy"
        )
        == "no-referrer"
    )


# ==========================================
# TEST 8 - PRIVATE RESPONSE CACHE
# ==========================================

def test_private_responses_not_cached():

    status_code, headers, _ = request_api(
        "/v1/properties"
    )

    assert status_code == 401

    assert (
        headers.get(
            "cache-control"
        )
        == "no-store"
    )

    assert (
        headers.get("pragma")
        == "no-cache"
    )


# ==========================================
# OPTIONAL LOCAL DIAGNOSTIC
# ==========================================

if __name__ == "__main__":

    print(
        "AI Estate Agent Live Acceptance"
    )

    print(
        f"Target API: {BASE_URL}"
    )

    print(
        "Run with pytest and "
        "RUN_LIVE_ACCEPTANCE=1."
    )

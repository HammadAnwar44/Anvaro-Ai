
"""
STEP 7 - SECURITY CONTROLS TESTS

Five tests:
1. Sensitive API responses are not cached
2. Authentication errors are not cached
3. Browser security headers are present
4. Non-sensitive paths remain unaffected
5. HSTS is only applied over HTTPS

No real credentials or network calls.
"""

from fastapi import (
    FastAPI,
    HTTPException,
)

from fastapi.testclient import TestClient

from app.security_controls import (
    SecurityHeadersMiddleware,
)


def get_client(base_url="http://testserver"):

    app = FastAPI()

    app.add_middleware(
        SecurityHeadersMiddleware
    )

    @app.get("/v1/private")
    def private():
        return {
            "customer": "fictional"
        }

    @app.get("/v1/denied")
    def denied():
        raise HTTPException(
            status_code=401,
            detail="Unauthorised",
        )

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/v10/public")
    def public():
        return {"ok": True}

    return TestClient(
        app,
        base_url=base_url,
    )


# ==========================================
# TEST 1 - PRIVATE RESPONSES
# ==========================================

def test_private_response_not_cached():

    with get_client() as client:
        response = client.get("/v1/private")

        assert response.status_code == 200

        assert (
            response.headers["cache-control"]
            == "no-store"
        )

        assert (
            response.headers["pragma"]
            == "no-cache"
        )


# ==========================================
# TEST 2 - AUTHENTICATION ERRORS
# ==========================================

def test_authentication_error_not_cached():

    with get_client() as client:
        response = client.get("/v1/denied")

        assert response.status_code == 401

        assert (
            response.headers["cache-control"]
            == "no-store"
        )


# ==========================================
# TEST 3 - SECURITY HEADERS
# ==========================================

def test_browser_security_headers():

    with get_client() as client:
        response = client.get("/v1/private")

        assert (
            response.headers[
                "x-content-type-options"
            ]
            == "nosniff"
        )

        assert (
            response.headers["x-frame-options"]
            == "DENY"
        )

        assert (
            response.headers["referrer-policy"]
            == "no-referrer"
        )

        assert (
            "geolocation=()"
            in response.headers[
                "permissions-policy"
            ]
        )


# ==========================================
# TEST 4 - PATH RESTRICTIONS
# ==========================================

def test_health_and_similar_prefix_not_sensitive():

    with get_client() as client:

        health = client.get("/health")

        other = client.get("/v10/public")

        assert (
            "cache-control"
            not in health.headers
        )

        assert (
            "cache-control"
            not in other.headers
        )


# ==========================================
# TEST 5 - HTTPS ONLY HSTS
# ==========================================

def test_hsts_only_over_https():

    with get_client() as client:
        response = client.get("/v1/private")

        assert (
            "strict-transport-security"
            not in response.headers
        )

    with get_client(
        "https://testserver"
    ) as client:

        response = client.get("/v1/private")

        assert (
            response.headers[
                "strict-transport-security"
            ]
            == "max-age=31536000"
        )

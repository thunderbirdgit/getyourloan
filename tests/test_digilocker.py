import base64
import os
import unittest
from hashlib import sha256
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock, patch
from uuid import uuid4

os.environ.setdefault("JWT_SECRET", "test-only-secret-that-is-at-least-32-characters")

from fastapi.testclient import TestClient

from app.common.security import create_access_token
from app.gateway.digilocker import (
    DigiLockerConfigurationError,
    DigiLockerSettings,
    authorization_url,
    is_successful_eaadhaar_xml,
    MOCK_CLIENT_ID,
    MOCK_CLIENT_SECRET,
    MOCK_TOKEN_PATH,
    open_payload,
    pkce_challenge,
    seal_payload,
    settings_from_env,
)
from app.gateway.main import (
    COOKIE_NAME,
    DIGILOCKER_DEMO_COOKIE,
    DIGILOCKER_STATE_COOKIE,
    DIGILOCKER_VERIFIED_COOKIE,
    app,
)


class DigiLockerHelperTests(unittest.TestCase):
    def test_authorization_url_uses_s256_pkce(self):
        settings = DigiLockerSettings(
            mode="api_setu",
            client_id="sandbox-client",
            client_secret="sandbox-secret",
            redirect_uri="http://localhost:8000/api/verification/digilocker/callback",
            state_secret="test-state-secret-that-is-at-least-32-characters",
        )
        verifier = "verifier-value-that-is-long-enough-for-pkce"

        query = parse_qs(
            urlparse(authorization_url(settings, "random-state", verifier)).query
        )
        expected_challenge = (
            base64.urlsafe_b64encode(sha256(verifier.encode()).digest())
            .rstrip(b"=")
            .decode()
        )

        self.assertEqual(query["state"], ["random-state"])
        self.assertEqual(query["Code_challenge"], [expected_challenge])
        self.assertEqual(query["Code_challenge_method"], ["S256"])
        self.assertEqual(pkce_challenge(verifier), expected_challenge)

    def test_rejects_non_local_http_redirect_uri(self):
        with patch.dict(
            os.environ,
            {
                "DIGILOCKER_CLIENT_ID": "sandbox-client",
                "DIGILOCKER_CLIENT_SECRET": "sandbox-secret",
                "DIGILOCKER_REDIRECT_URI": "http://example.test/callback",
                "DIGILOCKER_STATE_SECRET": (
                    "test-state-secret-that-is-at-least-32-characters"
                ),
            },
        ):
            with self.assertRaises(DigiLockerConfigurationError):
                settings_from_env()

    def test_encrypted_state_round_trips_and_rejects_tampering(self):
        secret = "test-state-secret-that-is-at-least-32-characters"
        token = seal_payload({"state": "opaque", "session_hash": "session-1"}, secret)

        self.assertNotIn("=", token)
        self.assertEqual(
            open_payload(token, secret, ttl=600),
            {"state": "opaque", "session_hash": "session-1"},
        )
        self.assertIsNone(open_payload(token + "tampered", secret, ttl=600))

    def test_eaadhaar_requires_successful_signed_document(self):
        valid = (
            b'<KycRes ret="Y"><UidData><Poi/></UidData>'
            b'<Signature xmlns="http://www.w3.org/2000/09/xmldsig#">'
            b"<SignatureValue>signature</SignatureValue></Signature></KycRes>"
        )
        unsuccessful = valid.replace(b'ret="Y"', b'ret="N"')
        unsigned = b'<KycRes ret="Y"><UidData/></KycRes>'
        entity_expansion = (
            b'<!DOCTYPE KycRes [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
            b'<KycRes ret="Y"><UidData>&xxe;</UidData>'
            b"<Signature><SignatureValue>signature</SignatureValue></Signature></KycRes>"
        )

        self.assertTrue(is_successful_eaadhaar_xml(valid))
        self.assertFalse(is_successful_eaadhaar_xml(unsuccessful))
        self.assertFalse(is_successful_eaadhaar_xml(unsigned))
        self.assertFalse(is_successful_eaadhaar_xml(entity_expansion))


class DigiLockerRouteTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(
            os.environ,
            {
                "JWT_SECRET": "test-only-secret-that-is-at-least-32-characters",
                "APP_ENV": "test",
                "DIGILOCKER_MODE": "api_setu",
                "DIGILOCKER_CLIENT_ID": "sandbox-client",
                "DIGILOCKER_CLIENT_SECRET": "sandbox-client-secret",
                "DIGILOCKER_REDIRECT_URI": (
                    "http://localhost:8000/api/verification/digilocker/callback"
                ),
                "DIGILOCKER_STATE_SECRET": (
                    "test-state-secret-that-is-at-least-32-characters"
                ),
            },
        )
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.client = TestClient(app, follow_redirects=False)
        account_id = uuid4()
        self.client.cookies.set(
            COOKIE_NAME,
            create_access_token(account_id, "applicant@example.test"),
            path="/",
        )

    def test_consent_flow_fetches_eaadhaar_without_returning_document_data(self):
        class FakeResponse:
            def __init__(self, *, content=b"", payload=None):
                self.content = content
                self.payload = payload

            def raise_for_status(self):
                return None

            def json(self):
                return self.payload

        class FakeAsyncClient:
            requests = []

            def __init__(self, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            async def post(self, url, *, data, headers):
                self.requests.append(("token", url, data, headers))
                return FakeResponse(
                    payload={"access_token": "temporary-token", "token_type": "Bearer"}
                )

            async def get(self, url, *, headers):
                self.requests.append(("document", url, headers))
                return FakeResponse(
                    content=(
                        b'<KycRes ret="Y"><UidData><Poi name="Demo"/></UidData>'
                        b'<Signature><SignatureValue>signature</SignatureValue>'
                        b"</Signature></KycRes>"
                    )
                )

        with patch(
            "app.gateway.main.current_session_fingerprint",
            new=AsyncMock(return_value="test-session"),
        ):
            started = self.client.post(
                "/api/verification/digilocker/start", json={"consent": True}
            )
        self.assertEqual(started.status_code, 200)
        self.assertTrue(started.cookies[DIGILOCKER_STATE_COOKIE])
        flow = open_payload(
            started.cookies[DIGILOCKER_STATE_COOKIE],
            "test-state-secret-that-is-at-least-32-characters",
            ttl=600,
        )
        authorization = parse_qs(
            urlparse(started.json()["authorization_url"]).query
        )

        with (
            patch(
                "app.gateway.main.current_session_fingerprint",
                new=AsyncMock(return_value="test-session"),
            ),
            patch("app.gateway.main.httpx.AsyncClient", FakeAsyncClient),
        ):
            callback = self.client.get(
                "/api/verification/digilocker/callback",
                params={"code": "temporary-code", "state": authorization["state"][0]},
            )

        self.assertEqual(callback.status_code, 303)
        self.assertEqual(
            callback.headers["location"], "/in/loan-details?digilocker=verified"
        )
        self.assertEqual(FakeAsyncClient.requests[0][0], "token")
        self.assertEqual(
            FakeAsyncClient.requests[0][2]["code_verifier"], flow["verifier"]
        )
        self.assertEqual(
            FakeAsyncClient.requests[0][2]["client_secret"], "sandbox-client-secret"
        )
        self.assertEqual(
            FakeAsyncClient.requests[1][1],
            "https://dev-meripehchaan.dl6.in/public/oauth2/3/xml/eaadhaar",
        )
        with patch(
            "app.gateway.main.current_session_fingerprint",
            new=AsyncMock(return_value="test-session"),
        ):
            status = self.client.get("/api/verification/digilocker/status")
        self.assertEqual(
            status.json(),
            {
                "configured": True,
                "mode": "api_setu",
                "verified": True,
                "demo_completed": False,
            },
        )
        with patch(
            "app.gateway.main.current_session_fingerprint",
            new=AsyncMock(return_value="different-session"),
        ):
            other_session = self.client.get("/api/verification/digilocker/status")
        self.assertEqual(
            other_session.json(),
            {
                "configured": True,
                "mode": "api_setu",
                "verified": False,
                "demo_completed": False,
            },
        )
        self.assertNotIn("Demo", callback.text)
        self.assertNotIn("temporary-token", callback.text)

    def test_invalid_state_does_not_call_provider(self):
        with patch(
            "app.gateway.main.current_session_fingerprint",
            new=AsyncMock(return_value="test-session"),
        ):
            self.client.post(
                "/api/verification/digilocker/start", json={"consent": True}
            )

        with (
            patch(
                "app.gateway.main.current_session_fingerprint",
                new=AsyncMock(return_value="test-session"),
            ),
            patch("app.gateway.main.httpx.AsyncClient") as provider,
        ):
            callback = self.client.get(
                "/api/verification/digilocker/callback",
                params={"code": "untrusted-code", "state": "wrong-state"},
            )

        self.assertEqual(callback.status_code, 303)
        self.assertIn("digilocker=error", callback.headers["location"])
        provider.assert_not_called()

    def test_start_requires_user_consent(self):
        response = self.client.post(
            "/api/verification/digilocker/start", json={"consent": False}
        )

        self.assertEqual(response.status_code, 400)

    def test_status_reports_invalid_configuration(self):
        with (
            patch(
                "app.gateway.main.current_session_fingerprint",
                new=AsyncMock(return_value="test-session"),
            ),
            patch.dict(
                os.environ,
                {"DIGILOCKER_REDIRECT_URI": "http://example.test/callback"},
            ),
        ):
            response = self.client.get("/api/verification/digilocker/status")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.json()["detail"],
            "DigiLocker sandbox configuration is incomplete or invalid.",
        )

    def test_mock_oauth_flow_is_demo_only_and_session_bound(self):
        state_secret = "test-state-secret-that-is-at-least-32-characters"
        environment = patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "DIGILOCKER_MODE": "mock",
                "DIGILOCKER_CLIENT_ID": "",
                "DIGILOCKER_CLIENT_SECRET": "",
                "DIGILOCKER_REDIRECT_URI": (
                    "http://localhost:8000/api/verification/digilocker/callback"
                ),
                "DIGILOCKER_STATE_SECRET": state_secret,
            },
        )
        client = TestClient(app, follow_redirects=False, base_url="http://localhost:8000")
        client.cookies.set(
            COOKIE_NAME,
            create_access_token(uuid4(), "applicant@example.test"),
            path="/",
        )

        with environment, patch(
            "app.gateway.main.current_session_fingerprint",
            new=AsyncMock(return_value="test-session"),
        ):
            started = client.post(
                "/api/verification/digilocker/start", json={"consent": True}
            )
            authorization_url_value = started.json()["authorization_url"]
            authorization_params = parse_qs(urlparse(authorization_url_value).query)
            self.assertEqual(authorization_params["client_id"], [MOCK_CLIENT_ID])
            self.assertNotIn(MOCK_CLIENT_SECRET, authorization_url_value)

            authorized = client.get(authorization_url_value)
            callback_url = urlparse(authorized.headers["location"])
            callback = client.get(f"{callback_url.path}?{callback_url.query}")
            status = client.get("/api/verification/digilocker/status")

        self.assertEqual(authorized.status_code, 303)
        self.assertEqual(callback.status_code, 303)
        self.assertEqual(
            callback.headers["location"], "/in/loan-details?digilocker=demo"
        )
        self.assertIn(DIGILOCKER_DEMO_COOKIE, callback.cookies)
        self.assertNotIn(DIGILOCKER_VERIFIED_COOKIE, callback.cookies)
        self.assertEqual(
            status.json(),
            {
                "configured": True,
                "mode": "mock",
                "verified": False,
                "demo_completed": True,
            },
        )

    def test_mock_mode_is_rejected_outside_development(self):
        with patch.dict(
            os.environ,
            {
                "APP_ENV": "production",
                "DIGILOCKER_MODE": "mock",
                "DIGILOCKER_REDIRECT_URI": (
                    "http://localhost:8000/api/verification/digilocker/callback"
                ),
                "DIGILOCKER_STATE_SECRET": (
                    "test-state-secret-that-is-at-least-32-characters"
                ),
            },
        ):
            with self.assertRaises(DigiLockerConfigurationError):
                settings_from_env()

    def test_mock_token_rejects_invalid_pkce_verifier(self):
        state_secret = "test-state-secret-that-is-at-least-32-characters"
        redirect_uri = "http://localhost:8000/api/verification/digilocker/callback"
        environment = patch.dict(
            os.environ,
            {
                "APP_ENV": "development",
                "DIGILOCKER_MODE": "mock",
                "DIGILOCKER_REDIRECT_URI": redirect_uri,
                "DIGILOCKER_STATE_SECRET": state_secret,
            },
        )
        client = TestClient(app, follow_redirects=False, base_url="http://localhost:8000")
        client.cookies.set(
            COOKIE_NAME,
            create_access_token(uuid4(), "applicant@example.test"),
            path="/",
        )

        with environment, patch(
            "app.gateway.main.current_session_fingerprint",
            new=AsyncMock(return_value="test-session"),
        ):
            started = client.post(
                "/api/verification/digilocker/start", json={"consent": True}
            )
            authorized = client.get(started.json()["authorization_url"])
            callback_url = urlparse(authorized.headers["location"])
            code = parse_qs(callback_url.query)["code"][0]
            token = client.post(
                MOCK_TOKEN_PATH,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "code_verifier": "incorrect-verifier",
                    "client_id": MOCK_CLIENT_ID,
                    "client_secret": MOCK_CLIENT_SECRET,
                },
            )

        self.assertEqual(token.status_code, 400)


if __name__ == "__main__":
    unittest.main()

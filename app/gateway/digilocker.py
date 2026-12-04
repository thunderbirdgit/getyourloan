import base64
import hashlib
import json
import os
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from cryptography.fernet import Fernet, InvalidToken

DEFAULT_AUTHORIZE_URL = "https://dev-meripehchaan.dl6.in/public/oauth2/1/authorize"
DEFAULT_TOKEN_URL = "https://dev-meripehchaan.dl6.in/public/oauth2/1/token"
DEFAULT_EAADHAAR_URL = "https://dev-meripehchaan.dl6.in/public/oauth2/3/xml/eaadhaar"
MOCK_AUTHORIZE_PATH = "/api/mock/digilocker/authorize"
MOCK_TOKEN_PATH = "/api/mock/digilocker/token"
MOCK_EAADHAAR_PATH = "/api/mock/digilocker/eaadhaar"
MOCK_CLIENT_ID = "clearpath-local-mock"
MOCK_CLIENT_SECRET = "clearpath-local-only"


class DigiLockerConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class DigiLockerSettings:
    mode: Literal["api_setu", "mock"]
    client_id: str
    client_secret: str
    redirect_uri: str
    state_secret: str
    authorize_url: str = DEFAULT_AUTHORIZE_URL
    token_url: str = DEFAULT_TOKEN_URL
    eaadhaar_url: str = DEFAULT_EAADHAAR_URL


def _validate_https_url(name: str, value: str) -> str:
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.netloc:
        raise DigiLockerConfigurationError(f"{name} must be an HTTPS URL.")
    return value


def _validate_redirect_uri(value: str) -> str:
    parsed = urlsplit(value)
    local_http = parsed.scheme == "http" and parsed.hostname in {
        "localhost",
        "127.0.0.1",
        "::1",
    }
    if not parsed.netloc or parsed.fragment or (
        parsed.scheme != "https" and not local_http
    ):
        raise DigiLockerConfigurationError(
            "DIGILOCKER_REDIRECT_URI must use HTTPS, except for localhost development."
        )
    return value


def settings_from_env() -> DigiLockerSettings | None:
    mode = os.getenv("DIGILOCKER_MODE", "api_setu").strip().lower()
    app_environment = os.getenv("APP_ENV", "production").strip().lower()
    if mode == "disabled":
        return None
    if mode not in {"api_setu", "mock"}:
        raise DigiLockerConfigurationError(
            "DIGILOCKER_MODE must be disabled, mock, or api_setu."
        )

    redirect_uri = os.getenv("DIGILOCKER_REDIRECT_URI", "").strip()
    state_secret = os.getenv("DIGILOCKER_STATE_SECRET", "")
    if mode == "mock":
        if app_environment not in {"development", "local", "test"}:
            raise DigiLockerConfigurationError(
                "The DigiLocker mock is only available in a local development environment."
            )
        if not redirect_uri or not state_secret:
            raise DigiLockerConfigurationError(
                "Mock mode requires DIGILOCKER_REDIRECT_URI and DIGILOCKER_STATE_SECRET."
            )
        if len(state_secret) < 32:
            raise DigiLockerConfigurationError(
                "DIGILOCKER_STATE_SECRET must contain at least 32 characters."
            )
        return DigiLockerSettings(
            mode="mock",
            client_id=MOCK_CLIENT_ID,
            client_secret=MOCK_CLIENT_SECRET,
            redirect_uri=_validate_redirect_uri(redirect_uri),
            state_secret=state_secret,
            authorize_url=MOCK_AUTHORIZE_PATH,
            token_url=MOCK_TOKEN_PATH,
            eaadhaar_url=MOCK_EAADHAAR_PATH,
        )

    required = {
        "client_id": os.getenv("DIGILOCKER_CLIENT_ID", "").strip(),
        "client_secret": os.getenv("DIGILOCKER_CLIENT_SECRET", "").strip(),
        "redirect_uri": redirect_uri,
        "state_secret": state_secret,
    }
    if not any(required.values()):
        return None
    if not all(required.values()):
        raise DigiLockerConfigurationError(
            "All DigiLocker client, redirect, and state settings are required."
        )
    if len(required["state_secret"]) < 32:
        raise DigiLockerConfigurationError(
            "DIGILOCKER_STATE_SECRET must contain at least 32 characters."
        )

    return DigiLockerSettings(
        mode="api_setu",
        client_id=required["client_id"],
        client_secret=required["client_secret"],
        redirect_uri=_validate_redirect_uri(required["redirect_uri"]),
        state_secret=required["state_secret"],
        authorize_url=_validate_https_url(
            "DIGILOCKER_AUTHORIZE_URL",
            os.getenv("DIGILOCKER_AUTHORIZE_URL", DEFAULT_AUTHORIZE_URL),
        ),
        token_url=_validate_https_url(
            "DIGILOCKER_TOKEN_URL",
            os.getenv("DIGILOCKER_TOKEN_URL", DEFAULT_TOKEN_URL),
        ),
        eaadhaar_url=_validate_https_url(
            "DIGILOCKER_EAADHAAR_URL",
            os.getenv("DIGILOCKER_EAADHAAR_URL", DEFAULT_EAADHAAR_URL),
        ),
    )


def _fernet(secret: str) -> Fernet:
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())
    return Fernet(key)


def seal_payload(payload: dict[str, str], secret: str) -> str:
    serialized = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()
    return _fernet(secret).encrypt(serialized).decode().rstrip("=")


def open_payload(token: str | None, secret: str, *, ttl: int) -> dict[str, str] | None:
    if not token:
        return None
    try:
        token = token.strip('"')
        padded_token = token + "=" * (-len(token) % 4)
        payload = json.loads(
            _fernet(secret).decrypt(padded_token.encode(), ttl=ttl)
        )
    except (InvalidToken, UnicodeDecodeError, json.JSONDecodeError, TypeError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def pkce_challenge(verifier: str) -> str:
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return challenge.rstrip(b"=").decode()


def authorization_url(settings: DigiLockerSettings, state: str, verifier: str) -> str:
    params = [
        ("client_id", settings.client_id),
        ("response_type", "code"),
        ("redirect_uri", settings.redirect_uri),
        ("state", state),
        ("Code_challenge", pkce_challenge(verifier)),
        ("Code_challenge_method", "S256"),
    ]
    parsed = urlsplit(settings.authorize_url)
    query = parse_qsl(parsed.query, keep_blank_values=True) + params
    return urlunsplit(parsed._replace(query=urlencode(query)))


def is_successful_eaadhaar_xml(content: bytes) -> bool:
    try:
        root = ElementTree.fromstring(content)
    except (ParseError, DefusedXmlException):
        return False

    def local_name(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    if local_name(root.tag) != "KycRes" or root.get("ret") != "Y":
        return False

    has_uid_data = any(local_name(node.tag) == "UidData" for node in root.iter())
    has_signature = any(
        local_name(node.tag) == "SignatureValue" and (node.text or "").strip()
        for node in root.iter()
    )
    return has_uid_data and has_signature

from contextlib import asynccontextmanager
import hashlib
import os
import secrets
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.gateway.digilocker import (
    DigiLockerConfigurationError,
    DigiLockerSettings,
    MOCK_AUTHORIZE_PATH,
    MOCK_CLIENT_ID,
    MOCK_CLIENT_SECRET,
    MOCK_EAADHAAR_PATH,
    MOCK_TOKEN_PATH,
    authorization_url,
    is_successful_eaadhaar_xml,
    open_payload,
    pkce_challenge,
    seal_payload,
    settings_from_env,
)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")
AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001").rstrip("/")
LOAN_SERVICE_URL = os.getenv("LOAN_SERVICE_URL", "http://localhost:8002").rstrip("/")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
REGIONS = {"in", "us", "uk"}
AUTH_PATHS = {"login", "register", "me", "logout"}
COOKIE_NAME = "getyourloan_session"
DIGILOCKER_STATE_COOKIE = "digilocker_oauth"
DIGILOCKER_VERIFIED_COOKIE = "digilocker_verified"
DIGILOCKER_DEMO_COOKIE = "digilocker_demo"
DIGILOCKER_COOKIE_PATH = "/api/verification/digilocker"
DIGILOCKER_STATE_TTL = 600
DIGILOCKER_VERIFIED_TTL = 3600
_MOCK_AUTHORIZATION_CODES: dict[str, tuple[str, str, str, float]] = {}
_MOCK_ACCESS_TOKENS: dict[str, float] = {}
_MOCK_STORE_LOCK = Lock()
_MOCK_EAADHAAR_XML = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<KycRes ret="Y"><UidData><Poi name="Demo Applicant"/></UidData>'
    b"<Signature><SignatureValue>"
    b"LOCAL-DEMO-NOT-A-REAL-SIGNATURE"
    b"</SignatureValue></Signature></KycRes>"
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="ClearPath Lending Gateway", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=os.path.join(STATIC_DIR, "assets")), name="assets")


class DigiLockerConsent(BaseModel):
    consent: bool


def page() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


async def current_session_fingerprint(request: Request) -> str:
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=401,
            detail="Please sign in to continue.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                f"{AUTH_SERVICE_URL}/api/auth/me",
                headers={"authorization": f"Bearer {token}"},
            )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503, detail="A required service is temporarily unavailable."
        ) from exc
    if response.status_code == 401:
        raise HTTPException(
            status_code=401,
            detail="Please sign in to continue.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not response.is_success:
        raise HTTPException(
            status_code=503, detail="A required service is temporarily unavailable."
        )
    return hashlib.sha256(token.encode()).hexdigest()


def digilocker_settings_or_error() -> DigiLockerSettings:
    try:
        settings = settings_from_env()
    except DigiLockerConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail="DigiLocker sandbox configuration is incomplete or invalid.",
        ) from exc
    if settings is None:
        raise HTTPException(
            status_code=503,
            detail="DigiLocker is disabled or not configured.",
        )
    return settings


def mock_settings_or_error() -> DigiLockerSettings:
    settings = digilocker_settings_or_error()
    if settings.mode != "mock":
        raise HTTPException(status_code=404, detail="Mock provider is disabled.")
    return settings


def _digilocker_client(settings: DigiLockerSettings) -> httpx.AsyncClient:
    if settings.mode == "mock":
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://local-digilocker-mock",
            timeout=10.0,
        )
    return httpx.AsyncClient(timeout=10.0)


def _purge_expired_mock_values(now: float) -> None:
    for code, record in list(_MOCK_AUTHORIZATION_CODES.items()):
        if record[3] <= now:
            del _MOCK_AUTHORIZATION_CODES[code]
    for token, expires_at in list(_MOCK_ACCESS_TOKENS.items()):
        if expires_at <= now:
            del _MOCK_ACCESS_TOKENS[token]


def clear_digilocker_state(response: Response) -> None:
    response.delete_cookie(
        DIGILOCKER_STATE_COOKIE,
        path=DIGILOCKER_COOKIE_PATH,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
    )


def verification_redirect(result: str) -> RedirectResponse:
    response = RedirectResponse(
        f"/in/loan-details?digilocker={result}",
        status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
    clear_digilocker_state(response)
    return response


@app.get("/health/live")
def liveness():
    return {"status": "ok"}


@app.get("/health/ready")
def readiness():
    return {"status": "ready"}


@app.get("/")
def home():
    return page()


@app.get("/{region}")
@app.get("/{region}/login")
@app.get("/{region}/loan-details")
@app.get("/{region}/loan-success")
def regional_page(region: str):
    if region not in REGIONS:
        raise HTTPException(status_code=404, detail="That country page is not available.")
    return page()


@app.get("/{region}/loan-success/{application_id}")
def regional_success_page(region: str, application_id: str):
    if region not in REGIONS:
        raise HTTPException(status_code=404, detail="That country page is not available.")
    return page()


async def forward_request(
    request: Request, base_url: str, path: str, *, token: str | None = None
) -> httpx.Response:
    headers = {}
    content_type = request.headers.get("content-type")
    if content_type:
        headers["content-type"] = content_type
    if token:
        headers["authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            return await client.request(
                request.method,
                f"{base_url}/{path}",
                content=await request.body(),
                headers=headers,
            )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=503, detail="A required service is temporarily unavailable."
        ) from exc


@app.api_route("/api/auth/{path}", methods=["GET", "POST"])
async def auth_proxy(path: str, request: Request):
    if path not in AUTH_PATHS:
        raise HTTPException(status_code=404, detail="Authentication endpoint not found.")
    if path == "logout":
        if request.method != "POST":
            raise HTTPException(status_code=405, detail="Sign out requires a POST request.")
        response = JSONResponse({"status": "signed out"})
        response.delete_cookie(COOKIE_NAME, path="/", httponly=True, samesite="lax", secure=COOKIE_SECURE)
        response.delete_cookie(
            DIGILOCKER_VERIFIED_COOKIE,
            path=DIGILOCKER_COOKIE_PATH,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
        )
        response.delete_cookie(
            DIGILOCKER_STATE_COOKIE,
            path=DIGILOCKER_COOKIE_PATH,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
        )
        response.delete_cookie(
            DIGILOCKER_DEMO_COOKIE,
            path=DIGILOCKER_COOKIE_PATH,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
        )
        return response

    token = request.cookies.get(COOKIE_NAME)
    upstream = await forward_request(request, AUTH_SERVICE_URL, f"api/auth/{path}", token=token)
    if path in {"login", "register"} and upstream.is_success:
        payload = upstream.json()
        response = JSONResponse({"email": payload["email"]}, status_code=upstream.status_code)
        response.set_cookie(
            COOKIE_NAME,
            payload["token"],
            max_age=3600,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
            path="/",
        )
        return response
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
    )


@app.get(MOCK_AUTHORIZE_PATH)
async def local_mock_authorize(request: Request):
    settings = mock_settings_or_error()
    params = request.query_params
    client_id = params.get("client_id")
    response_type = params.get("response_type")
    redirect_uri = params.get("redirect_uri")
    state = params.get("state")
    challenge = params.get("Code_challenge") or params.get("code_challenge")
    challenge_method = (
        params.get("Code_challenge_method") or params.get("code_challenge_method")
    )
    if (
        client_id != settings.client_id
        or response_type != "code"
        or redirect_uri != settings.redirect_uri
        or not state
        or len(state) > 256
        or not challenge
        or len(challenge) != 43
        or challenge_method != "S256"
    ):
        raise HTTPException(status_code=400, detail="Invalid mock authorization request.")

    code = secrets.token_urlsafe(32)
    now = monotonic()
    with _MOCK_STORE_LOCK:
        _purge_expired_mock_values(now)
        if len(_MOCK_AUTHORIZATION_CODES) >= 1024:
            raise HTTPException(status_code=503, detail="Mock provider is busy.")
        _MOCK_AUTHORIZATION_CODES[code] = (
            settings.client_id,
            settings.redirect_uri,
            challenge,
            now + DIGILOCKER_STATE_TTL,
        )

    redirect = urlsplit(settings.redirect_uri)
    query = [
        (key, value)
        for key, value in parse_qsl(redirect.query, keep_blank_values=True)
        if key not in {"code", "state"}
    ]
    query.extend((("code", code), ("state", state)))
    response = RedirectResponse(
        urlunsplit(redirect._replace(query=urlencode(query))),
        status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )
    return response


@app.post(MOCK_TOKEN_PATH)
async def local_mock_token(request: Request):
    settings = mock_settings_or_error()
    try:
        form = parse_qs((await request.body()).decode("utf-8"), keep_blank_values=True)
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid token request.") from exc

    def field(name: str) -> str | None:
        values = form.get(name, [])
        return values[0] if len(values) == 1 else None

    grant_type = field("grant_type")
    code = field("code")
    redirect_uri = field("redirect_uri")
    verifier = field("code_verifier")
    client_id = field("client_id")
    client_secret = field("client_secret")
    if (
        grant_type != "authorization_code"
        or not code
        or not redirect_uri
        or not verifier
        or client_id != settings.client_id
        or not client_secret
        or not secrets.compare_digest(client_secret, settings.client_secret)
    ):
        raise HTTPException(status_code=400, detail="Invalid token request.")

    with _MOCK_STORE_LOCK:
        _purge_expired_mock_values(monotonic())
        authorization = _MOCK_AUTHORIZATION_CODES.pop(code, None)
    if (
        not authorization
        or authorization[0] != client_id
        or authorization[1] != redirect_uri
        or not secrets.compare_digest(authorization[2], pkce_challenge(verifier))
    ):
        raise HTTPException(status_code=400, detail="Invalid authorization code.")

    access_token = secrets.token_urlsafe(32)
    with _MOCK_STORE_LOCK:
        _purge_expired_mock_values(monotonic())
        if len(_MOCK_ACCESS_TOKENS) >= 1024:
            raise HTTPException(status_code=503, detail="Mock provider is busy.")
        _MOCK_ACCESS_TOKENS[access_token] = monotonic() + DIGILOCKER_VERIFIED_TTL
    return JSONResponse(
        {"access_token": access_token, "token_type": "Bearer", "expires_in": 3600},
        headers={"Cache-Control": "no-store"},
    )


@app.get(MOCK_EAADHAAR_PATH)
async def local_mock_eaadhaar(request: Request):
    mock_settings_or_error()
    authorization = request.headers.get("authorization", "")
    scheme, _, access_token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not access_token:
        raise HTTPException(status_code=401, detail="A mock bearer token is required.")
    with _MOCK_STORE_LOCK:
        _purge_expired_mock_values(monotonic())
        if _MOCK_ACCESS_TOKENS.pop(access_token, None) is None:
            raise HTTPException(status_code=401, detail="Invalid mock bearer token.")
    return Response(
        content=_MOCK_EAADHAAR_XML,
        media_type="application/xml",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/verification/digilocker/start")
async def start_digilocker_verification(data: DigiLockerConsent, request: Request):
    if not data.consent:
        raise HTTPException(status_code=400, detail="Consent is required to continue.")
    session_fingerprint = await current_session_fingerprint(request)
    settings = digilocker_settings_or_error()

    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(64)
    response = JSONResponse(
        {
            "authorization_url": authorization_url(settings, state, verifier),
        },
        headers={"Cache-Control": "no-store"},
    )
    response.set_cookie(
        DIGILOCKER_STATE_COOKIE,
        seal_payload(
            {
                "state": state,
                "verifier": verifier,
                "session_hash": session_fingerprint,
                "mode": settings.mode,
            },
            settings.state_secret,
        ),
        max_age=DIGILOCKER_STATE_TTL,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path=DIGILOCKER_COOKIE_PATH,
    )
    response.delete_cookie(
        DIGILOCKER_VERIFIED_COOKIE,
        path=DIGILOCKER_COOKIE_PATH,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
    )
    response.delete_cookie(
        DIGILOCKER_DEMO_COOKIE,
        path=DIGILOCKER_COOKIE_PATH,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
    )
    return response


@app.get("/api/verification/digilocker/callback")
async def digilocker_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    try:
        session_fingerprint = await current_session_fingerprint(request)
    except HTTPException as exc:
        if exc.status_code != 401:
            return verification_redirect("error")
        response = RedirectResponse(
            "/in/login?next=%2Fin%2Floan-details",
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
        clear_digilocker_state(response)
        return response
    try:
        settings = digilocker_settings_or_error()
    except HTTPException:
        return verification_redirect("error")

    flow = open_payload(
        request.cookies.get(DIGILOCKER_STATE_COOKIE),
        settings.state_secret,
        ttl=DIGILOCKER_STATE_TTL,
    )
    flow_state = flow.get("state") if flow else None
    verifier = flow.get("verifier") if flow else None
    if (
        not flow
        or not state
        or not isinstance(flow_state, str)
        or not secrets.compare_digest(flow_state, state)
        or not isinstance(verifier, str)
        or flow.get("session_hash") != session_fingerprint
        or flow.get("mode") != settings.mode
    ):
        return verification_redirect("error")
    if error:
        return verification_redirect("cancelled")
    if not code:
        return verification_redirect("error")

    try:
        async with _digilocker_client(settings) as client:
            token_response = await client.post(
                settings.token_url,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": settings.redirect_uri,
                    "code_verifier": verifier,
                    "client_id": settings.client_id,
                    "client_secret": settings.client_secret,
                },
                headers={"Accept": "application/json"},
            )
            token_response.raise_for_status()
            token_payload = token_response.json()
            if not isinstance(token_payload, dict):
                raise ValueError("DigiLocker returned an invalid token response.")
            access_token = token_payload.get("access_token")
            token_type = token_payload.get("token_type", "")
            if not isinstance(access_token, str) or not access_token:
                raise ValueError("DigiLocker did not return an access token.")
            if not isinstance(token_type, str) or token_type.lower() != "bearer":
                raise ValueError("DigiLocker returned an unsupported token type.")

            document_response = await client.get(
                settings.eaadhaar_url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/xml",
                },
            )
            document_response.raise_for_status()
            if not is_successful_eaadhaar_xml(document_response.content):
                raise ValueError("DigiLocker did not return a valid e-Aadhaar document.")
    except (httpx.HTTPError, ValueError):
        return verification_redirect("error")

    if settings.mode == "mock":
        response = verification_redirect("demo")
        response.set_cookie(
            DIGILOCKER_DEMO_COOKIE,
            seal_payload(
                {
                    "demo": "true",
                    "session_hash": session_fingerprint,
                },
                settings.state_secret,
            ),
            max_age=DIGILOCKER_VERIFIED_TTL,
            httponly=True,
            secure=COOKIE_SECURE,
            samesite="lax",
            path=DIGILOCKER_COOKIE_PATH,
        )
        return response

    response = verification_redirect("verified")
    response.set_cookie(
        DIGILOCKER_VERIFIED_COOKIE,
        seal_payload(
            {
                "verified": "true",
                "session_hash": session_fingerprint,
            },
            settings.state_secret,
        ),
        max_age=DIGILOCKER_VERIFIED_TTL,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path=DIGILOCKER_COOKIE_PATH,
    )
    response.delete_cookie(
        DIGILOCKER_DEMO_COOKIE,
        path=DIGILOCKER_COOKIE_PATH,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
    )
    return response


@app.get("/api/verification/digilocker/status")
async def digilocker_verification_status(request: Request):
    session_fingerprint = await current_session_fingerprint(request)
    try:
        settings = settings_from_env()
    except DigiLockerConfigurationError as exc:
        raise HTTPException(
            status_code=503,
            detail="DigiLocker sandbox configuration is incomplete or invalid.",
        ) from exc

    verified_flow = (
        open_payload(
            request.cookies.get(DIGILOCKER_VERIFIED_COOKIE),
            settings.state_secret,
            ttl=DIGILOCKER_VERIFIED_TTL,
        )
        if settings and settings.mode == "api_setu"
        else None
    )
    demo_flow = (
        open_payload(
            request.cookies.get(DIGILOCKER_DEMO_COOKIE),
            settings.state_secret,
            ttl=DIGILOCKER_VERIFIED_TTL,
        )
        if settings and settings.mode == "mock"
        else None
    )
    return JSONResponse(
        {
            "configured": settings is not None,
            "mode": settings.mode if settings else "disabled",
            "verified": bool(
                verified_flow
                and verified_flow.get("verified") == "true"
                and verified_flow.get("session_hash") == session_fingerprint
            ),
            "demo_completed": bool(
                demo_flow
                and demo_flow.get("demo") == "true"
                and demo_flow.get("session_hash") == session_fingerprint
            ),
        },
        headers={"Cache-Control": "no-store"},
    )


@app.api_route("/api/loans", methods=["GET", "POST"])
async def loans_proxy(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    upstream = await forward_request(request, LOAN_SERVICE_URL, "api/loans", token=token)
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
    )


@app.get("/api/loans/{application_id}")
async def loan_application_proxy(application_id: str, request: Request):
    token = request.cookies.get(COOKIE_NAME)
    upstream = await forward_request(
        request, LOAN_SERVICE_URL, f"api/loans/{application_id}", token=token
    )
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type=upstream.headers.get("content-type"),
    )


@app.get("/health")
def health():
    return {"status": "ok"}

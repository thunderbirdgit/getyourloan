import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC_DIR = os.path.join(BASE_DIR, "static")
AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001").rstrip("/")
LOAN_SERVICE_URL = os.getenv("LOAN_SERVICE_URL", "http://localhost:8002").rstrip("/")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
REGIONS = {"in", "us", "uk"}
AUTH_PATHS = {"login", "register", "me", "logout"}
COOKIE_NAME = "getyourloan_session"


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield


app = FastAPI(title="ClearPath Lending Gateway", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=os.path.join(STATIC_DIR, "assets")), name="assets")


def page() -> FileResponse:
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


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

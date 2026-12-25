"""Browser sign-in. The public bearer API and /mcp still work independently."""
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import auth, public
from .db import transaction
from .models import Credentials, Signup

COOKIE = "twiggy_session"
router = APIRouter(prefix="/api/web")


def marker(token):
    # A tab opened by one user must not act on a different user's new cookie.
    return auth.digest("twiggy-tab:" + token)[:32]


def authorization(request: Request, bearer: Annotated[
        HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))]):
    if bearer:
        return "Bearer " + bearer.credentials
    token = request.cookies.get(COOKIE)
    supplied = request.headers.get("x-twiggy-session", "")
    if not token or not supplied.isascii() or not secrets.compare_digest(supplied, marker(token)):
        raise HTTPException(401, "Session changed. Reload and sign in again.")
    return "Bearer " + token


def browser_request(request: Request, response: Response):
    # Require a custom header on cookie creation and discovery. No cross-origin CORS.
    if request.headers.get("x-twiggy-web") != "1":
        raise HTTPException(403, "Browser header required")
    response.headers["Cache-Control"] = "no-store"


def set_session(request, response, token, email):
    response.set_cookie(COOKIE, token, max_age=86400, path="/api", httponly=True,
                        samesite="strict", secure=bool(public.HOST) or request.url.scheme == "https")
    return {"session": marker(token), "email": email.casefold()}


@router.post("/register", dependencies=[Depends(browser_request)])
def register(request: Request, response: Response, data: Signup):
    token = auth.register(data.profile, data)["token"]
    return set_session(request, response, token, data.email)


@router.post("/login", dependencies=[Depends(browser_request)])
def login(request: Request, response: Response, data: Credentials):
    return set_session(request, response, auth.login(data)["token"], data.email)


@router.get("/session", dependencies=[Depends(browser_request)])
def current(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        with transaction() as db:
            user = auth.identity(db, "Bearer " + token)
    except HTTPException as error:
        if error.status_code != 401:
            raise
        response.delete_cookie(COOKIE, path="/api")
        return None
    return {"session": marker(token), "email": user["email"]}

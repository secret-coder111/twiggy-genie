from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
from . import auth, catalogue, commerce, public, tools, tracking, web_session
from .agent.routes import router as chat_router
from .db import counts, initialize, transaction
from .models import Approval, CartEdit, Credentials, Filters, Profile, Signup


@asynccontextmanager
async def lifespan(app):
    initialize()
    async with tools.server.session_manager.run():
        yield


app = FastAPI(title="Twiggy Commerce", version="0.1.0", lifespan=lifespan)
if public.HOST:
    app.add_middleware(public.PublicLimits)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[public.HOST, "localhost", "127.0.0.1"])
app.include_router(chat_router)
app.include_router(web_session.router)
app.include_router(tracking.router)
STATIC = Path(__file__).with_name("static")


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc):
    # Do not echo raw passwords, tokens or entire request bodies on validation errors.
    return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, 422)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    with transaction() as db:
        return {"status": "ok", **counts(db)}


@app.post("/api/eval/token")
def eval_token(profile: Profile):
    return auth.register(profile)


@app.post("/api/auth/register")
def signup(data: Signup):
    return auth.register(data.profile, data)


@app.post("/api/auth/login")
def login(data: Credentials):
    return auth.login(data)


def session(request: Request, response: Response, header: Annotated[str, Depends(web_session.authorization)]):
    response.headers["Cache-Control"] = "no-store"
    write = request.method != "GET"
    with transaction(write) as db:
        yield db, auth.identity(db, header, write)


Session = Annotated[tuple, Depends(session, scope="function")]


@app.post("/api/auth/logout")
def logout(request: Request, response: Response, session: Session,
           header: Annotated[str, Depends(web_session.authorization)]):
    db, _ = session
    token = header.split(" ", 1)[1]
    db.execute("DELETE FROM sessions WHERE digest=?", auth.digest(token))
    if request.cookies.get(web_session.COOKIE) == token:
        response.delete_cookie(web_session.COOKIE, path="/api")
    return {"ok": True}


@app.get("/api/profile")
def profile(session: Session):
    return session[1]["profile"]


@app.put("/api/profile")
def replace_profile(profile: Profile, session: Session):
    """Replace the entire profile and clear the cart and any pending approval."""
    return auth.update_profile(*session, profile)


@app.get("/api/restaurants")
def restaurants(filters: Annotated[Filters, Query()], session: Session):
    return catalogue.search(*session, filters)


@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, session: Session):
    return catalogue.get_menu(*session, restaurant_id)


@app.get("/api/cart")
def cart(session: Session):
    return commerce.cart(*session)


@app.post("/api/cart")
def edit(data: CartEdit, session: Session):
    return commerce.edit(*session, data)


@app.post("/api/orders/preview")
def preview(session: Session):
    return commerce.preview(*session)


@app.post("/api/orders")
def place(data: Approval, session: Session):
    return commerce.place(*session, data)


@app.get("/api/orders")
def history(session: Session):
    return commerce.history(*session)


@app.get("/api/orders/{order_id}")
def track(order_id: str, session: Session):
    return commerce.track(*session, order_id)


@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str, session: Session):
    return commerce.track(*session, order_id, True)


app.mount("/assets", StaticFiles(directory=STATIC), name="assets")
# Keep the exact /mcp path and avoid the /mcp/ redirect of a nested router.
class MCPApp:
    async def __call__(self, scope, receive, send):
        await tools.authenticated_transport(scope, receive, send)


app.add_route("/mcp", MCPApp(), methods=["GET", "POST", "DELETE"])

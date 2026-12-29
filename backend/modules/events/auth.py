"""Site-bound opaque sessions. Passwords and bearer values never enter SQL."""
import asyncio
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field, SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from shared.contracts import Contract, Id

router = APIRouter(prefix="/api/v1/auth")
bearer = HTTPBearer(auto_error=False)
DUMMY_SALT = secrets.token_bytes(16)


class Login(Contract):
    user_id: Id
    site_id: Id
    password: SecretStr = Field(min_length=1, max_length=256)


class Identity(Contract):
    user_id: Id
    site_id: Id
    member_role: str


class Session(Identity):
    access_token: str = Field(repr=False)
    token_type: str = "bearer"
    expires_in: int = 1800


@dataclass
class Principal:
    db: AsyncConnection
    identity: Identity
    digest: bytes = field(repr=False)


def derive(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=192*1024**2)


def token_digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def denied():
    return HTTPException(401, "INVALID_CREDENTIALS", headers={"WWW-Authenticate": "Bearer"})


# A service never inherits a human role, even if the same user has a membership.
ROLE = """CASE WHEN a.service_site IS NULL THEN m.member_role
               WHEN a.service_site=:site THEN 'service' END"""


@router.post("/login")
async def login(payload: Login, request: Request) -> Session:
    args = {"user": payload.user_id, "site": payload.site_id}
    state = request.app.state
    async with state.password_slots, state.engine.begin() as db:
        account = (await db.execute(text(f"""
            SELECT a.salt,a.password_digest,a.enabled,a.blocked_until > clock_timestamp() AS blocked,
                   {ROLE} AS member_role
            FROM auth_accounts a LEFT JOIN site_members m
              ON m.user_id=a.user_id AND m.site_id=:site
            WHERE a.user_id=:user FOR UPDATE OF a
        """), args)).mappings().first()
        salt = account["salt"] if account else DUMMY_SALT
        actual = await asyncio.to_thread(derive, payload.password.get_secret_value(), salt)
        matched = secrets.compare_digest(actual, account["password_digest"] if account else bytes(64))
        if not account or not account["enabled"] or account["blocked"]:
            raise denied()
        if not matched:
            await db.execute(text("""
                UPDATE auth_accounts SET failures=(failures+1)%5,
                    blocked_until=CASE WHEN failures>=4 THEN clock_timestamp()+interval '1 minute' END
                WHERE user_id=:user
            """), args)
        elif account["member_role"]:
            await db.execute(text("""
                UPDATE auth_accounts SET failures=0,blocked_until=NULL WHERE user_id=:user
            """), args)
            token = secrets.token_urlsafe(32)
            await db.execute(text("""
                INSERT INTO auth_sessions(token_digest,user_id,site_id,member_role)
                VALUES (:digest,:user,:site,:role)
            """), dict(args, digest=token_digest(token), role=account["member_role"]))
            return Session(user_id=payload.user_id, site_id=payload.site_id,
                           member_role=account["member_role"], access_token=token)
    # Commit the failed-attempt counter before returning the generic error.
    raise denied()


async def authenticated(request: Request,
                        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
    if (not credentials or len(request.headers.getlist("authorization")) != 1
            or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", credentials.credentials)):
        raise denied()
    digest = token_digest(credentials.credentials)
    async with request.app.state.engine.begin() as db:
        lock = "UPDATE" if request.url.path.endswith("/logout") else "SHARE"
        role_expr = ROLE.replace(":site", "s.site_id")
        row = (await db.execute(text(f"""
            SELECT s.user_id,s.site_id,s.member_role
            FROM auth_sessions s JOIN auth_accounts a USING(user_id)
            LEFT JOIN site_members m ON m.user_id=s.user_id AND m.site_id=s.site_id
            WHERE s.token_digest=:digest AND s.revoked_at IS NULL AND s.expires_at>clock_timestamp()
              AND a.enabled AND s.member_role=({role_expr})
            FOR {lock} OF s FOR SHARE OF a
        """), {"digest": digest})).mappings().first()
        if not row:
            raise denied()
        await db.execute(text("""
            SELECT set_config('vt.site',:site_id,true),set_config('vt.actor',:user_id,true),
                   set_config('vt.role',:member_role,true)
        """), dict(row))
        yield Principal(db, Identity.model_validate(row), digest)


Current = Annotated[Principal, Depends(authenticated, scope="function")]


@router.get("/me")
async def me(actor: Current) -> Identity:
    return actor.identity


@router.post("/logout", status_code=204)
async def logout(actor: Current):
    await actor.db.execute(text("""
        UPDATE auth_sessions SET revoked_at=clock_timestamp() WHERE token_digest=:digest
    """), {"digest": actor.digest})
    return Response(status_code=204)

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response, status

from app.core.config import Settings
from app.core.deps import DbDep, SettingsDep, StorageDep, client_ip, require_json, verify_origin
from app.modules.auth.dependencies import AuthDep, CurrentUser
from app.modules.auth.schemas import DeleteAccountRequest, LoginRequest, MeResponse, RegisterRequest
from app.modules.auth.service import AuthService, IssuedSession, RequestMeta
from app.modules.interviews import service as interview_service
from app.modules.kits import proposals as kit_proposals
from app.modules.mentor import service as mentor_service
from app.modules.resumes import service as resume_service
from app.modules.visuals import service as visuals_service

router = APIRouter(tags=["auth"])


def _meta(request: Request) -> RequestMeta:
    return RequestMeta(ip=client_ip(request), user_agent=request.headers.get("user-agent"))


def _set_session_cookies(response: Response, issued: IssuedSession, settings: Settings) -> None:
    max_age = settings.session_absolute_ttl_hours * 3600
    response.set_cookie(
        settings.session_cookie_name,
        issued.session_token,
        max_age=max_age,
        httponly=True,  # JS can never read the session token (XSS can't steal it)
        secure=settings.cookie_secure,
        samesite="lax",  # sent on top-level navigations, not on cross-site sub-requests
        path="/",
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        issued.csrf_token,
        max_age=max_age,
        httponly=False,  # the frontend reads it and echoes it in X-CSRF-Token
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def _clear_session_cookies(response: Response, settings: Settings) -> None:
    for name in (settings.session_cookie_name, settings.csrf_cookie_name):
        response.delete_cookie(name, path="/", secure=settings.cookie_secure)


@router.post(
    "/auth/register",
    response_model=MeResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_origin), Depends(require_json)],
)
async def register(
    body: RegisterRequest, request: Request, response: Response, db: DbDep, settings: SettingsDep
) -> MeResponse:
    user, issued = await AuthService(db, settings).register(
        email=body.email,
        password=body.password,
        display_name=body.display_name,
        meta=_meta(request),
    )
    _set_session_cookies(response, issued, settings)
    return MeResponse.model_validate(user)


@router.post(
    "/auth/login",
    response_model=MeResponse,
    dependencies=[Depends(verify_origin), Depends(require_json)],
)
async def login(
    body: LoginRequest, request: Request, response: Response, db: DbDep, settings: SettingsDep
) -> MeResponse:
    user, issued = await AuthService(db, settings).login(
        email=body.email, password=body.password, meta=_meta(request)
    )
    _set_session_cookies(response, issued, settings)
    return MeResponse.model_validate(user)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    ctx: AuthDep, request: Request, response: Response, db: DbDep, settings: SettingsDep
) -> Response:
    await AuthService(db, settings).logout(ctx.session, ip=client_ip(request))
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_session_cookies(response, settings)
    return response


@router.post("/auth/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(
    user: CurrentUser, request: Request, response: Response, db: DbDep, settings: SettingsDep
) -> Response:
    await AuthService(db, settings).logout_all(user.id, ip=client_ip(request))
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_session_cookies(response, settings)
    return response


@router.get("/auth/me", response_model=MeResponse)
async def me(user: CurrentUser) -> MeResponse:
    return MeResponse.model_validate(user)


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, tags=["users"])
async def delete_account(
    body: DeleteAccountRequest,
    user: CurrentUser,
    request: Request,
    response: Response,
    db: DbDep,
    settings: SettingsDep,
    storage: StorageDep,
) -> Response:
    """Permanently delete the account and all user-owned data (requires password)."""
    # Collect file keys BEFORE the cascade removes the rows, delete files AFTER commit.
    keys = await resume_service.storage_keys_for_user(db, user.id)
    keys += await interview_service.voice_storage_keys_for_user(db, user.id)
    keys += await mentor_service.storage_keys(db, user.id)
    keys += await visuals_service.storage_keys(db, user.id)
    # Agent checkpoints live outside the cascading tables: purge them explicitly.
    await kit_proposals.purge_user_threads(db, request.app.state.resources, user.id)
    await interview_service.purge_user_threads(db, request.app.state.resources, user.id)
    await AuthService(db, settings).delete_account(user, body.password, ip=client_ip(request))
    for key in keys:
        await storage.delete(key)
    response.status_code = status.HTTP_204_NO_CONTENT
    _clear_session_cookies(response, settings)
    return response

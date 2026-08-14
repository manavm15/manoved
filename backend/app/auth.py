from dataclasses import dataclass
from collections.abc import Mapping
from typing import Any

import jwt
from fastapi import Header, HTTPException, Request, status
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Membership, Tenant, User


@dataclass(frozen=True)
class AuthIdentity:
    email: str
    tenant_slug: str
    tenant_name: str
    role: str
    clerk_user_id: str | None = None
    clerk_org_id: str | None = None
    name: str | None = None


def _slugify(value: str) -> str:
    slug = "".join(char.lower() if char.isalnum() else "-" for char in value)
    slug = "-".join(part for part in slug.split("-") if part)
    return slug[:80] or "default"


def _identity_from_mock_headers(
    user_email: str | None,
    tenant_slug: str | None,
    tenant_name: str | None,
) -> AuthIdentity:
    email = user_email or "local.user@smartpage.dev"
    slug = tenant_slug or "local-workspace"
    return AuthIdentity(
        email=email,
        tenant_slug=slug,
        tenant_name=tenant_name or "Local Workspace",
        role="owner",
        name=email.split("@")[0].replace(".", " ").title(),
    )


def _header_value(headers: Mapping[str, str], *names: str) -> str | None:
    for name in names:
        value = headers.get(name)
        if value:
            return value
    lowered = {key.lower(): value for key, value in headers.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value:
            return value
    return None


def _identity_from_databricks_headers(headers: Mapping[str, str]) -> AuthIdentity | None:
    email = _header_value(headers, "x-forwarded-email")
    username = _header_value(headers, "x-forwarded-preferred-username")
    user_id = _header_value(headers, "x-forwarded-user")
    if not (email or username or user_id):
        return None

    identity_email = email or (username if username and "@" in username else None)
    if not identity_email:
        identity_email = f"{user_id or username}@databricks.local"

    host = _header_value(headers, "x-forwarded-host")
    email_domain = identity_email.split("@", 1)[1] if "@" in identity_email else "databricks"
    tenant_hint = host or email_domain or "databricks-workspace"
    tenant_slug = _slugify(tenant_hint)
    tenant_name = tenant_hint.replace(".", " ").replace("-", " ").title()

    return AuthIdentity(
        email=identity_email,
        tenant_slug=tenant_slug,
        tenant_name=tenant_name,
        role="member",
        name=username or email or user_id or identity_email,
    )


def _decode_clerk_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.clerk_jwks_url or not settings.clerk_issuer:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Clerk auth is enabled but CLERK_JWKS_URL and CLERK_ISSUER are not set.",
        )

    jwks_client = PyJWKClient(settings.clerk_jwks_url)
    signing_key = jwks_client.get_signing_key_from_jwt(token)
    options = {"verify_aud": bool(settings.clerk_audience)}
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["RS256"],
        audience=settings.clerk_audience,
        issuer=settings.clerk_issuer,
        options=options,
    )


def _identity_from_clerk(request: Request) -> AuthIdentity:
    auth_header = request.headers.get("authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token.")

    claims = _decode_clerk_token(token)
    email = (
        claims.get("email")
        or claims.get("primary_email_address")
        or claims.get("email_address")
        or claims.get("sub")
    )
    if not email:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Token has no email claim.")

    org_id = claims.get("org_id")
    org_slug = claims.get("org_slug") or _slugify(org_id or email.split("@")[-1])
    org_name = claims.get("org_name") or org_slug.replace("-", " ").title()
    return AuthIdentity(
        email=email,
        tenant_slug=org_slug,
        tenant_name=org_name,
        role=claims.get("org_role") or "member",
        clerk_user_id=claims.get("sub"),
        clerk_org_id=org_id,
        name=claims.get("name") or claims.get("full_name"),
    )


def resolve_identity_from_headers(
    headers: Mapping[str, str],
    x_smartpage_user: str | None = None,
    x_smartpage_tenant: str | None = None,
    x_smartpage_tenant_name: str | None = None,
) -> AuthIdentity:
    settings = get_settings()
    if settings.clerk_enabled:
        class HeaderRequest:
            def __init__(self, request_headers: Mapping[str, str]) -> None:
                self.headers = request_headers

        return _identity_from_clerk(HeaderRequest(headers))  # type: ignore[arg-type]
    databricks_identity = _identity_from_databricks_headers(headers)
    if databricks_identity is not None:
        return databricks_identity
    return _identity_from_mock_headers(x_smartpage_user, x_smartpage_tenant, x_smartpage_tenant_name)


def resolve_identity(
    request: Request,
    x_smartpage_user: str | None = Header(default=None),
    x_smartpage_tenant: str | None = Header(default=None),
    x_smartpage_tenant_name: str | None = Header(default=None),
) -> AuthIdentity:
    return resolve_identity_from_headers(
        request.headers,
        x_smartpage_user=x_smartpage_user,
        x_smartpage_tenant=x_smartpage_tenant,
        x_smartpage_tenant_name=x_smartpage_tenant_name,
    )


def ensure_actor(db: Session, identity: AuthIdentity) -> tuple[Tenant, User, Membership]:
    for attempt in range(2):
        try:
            return _ensure_actor_once(db, identity)
        except IntegrityError:
            db.rollback()
            if attempt:
                raise
    raise RuntimeError("Unable to resolve SmartPage actor.")


def _ensure_actor_once(db: Session, identity: AuthIdentity) -> tuple[Tenant, User, Membership]:
    tenant = None
    if identity.clerk_org_id:
        tenant = db.scalar(select(Tenant).where(Tenant.clerk_org_id == identity.clerk_org_id))
    if tenant is None:
        tenant = db.scalar(select(Tenant).where(Tenant.slug == identity.tenant_slug))
    if tenant is None:
        tenant = Tenant(
            name=identity.tenant_name,
            slug=identity.tenant_slug,
            clerk_org_id=identity.clerk_org_id,
        )
        db.add(tenant)
        db.flush()

    user = None
    if identity.clerk_user_id:
        user = db.scalar(select(User).where(User.clerk_user_id == identity.clerk_user_id))
    if user is None:
        user = db.scalar(select(User).where(User.email == identity.email))
    if user is None:
        user = User(
            email=identity.email,
            name=identity.name,
            clerk_user_id=identity.clerk_user_id,
        )
        db.add(user)
        db.flush()

    membership = db.scalar(
        select(Membership).where(Membership.tenant_id == tenant.id, Membership.user_id == user.id)
    )
    if membership is None:
        membership = Membership(tenant_id=tenant.id, user_id=user.id, role=identity.role)
        db.add(membership)
    else:
        membership.role = identity.role or membership.role
    db.commit()
    return tenant, user, membership

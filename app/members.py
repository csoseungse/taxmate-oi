"""회원 인증 및 관리. 세션 원문과 비밀번호는 DB에 저장하지 않습니다."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from postgrest.exceptions import APIError

from app.db import supabase
from app.models import LoginRequest, MemberCreate, MemberUpdate

router = APIRouter(tags=["회원 관리"])
bearer = HTTPBearer(auto_error=False)
PUBLIC = "id,username,email,business_name,business_number,tax_type,industry_category,is_admin,created_at,updated_at"


def hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
    return f"scrypt${salt}${digest}"


def verify_password(password, encoded):
    try:
        kind, salt, digest = encoded.split("$")
        if kind != "scrypt":
            return False
        actual = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=1).hex()
        return hmac.compare_digest(actual, digest)
    except (ValueError, TypeError, AttributeError):
        return False


DUMMY_HASH = hash_password(secrets.token_urlsafe(32))


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def current_member(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if not credentials:
        raise HTTPException(401, "로그인이 필요합니다.", headers={"WWW-Authenticate": "Bearer"})
    sessions = supabase.table("member_sessions").select("user_id").eq("token_hash", token_hash(credentials.credentials)).gt("expires_at", datetime.now(timezone.utc).isoformat()).execute().data
    if not sessions:
        raise HTTPException(401, "로그인이 만료되었습니다.")
    rows = supabase.table("users").select(PUBLIC).eq("id", sessions[0]["user_id"]).execute().data
    if not rows:
        raise HTTPException(401, "회원을 찾을 수 없습니다.")
    return rows[0]


def admin_member(member=Depends(current_member)):
    if not member["is_admin"]:
        raise HTTPException(403, "관리자 권한이 필요합니다.")
    return member


def create_member(payload):
    row = payload.model_dump(exclude={"password"})
    row["id"] = str(uuid4())
    row["password_hash"] = hash_password(payload.password)
    try:
        try:
            result = supabase.table("users").insert(row).execute().data[0]
        except APIError as exc:
            # 기존 공유 DB의 필수 name 컬럼과 호환합니다. 실패한 INSERT만 재시도합니다.
            if exc.code != "23502" or 'column "name"' not in exc.message:
                raise
            result = supabase.table("users").insert({**row, "name": payload.username}).execute().data[0]
    except APIError as exc:
        if exc.code == "23505":
            raise HTTPException(409, "이미 사용 중인 아이디 또는 이메일입니다.") from None
        if exc.code in {"42703", "42P01", "PGRST204", "PGRST205"}:
            raise HTTPException(
                503,
                "회원가입용 DB 테이블 또는 컬럼이 준비되지 않았습니다. "
                "관리자가 Supabase SQL Editor에서 sql/members.sql 적용 여부를 확인해 주세요.",
            ) from None
        if exc.code == "42501":
            raise HTTPException(
                503,
                "회원 저장 권한이 없습니다. 관리자가 서버의 SUPABASE_SERVICE_ROLE_KEY와 "
                "users 테이블의 service_role 권한을 확인해 주세요.",
            ) from None
        raise HTTPException(503, "회원 저장 중 DB 오류가 발생했습니다. 관리자에게 문의해 주세요.") from None
    return {key: result.get(key) for key in PUBLIC.split(",")}


@router.post("/auth/register", status_code=201)
def register(payload: MemberCreate):
    return create_member(payload)


@router.post("/auth/login")
def login(payload: LoginRequest):
    rows = supabase.table("users").select("*").eq("username", payload.username).execute().data
    valid = verify_password(payload.password, (rows[0].get("password_hash") or DUMMY_HASH) if rows else DUMMY_HASH)
    if not rows or not valid:
        raise HTTPException(401, "아이디 또는 비밀번호가 올바르지 않습니다.")
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(hours=8)
    supabase.table("member_sessions").insert({"token_hash": token_hash(token), "user_id": rows[0]["id"], "expires_at": expires.isoformat()}).execute()
    return {"access_token": token, "token_type": "bearer", "expires_at": expires.isoformat()}


@router.post("/auth/logout", status_code=204)
def logout(credentials: HTTPAuthorizationCredentials = Depends(bearer), member=Depends(current_member)):
    supabase.table("member_sessions").delete().eq("token_hash", token_hash(credentials.credentials)).execute()


@router.get("/auth/me")
def me(member=Depends(current_member)):
    return member


@router.get("/members")
def members(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0), member=Depends(admin_member)):
    rows = supabase.table("users").select(PUBLIC).order("created_at", desc=True).range(offset, offset + limit - 1).execute().data or []
    return {"items": rows, "count": len(rows)}


@router.post("/members", status_code=201)
def add_member(payload: MemberCreate, member=Depends(admin_member)):
    return create_member(payload)


def authorize_target(member_id, member):
    if str(member_id) != member["id"] and not member["is_admin"]:
        raise HTTPException(403, "본인 정보만 관리할 수 있습니다.")


@router.get("/members/{member_id}")
def get_member(member_id: UUID, member=Depends(current_member)):
    authorize_target(member_id, member)
    rows = supabase.table("users").select(PUBLIC).eq("id", str(member_id)).execute().data
    if not rows:
        raise HTTPException(404, "회원을 찾을 수 없습니다.")
    return rows[0]


@router.put("/members/{member_id}")
def update_member(member_id: UUID, payload: MemberUpdate, member=Depends(current_member)):
    get_member(member_id, member)
    row = payload.model_dump(exclude={"password"})
    row["updated_at"] = datetime.now(timezone.utc).isoformat()
    if payload.password:
        row["password_hash"] = hash_password(payload.password)
    try:
        result = supabase.table("users").update(row).eq("id", str(member_id)).execute().data
    except APIError as exc:
        if exc.code == "23505":
            raise HTTPException(409, "이미 사용 중인 이메일입니다.") from None
        raise HTTPException(503, "회원 수정에 실패했습니다.") from None
    if payload.password:
        supabase.table("member_sessions").delete().eq("user_id", str(member_id)).execute()
    return {key: result[0].get(key) for key in PUBLIC.split(",")}


@router.delete("/members/{member_id}", status_code=204)
def delete_member(member_id: UUID, member=Depends(current_member)):
    target = get_member(member_id, member)
    if target["is_admin"]:
        raise HTTPException(409, "관리자 계정은 삭제할 수 없습니다.")
    from app.evidence import purge_member_files

    purge_member_files(str(member_id))
    supabase.table("users").delete().eq("id", str(member_id)).execute()

import hmac
import secrets
from hashlib import sha256
from uuid import uuid4
from sqlalchemy.orm import Session
from .config import get_settings
from .models_orm import ApiKey


def hash_api_key(api_key: str) -> str:
    return hmac.new(get_settings().server_secret.encode(), api_key.encode(), sha256).hexdigest()


def verify_api_key(api_key: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key(api_key), stored_hash)


def generate_api_key() -> tuple[str, str]:
    prefix = "pld_live_" + secrets.token_hex(2).upper()
    return f"{prefix}{secrets.token_urlsafe(32)}", prefix


def create_api_key(
    db: Session,
    application_id: str,
    key_name: str = "default",
    scopes: str = "chat:write,jobs:read,models:read,files:upload",
    plain_key: str | None = None,
    is_auto_generated: bool = False,
) -> tuple[ApiKey, str]:
    api_key, prefix = (plain_key, plain_key[:13]) if plain_key else generate_api_key()
    row = ApiKey(
        key_id=f"key-{uuid4().hex[:12]}",
        application_id=application_id,
        key_name=key_name,
        key_prefix=prefix,
        key_hash=hash_api_key(api_key),
        scopes=scopes,
        is_auto_generated=is_auto_generated,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, api_key


def revoke_key(db: Session, key_id: str, revoked_by: str = "admin") -> bool:
    row = db.get(ApiKey, key_id)
    if not row:
        return False
    from datetime import datetime
    row.status = "revoked"
    row.revoked_at = datetime.utcnow()
    row.revoked_by = revoked_by
    db.commit()
    return True

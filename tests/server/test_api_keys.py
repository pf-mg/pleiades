from server.legacy.api_keys import create_api_key, hash_api_key, verify_api_key, revoke_key
from server.legacy.database import Base, engine, SessionLocal
from server.legacy.models_orm import Application


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def test_api_key_hash_prefix_and_revoke():
    db = SessionLocal()
    app = Application(application_id="app-1", name="a", owner_id="o", system_id="s")
    db.add(app)
    db.commit()
    key, plain = create_api_key(db, "app-1")
    assert key.key_prefix.startswith("pld_live_")
    assert key.key_hash == hash_api_key(plain)
    assert verify_api_key(plain, key.key_hash)
    assert revoke_key(db, key.key_id)
    db.refresh(key)
    assert key.status == "revoked"

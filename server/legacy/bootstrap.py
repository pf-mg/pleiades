from uuid import uuid4
from sqlalchemy.orm import Session
from server.legacy.api_keys import create_api_key
from server.legacy.config import get_settings
from server.legacy.models_orm import Application, CentralModelWhitelist


def bootstrap_seed(db: Session):
    settings = get_settings()
    if settings.create_demo_application:
        app = db.query(Application).filter(Application.name == settings.demo_application_name).first()
        if not app:
            app = Application(
                application_id=f"app-{uuid4().hex[:12]}",
                name=settings.demo_application_name,
                description="Demo application for PLEIADES.",
                owner_id="demo",
                system_id=settings.demo_application_name,
                application_type="dashboard_demo",
            )
            db.add(app)
            db.commit()
            create_api_key(db, app.application_id, "demo", plain_key=settings.demo_application_key)
    if settings.create_demo_model_whitelist:
        for model in [m.strip() for m in settings.demo_allowed_models.split(",") if m.strip()]:
            exists = db.query(CentralModelWhitelist).filter(CentralModelWhitelist.model_name == model).first()
            if not exists:
                db.add(CentralModelWhitelist(
                    model_id=f"model-{uuid4().hex[:12]}",
                    model_name=model,
                    display_name=model,
                    description="Demo model approved for testing.",
                    status="approved",
                    is_enabled=True,
                ))
        db.commit()

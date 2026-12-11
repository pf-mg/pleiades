from uuid import uuid4
from sqlalchemy.orm import Session
from server.legacy.models_orm import Application


def create_application(db: Session, name: str, owner_id: str, system_id: str, application_type: str = "external") -> Application:
    row = Application(application_id=f"app-{uuid4().hex[:12]}", name=name, owner_id=owner_id, system_id=system_id, application_type=application_type)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row

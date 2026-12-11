import os
import typer
from server.legacy.api_keys import create_api_key, revoke_key
from server.legacy.applications import create_application
from server.legacy.database import SessionLocal, init_db
from server.legacy.models_orm import Application, CentralModelWhitelist, Worker
from uuid import uuid4

cli = typer.Typer(name="pleiades")
app_cli = typer.Typer()
key_cli = typer.Typer()
model_cli = typer.Typer()
worker_cli = typer.Typer()
cli.add_typer(app_cli, name="app")
cli.add_typer(key_cli, name="key")
cli.add_typer(model_cli, name="model")
cli.add_typer(worker_cli, name="worker")
cli.add_typer(worker_cli, name="node", hidden=True)  # deprecated alias


def require_admin_env():
    if not os.getenv("PLEIADES_ADMIN_API_KEY"):
        raise typer.BadParameter("PLEIADES_ADMIN_API_KEY must be set in the environment.")


@app_cli.command("create")
def app_create(name: str, owner: str = typer.Option(...), system_id: str = typer.Option(...)):
    require_admin_env()
    init_db()
    db = SessionLocal()
    row = create_application(db, name, owner, system_id)
    typer.echo(f"created application {row.application_id} {row.name}")


@app_cli.command("list")
def app_list():
    require_admin_env()
    init_db()
    db = SessionLocal()
    for row in db.query(Application).all():
        typer.echo(f"{row.application_id}\t{row.name}\t{row.status}\t{row.application_type}")


@app_cli.command("revoke")
def app_revoke(application_id: str):
    require_admin_env()
    init_db()
    db = SessionLocal()
    row = db.get(Application, application_id)
    if row:
        row.is_active = False
        row.status = "inactive"
        db.commit()
        typer.echo(f"revoked application {application_id}")


@key_cli.command("create")
def key_create(application_id: str, scopes: str = "chat:write,jobs:read,models:read,files:upload"):
    require_admin_env()
    init_db()
    db = SessionLocal()
    row, plain = create_api_key(db, application_id, scopes=scopes)
    typer.echo(f"created key {row.key_id} prefix={row.key_prefix}")
    typer.echo(f"api_key={plain}")


@key_cli.command("revoke")
def key_revoke(key_id: str):
    require_admin_env()
    init_db()
    db = SessionLocal()
    typer.echo(f"revoked={revoke_key(db, key_id)}")


@model_cli.command("approve")
def model_approve(model_name: str, display: str = typer.Option(None, "--display")):
    require_admin_env()
    init_db()
    db = SessionLocal()
    row = db.query(CentralModelWhitelist).filter(CentralModelWhitelist.model_name == model_name).first()
    if not row:
        row = CentralModelWhitelist(model_id=f"model-{uuid4().hex[:12]}", model_name=model_name, display_name=display or model_name)
        db.add(row)
    row.status = "approved"
    row.is_enabled = True
    db.commit()
    typer.echo(f"approved {model_name}")


@model_cli.command("disable")
def model_disable(model_name: str):
    require_admin_env()
    init_db()
    db = SessionLocal()
    row = db.query(CentralModelWhitelist).filter(CentralModelWhitelist.model_name == model_name).first()
    if row:
        row.status = "disabled"
        row.is_enabled = False
        db.commit()
    typer.echo(f"disabled {model_name}")


@model_cli.command("list")
def model_list():
    require_admin_env()
    init_db()
    db = SessionLocal()
    for row in db.query(CentralModelWhitelist).all():
        typer.echo(f"{row.model_id}\t{row.model_name}\t{row.status}\tenabled={row.is_enabled}")


@worker_cli.command("list")
def worker_list():
    require_admin_env()
    init_db()
    db = SessionLocal()
    for row in db.query(Worker).all():
        typer.echo(f"{row.worker_id}\t{row.worker_name}\tsafe={row.ollama_safe_to_use}\t{row.local_api_url}")


if __name__ == "__main__":
    cli()

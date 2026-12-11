def shared_models(local_models: list[str], share_all: bool, allowed_models_csv: str) -> list[str]:
    if share_all:
        return local_models
    allowed = {m.strip() for m in allowed_models_csv.split(",") if m.strip()}
    return [m for m in local_models if m in allowed]

from pathlib import Path
from typing import Any

import yaml
from fastapi import APIRouter

from config import get_settings


router = APIRouter(prefix="/api/v1/schema", tags=["schema"])


@router.get("")
async def get_schema() -> dict[str, Any]:
    settings = get_settings()
    schema_path = Path(settings.metadata_path)
    with schema_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)

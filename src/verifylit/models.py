import json
import os
from typing import Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Selection(Strict):
    span_id: str = Field(min_length=1)
    claim: str = Field(min_length=1)


class Selections(Strict):
    items: list[Selection]


class Semantic(Strict):
    relevance: int = Field(ge=0, le=3)
    supported: bool


def completion(task: Literal["extract", "semantic"], instructions, payload):
    model = os.getenv("VERIFYLIT_REVIEW_MODEL" if task == "semantic" else "VERIFYLIT_MODEL")
    if not model:
        raise ValueError(
            f"Set {'VERIFYLIT_REVIEW_MODEL' if task == 'semantic' else 'VERIFYLIT_MODEL'} for live inference."
        )
    base = os.getenv("VERIFYLIT_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    token = os.getenv("VERIFYLIT_API_KEY")
    if not token and base == "https://api.openai.com/v1":
        token = os.getenv("OPENAI_API_KEY")
    headers = {"Authorization": "Bearer " + token} if token else {}
    res = httpx.post(
        base + "/chat/completions",
        headers=headers,
        timeout=90,
        json={
            "model": model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        },
    )
    res.raise_for_status()
    return json.loads(res.json()["choices"][0]["message"]["content"])

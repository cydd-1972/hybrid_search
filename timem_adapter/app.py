"""Leaderboard Add/Search adapter backed by TiMem Cloud API."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Literal, Sequence

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    timem_base_url: str = "https://api.timem.cloud"
    timem_api_key: str = ""
    timem_character_id: str = "default"
    timem_layer: str = "L1"
    timem_memory_type: str = "L1"
    timem_timeout_sec: float = 60.0
    # Optional: also trigger TiMem generation and wait (slower, richer)
    timem_use_generation: bool = False
    timem_poll_interval_sec: float = 0.5
    timem_poll_timeout_sec: float = 60.0
    http_proxy: str = ""


settings = Settings()

app = FastAPI(
    title="TiMem Leaderboard Adapter",
    description="Translates eval-platform Add/Search into TiMem Cloud APIs",
    version="1.0.0",
)


class AddMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    timestamp: int | float | None = None


class PlatformAddRequest(BaseModel):
    request_id: str
    messages: list[AddMessage] = Field(..., min_length=1)
    user_id: str
    session_id: str


class PlatformSearchRequest(BaseModel):
    query: str
    user_id: str
    top_k: int = Field(..., ge=1, le=1000)
    options: list[str] | None = None


def _ms_to_iso(ms: int | float) -> str:
    return datetime.fromtimestamp(float(ms) / 1000.0, tz=timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _format_messages(messages: Sequence[dict[str, Any]]) -> tuple[str, str]:
    lines: list[str] = []
    timestamps: list[float] = []
    for msg in messages:
        role = str(msg.get("role") or "user")
        content = str(msg.get("content") or "")
        ts = msg.get("timestamp")
        if ts is not None:
            try:
                timestamps.append(float(ts))
                lines.append(f"[{_ms_to_iso(ts)}] {role}: {content}")
                continue
            except (TypeError, ValueError):
                pass
        lines.append(f"{role}: {content}")
    text = "\n".join(lines).strip()
    created_at = _ms_to_iso(max(timestamps)) if timestamps else _now_iso()
    return text, created_at


def _client() -> httpx.Client:
    if not settings.timem_api_key:
        raise HTTPException(status_code=500, detail="TIMEM_API_KEY is not configured")
    proxies = settings.http_proxy or None
    return httpx.Client(
        base_url=settings.timem_base_url.rstrip("/"),
        headers={
            "X-API-Key": settings.timem_api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        timeout=settings.timem_timeout_sec,
        proxy=proxies,
    )


def _normalize_created_at(value: Any) -> str:
    if not value:
        return _now_iso()
    s = str(value)
    if s.endswith("Z"):
        return s
    if "+" in s[10:] or s.count("-") >= 3:
        # already timezone-ish; keep
        return s
    return s + "Z" if "T" in s else s


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "backend": "timem"}


@app.post("/v1/add")
def platform_add(req: PlatformAddRequest) -> dict[str, Any]:
    """Leaderboard Add → TiMem batch (sync) [+ optional generation poll]."""
    text, created_at = _format_messages([m.model_dump() for m in req.messages])
    if not text:
        raise HTTPException(status_code=400, detail="messages content is empty")

    memory_item = {
        "user_id": req.user_id,
        "character_id": settings.timem_character_id,
        "session_id": req.session_id,
        "content": text,
        "layer": settings.timem_layer,
        "memory_type": settings.timem_memory_type,
        "metadata": {
            "request_id": req.request_id,
            "session_id": req.session_id,
            "user_id": req.user_id,
            "created_at": created_at,
        },
    }

    with _client() as client:
        try:
            resp = client.post("/api/v1/memory/batch", json={"memories": [memory_item]})
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"TiMem batch request failed: {exc}") from exc

        if resp.status_code not in (200, 201):
            raise HTTPException(
                status_code=502,
                detail={
                    "message": "TiMem batch rejected",
                    "status_code": resp.status_code,
                    "body": _safe_json(resp),
                },
            )

        body = _safe_json(resp)
        failed = int(body.get("failed_count") or 0) if isinstance(body, dict) else 0
        if failed:
            raise HTTPException(
                status_code=502,
                detail={"message": "TiMem batch partially failed", "body": body},
            )

        if settings.timem_use_generation:
            _trigger_and_wait_generation(
                client,
                user_id=req.user_id,
                session_id=req.session_id,
                messages=[m.model_dump() for m in req.messages],
            )

    return {
        "success": True,
        "request_id": req.request_id,
        "user_id": req.user_id,
        "session_id": req.session_id,
    }


@app.post("/v1/search")
def platform_search(req: PlatformSearchRequest) -> dict[str, Any]:
    """Leaderboard Search → TiMem search, map to data[]."""
    query = req.query
    if req.options:
        query = query + "\n" + "\n".join(str(o) for o in req.options)

    payload = {
        "query_text": query,
        "user_id": req.user_id,
        "character_id": settings.timem_character_id,
        "format": "simple",
        "size": req.top_k,
        "page": 1,
        "config": {"search_mode": "simple"},
    }

    with _client() as client:
        try:
            resp = client.post("/api/v1/memory/search", json=payload)
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=502, detail=f"TiMem search request failed: {exc}") from exc

        if resp.status_code != 200:
            raise HTTPException(
                status_code=502,
                detail={
                    "message": "TiMem search rejected",
                    "status_code": resp.status_code,
                    "body": _safe_json(resp),
                },
            )
        body = _safe_json(resp)

    items = []
    if isinstance(body, dict):
        items = body.get("memories") or body.get("results") or body.get("items") or []
        if isinstance(body.get("data"), dict):
            data_obj = body["data"]
            items = data_obj.get("results") or data_obj.get("memories") or items

    data: list[dict[str, Any]] = []
    for item in items[: req.top_k]:
        if not isinstance(item, dict):
            continue
        meta = item.get("metadata") or {}
        score = meta.get("score", item.get("score", 0.0))
        try:
            score_f = float(score)
        except (TypeError, ValueError):
            score_f = 0.0
        data.append(
            {
                "id": str(item.get("id") or ""),
                "content": str(item.get("memory") or item.get("content") or item.get("text") or ""),
                "score": score_f,
                "created_at": _normalize_created_at(item.get("created_at")),
            }
        )

    return {"data": data}


def _trigger_and_wait_generation(
    client: httpx.Client,
    *,
    user_id: str,
    session_id: str,
    messages: list[dict[str, Any]],
) -> None:
    payload = {
        "user_id": user_id,
        "character_id": settings.timem_character_id,
        "session_id": session_id,
        "messages": [
            {"role": m.get("role"), "content": m.get("content")}
            for m in messages
            if m.get("content")
        ],
    }
    resp = client.post("/api/v1/memory/", json=payload)
    if resp.status_code not in (200, 202):
        raise HTTPException(
            status_code=502,
            detail={"message": "TiMem generation rejected", "body": _safe_json(resp)},
        )
    body = _safe_json(resp)
    task_id = body.get("task_id") if isinstance(body, dict) else None
    if not task_id:
        return

    poll_url = f"/api/v1/memory/memory-generation/tasks/{task_id}"
    deadline = time.time() + settings.timem_poll_timeout_sec
    while time.time() < deadline:
        pr = client.get(poll_url)
        pb = _safe_json(pr)
        status = pb.get("status") if isinstance(pb, dict) else None
        if status in {"completed", "success", "done"}:
            return
        if status in {"failed", "error"}:
            raise HTTPException(
                status_code=502,
                detail={"message": "TiMem generation failed", "body": pb},
            )
        time.sleep(settings.timem_poll_interval_sec)
    raise HTTPException(status_code=504, detail=f"TiMem generation timed out: {task_id}")


def _safe_json(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return {"raw": resp.text[:2000]}

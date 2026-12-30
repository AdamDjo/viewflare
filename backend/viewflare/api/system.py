"""The health check, and the answer for a path no route has."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from viewflare import __version__


def health_router() -> APIRouter:
    api = APIRouter(prefix="/api")

    @api.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return api


def unknown_router() -> APIRouter:
    """Include it after every other router: it catches what none of them matched."""
    api = APIRouter(prefix="/api")

    # Unknown API paths answer in JSON instead of falling through to the web interface.
    # Unknown API paths answer in JSON instead of falling through to the web interface.
    @api.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
    def unknown_api_path(path: str) -> None:
        raise HTTPException(status_code=404, detail=f"No API endpoint at /api/{path}")

    return api

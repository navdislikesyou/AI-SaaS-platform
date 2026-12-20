"""Version 1 API router.

Aggregates the v1 sub-routers. Adding a new area means adding a module here
and nothing else.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import (
    account,
    activity,
    agents,
    auth,
    automation,
    employee_insights,
    google_oauth,
    health,
    knowledge,
    meetings,
    organizations,
    performance,
    users,
)

api_router = APIRouter()
api_router.include_router(account.router)
api_router.include_router(employee_insights.router)
api_router.include_router(google_oauth.router)
api_router.include_router(health.router)
api_router.include_router(agents.router)
api_router.include_router(activity.router)
api_router.include_router(knowledge.router)
api_router.include_router(automation.router)
api_router.include_router(meetings.router)
api_router.include_router(performance.router)
api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(organizations.router)

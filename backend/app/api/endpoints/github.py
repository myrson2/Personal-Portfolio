from fastapi import APIRouter, BackgroundTasks, Query

from app.core.config import settings
from app.models.github import GitHubCalendarResponse, GitHubOverviewResponse
from app.services.github_service import github_service

router = APIRouter()


@router.get("/github/overview", response_model=GitHubOverviewResponse, tags=["GitHub"])
async def get_github_overview(
    background_tasks: BackgroundTasks,
    username: str = Query(default=None, description="GitHub username to query"),
):
    target_user = username or settings.GITHUB_USERNAME
    return await github_service.get_overview(target_user, background_tasks=background_tasks)


@router.get("/github/calendar", response_model=GitHubCalendarResponse, tags=["GitHub"])
async def get_github_calendar(
    username: str = Query(default=None, description="GitHub username to query"),
):
    target_user = username or settings.GITHUB_USERNAME
    return await github_service.get_calendar(target_user)

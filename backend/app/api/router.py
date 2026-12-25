from fastapi import APIRouter

from app.api import health
from app.auth import invitation_router, password_router, registration_router
from app.auth import router as auth
from app.catalog import router as catalog
from app.copilot import router as copilot
from app.datasources import router as datasources
from app.images import router as images
from app.jobs import router as jobs
from app.organizations import router as organization
from app.reports import categories_router as report_categories
from app.reports import router as reports
from app.reports import saved_router as saved_reports
from app.schedules import router as schedules
from app.users import router as users

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(registration_router.router)
api_router.include_router(password_router.router)
api_router.include_router(invitation_router.router)
api_router.include_router(users.router)
api_router.include_router(datasources.router)
api_router.include_router(catalog.router)
api_router.include_router(reports.router)
api_router.include_router(saved_reports.router)
api_router.include_router(report_categories.router)
api_router.include_router(images.router)
api_router.include_router(copilot.router)
api_router.include_router(jobs.router)
api_router.include_router(schedules.router)
api_router.include_router(organization.router)

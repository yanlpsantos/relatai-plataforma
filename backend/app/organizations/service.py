import re
import secrets
import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.organizations.models import Organization
from app.reports.categories import add_default_categories


def slugify(value: str) -> str:
    ascii_value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.lower()).strip("-")
    return slug[:80] or "organizacao"


async def get_or_create_organization(session: AsyncSession, name: str) -> Organization:
    slug = slugify(name)
    organization = await session.scalar(select(Organization).where(Organization.slug == slug))
    if organization is None:
        organization = Organization(name=name.strip(), slug=slug)
        session.add(organization)
        await session.flush()
        await add_default_categories(session, organization.id)
    return organization


async def create_organization(session: AsyncSession, name: str) -> Organization:
    """Cria SEMPRE uma organização nova; o slug ganha sufixo aleatório se já existir."""
    base = slugify(name)[:72]
    slug = base
    while await session.scalar(select(Organization.id).where(Organization.slug == slug)):
        slug = f"{base}-{secrets.token_hex(3)}"
    organization = Organization(name=name.strip(), slug=slug)
    session.add(organization)
    await session.flush()
    await add_default_categories(session, organization.id)
    return organization

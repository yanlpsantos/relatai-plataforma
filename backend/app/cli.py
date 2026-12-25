"""Comandos administrativos.

python -m app.cli seed-dev        # organização + admin de desenvolvimento (só em development)
python -m app.cli create-admin --org "Minha Empresa" --email admin@empresa.com.br --name "Fulano"
python -m app.cli copilot-check   # testa a conexão com a IA do Copilot (gasta 1 pedido da cota)
"""

import argparse
import asyncio
import getpass
import os
import sys

from sqlalchemy import select

import app.db.all_models  # noqa: F401
from app.copilot.factory import build_provider
from app.copilot.provider import ChatMessage, ToolSpec
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import create_engine, create_session_factory
from app.db.tenancy import SYSTEM, scope_info
from app.organizations.service import get_or_create_organization
from app.permissions.catalog import SystemRole
from app.users.models import User, normalize_email
from app.users.service import create_user


async def _create_admin(org_name: str, email: str, full_name: str, password: str) -> bool:
    settings = get_settings()
    engine = create_engine(settings)
    try:
        async with create_session_factory(engine)(info=scope_info(SYSTEM)) as session:
            if await session.scalar(select(User.id).where(User.email == normalize_email(email))):
                return False
            organization = await get_or_create_organization(session, org_name)
            await create_user(
                session,
                organization=organization,
                email=email,
                full_name=full_name,
                password=password,
                role_keys=[SystemRole.ADMIN.value],
                email_verified=True,
            )
            await session.commit()
            return True
    finally:
        await engine.dispose()


def _seed_dev() -> int:
    settings = get_settings()
    if not settings.is_development:
        print("seed-dev só pode ser executado com RELATAI_ENV=development.", file=sys.stderr)
        return 2
    if settings.dev_admin_password is None:
        print("Defina RELATAI_DEV_ADMIN_PASSWORD (veja .env.example).", file=sys.stderr)
        return 2
    created = asyncio.run(
        _create_admin(
            settings.dev_org_name,
            settings.dev_admin_email,
            settings.dev_admin_name,
            settings.dev_admin_password.get_secret_value(),
        )
    )
    state = "criado" if created else "já existia"
    print(f"Admin de desenvolvimento {settings.dev_admin_email}: {state}.")
    return 0


def _create_admin_cmd(args: argparse.Namespace) -> int:
    password = os.environ.get("RELATAI_ADMIN_PASSWORD")
    if not password:
        password = getpass.getpass("Senha: ")
        if password != getpass.getpass("Confirme a senha: "):
            print("As senhas não conferem.", file=sys.stderr)
            return 1
    created = asyncio.run(_create_admin(args.org, args.email, args.name, password))
    if not created:
        print("Já existe um usuário com este e-mail.", file=sys.stderr)
        return 1
    print(f"Administrador {args.email} criado.")
    return 0


_CHECK_TOOL = ToolSpec(
    name="confirmar",
    description="Confirma que a conexão funciona.",
    parameters={
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
    },
)


def _copilot_check() -> int:
    """Um pedido só: confere a chave, o modelo e se a IA sabe chamar ferramentas (o Copilot
    depende disso). Não mostra a chave nem a resposta inteira."""
    provider = build_provider(get_settings())
    if provider is None:
        print(
            "Copilot desligado: defina RELATAI_AI_PROVIDER e RELATAI_AI_API_KEY no .env.",
            file=sys.stderr,
        )
        return 1
    print(f"Provedor: {provider.name} · modelo {provider.model}")
    result = asyncio.run(
        provider.generate(
            [ChatMessage.user("Teste de conexão.")],
            system="Chame a ferramenta confirmar com ok=true. Não escreva mais nada.",
            tools=[_CHECK_TOOL],
            max_output_tokens=200,
        )
    )
    tokens = f"{result.input_tokens or '?'} + {result.output_tokens or '?'} tokens"
    print(f"Respondeu em {result.latency_ms} ms ({tokens}).")
    if any(call.name == "confirmar" for call in result.tool_calls):
        print("Tudo certo: a IA respondeu e sabe usar as ferramentas do Copilot.")
        return 0
    print(
        "A IA respondeu, mas não usou a ferramenta: "
        "o Copilot pode não funcionar bem com este modelo."
    )
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="relatai")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed-dev", help="Cria organização e admin de desenvolvimento")
    admin = sub.add_parser("create-admin", help="Cria um administrador")
    admin.add_argument("--org", required=True, help="Nome da organização (criada se não existir)")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True, help="Nome completo")
    sub.add_parser("copilot-check", help="Testa a conexão com a IA do Copilot")

    args = parser.parse_args(argv)
    try:
        if args.command == "seed-dev":
            return _seed_dev()
        if args.command == "copilot-check":
            return _copilot_check()
        return _create_admin_cmd(args)
    except AppError as exc:
        print(exc.message, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

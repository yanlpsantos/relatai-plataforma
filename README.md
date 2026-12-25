<p align="center"><img src="frontend/public/brand/relatai-logo.svg" alt="RelatAI" height="44"></p>

Plataforma web para criar relatórios empresariais sobre bancos SQL, sem escrever SQL. A pessoa
monta o relatório arrastando campos ou descreve o que precisa ao Copilot; o resultado sai na tela,
em PDF ou em Excel.

![Editor do RelatAI com um relatório do banco fictício de RH](docs/images/editor.png)

<sub>Os dados da imagem são fictícios: vêm do banco de demonstração incluído no projeto.</sub>

## O que faz

- **Editor visual**: arrastar e soltar, grupos, totais, cálculos, filtros, perguntas ao rodar,
  gráficos, imagens e tabela dinâmica.
- **Cinco bancos**: PostgreSQL, SQL Server, Oracle, MySQL e MariaDB, com descoberta de tabelas,
  nomes amigáveis e ligações.
- **Copilot**: cria e altera relatórios em português. A IA propõe operações tipadas; o backend
  valida e a pessoa confirma. Ela não escreve SQL e não recebe registros do banco.
- **PDF e Excel** gerados no servidor, e **agendamentos** com envio por e-mail.
- **Várias organizações**: papéis e permissões, auditoria e isolamento no próprio PostgreSQL (RLS).

## Como rodar

Precisa de Docker com Compose v2 e `make`.

```bash
make up
```

Abra http://localhost:5173 e entre com o usuário de demonstração que está no `.env` (criado a
partir de `.env.example`). Para conectar o banco fictício de RH, use servidor `hr-demo-db`, porta
`5432`, banco `hr_demo`, usuário `relatai_reader` e a senha `HR_DEMO_READER_PASSWORD` do `.env`.

O Copilot é opcional. Para ligar, preencha `RELATAI_AI_PROVIDER` e `RELATAI_AI_API_KEY` no `.env`:
aceita o Google Gemini e qualquer servidor no formato da OpenAI, inclusive local. `make help` lista
os demais comandos.

## Arquitetura

```
Editor visual ─┐
               ├─► Definição do relatório ─► Validação ─► SQL parametrizado ─► Banco do cliente
Copilot (IA) ──┘      (JSON versionado)     (catálogo e      (por dialeto)     (só leitura)
                                             permissões)                             │
                                                               Tela · PDF · Excel ◄──┘
```

A definição do relatório é a única fonte da verdade: editor e IA produzem o mesmo documento, que
passa pela mesma validação. Nenhum dos dois envia SQL.

| Camada | Tecnologias |
|---|---|
| Frontend | React 19, TypeScript, Vite, Tailwind CSS 4, TanStack Query, Tiptap, dnd-kit |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic, Alembic, WeasyPrint, XlsxWriter |
| Dados | PostgreSQL 17 (interno, com RLS e fila de trabalhos) |
| Ambiente | Docker Compose, uv, Mailpit |

Detalhes: [arquitetura](docs/ARCHITECTURE.md) · [Copilot](docs/AI_ARCHITECTURE.md) ·
[conectores e consultas](docs/DATABASE_CONNECTORS.md) · [segurança](docs/SECURITY.md)

## Testes

```bash
make test   # pytest com PostgreSQL real e Vitest
make lint   # ruff, mypy (strict), eslint e tsc
make e2e    # Playwright, com o ambiente no ar (Node 22)
```

- O SQL gerado para cada banco é comparado com arquivos de referência, e o mesmo relatório é
  conferido nos bancos que estiverem ligados (`make demo-sqlserver`, `demo-oracle`, `demo-mysql`,
  `demo-mariadb`).
- Há testes de invasão (acesso entre organizações, permissões, SSRF, injeção de SQL e de fórmulas).
- `make copilot-eval` mede o Copilot com uma IA real sobre pedidos em português.

## Desenvolvimento com IA

O projeto foi desenvolvido com o [Claude Code](https://claude.com/claude-code): a IA escreveu
código sob direção humana, com requisitos, decisões de arquitetura e critérios de aceite definidos
antes de cada entrega. Tipos estritos, testes contra bancos reais e a avaliação do Copilot são o
que confere o resultado.

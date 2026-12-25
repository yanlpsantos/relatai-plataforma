# Arquitetura

## Ideia central

Toda alteração, feita pela pessoa ou pelo Copilot, é uma especificação estruturada
(`ReportDefinition`), validada pelo backend e compilada em SQL parametrizado.

```
Editor visual ──► documento ─┐
                             ├──► ReportDefinition (JSON versionado)
Copilot ──► operações tipadas┘            │
                                          ▼
                       Validação: estrutura, catálogo e permissões
                                          │
                                          ▼
                       Query Engine: SQLAlchemy Core → dialeto do banco
                                          │
                                          ▼
                       Conector: só leitura, tempo máximo, limite de linhas
                                          │
                                          ▼
                       Report Engine: grupos, totais, formatação pt-BR
                                          │
                              Tela  ·  PDF  ·  Excel
```

## Princípios

1. **O documento é a fonte da verdade.** Nem o frontend nem a IA produzem SQL ou HTML que o backend
   execute.
2. **O backend é a única fronteira de confiança.** A validação é a mesma para tela, API e Copilot.
3. **A IA tem os poderes de quem a usa, nunca mais.**
4. **Funciona sem IA.** O Copilot é opcional.
5. **Todo recurso pertence a uma organização**, na aplicação e no banco (RLS).

## Backend (`backend/app`)

Módulos por domínio, cada um com seus modelos, esquemas, serviço e rotas.

| Módulo | Responsabilidade |
|---|---|
| `auth`, `users`, `organizations`, `permissions` | Login, sessões, convites, papéis e permissões |
| `audit` | Registro de ações, só de inclusão |
| `datasources`, `connectors` | Conexões cifradas e um conector por banco |
| `catalog` | Descoberta de tabelas, nomes amigáveis, ligações e estudo da estrutura com IA |
| `query_engine` | Definição → `Select` → SQL do dialeto |
| `reports` | Definição, validação, versões, execução, PDF, Excel e gráficos |
| `copilot` | Contexto, provedor de IA, operações, conversas e propostas |
| `images` | Biblioteca de imagens da organização |
| `jobs`, `schedules`, `mail` | Fila em segundo plano, agendamentos e e-mails |

Regras de dependência: `copilot` usa `reports` e `catalog`, nunca `connectors`; `query_engine` usa
`catalog` e `connectors`; a exportação recebe o relatório montado e nunca vê SQL.

## Frontend (`frontend/src`)

`features/` segue os mesmos domínios. O editor desenha a folha a partir da `ReportDefinition`, e
cada ação devolve um documento novo, o que torna desfazer e refazer triviais. O estado do servidor
fica no TanStack Query; o token de acesso, só em memória.

## Definição do relatório

JSON com `schema_version` e duas metades:

- **`data`**: tabelas, ligações, campos, cálculos, filtros, ordem, grupos, totais e parâmetros.
- **`layout`**: cabeçalho, corpo e rodapé, em blocos de uma lista fechada (títulos, parágrafos,
  tabelas, fichas, gráficos, imagens).

Cálculos são uma árvore de funções fechada, nunca `eval` nem SQL livre. Cada gravação cria uma
versão imutável; restaurar cria outra. O modelo está em `app/reports/definition.py`, com um exemplo
completo em `tests/test_report_definition.py`.

## Decisões

| Decisão | Motivo |
|---|---|
| SQLAlchemy Core para os bancos dos clientes | Uma árvore de consulta para cinco dialetos, com parâmetros ligados |
| Drivers síncronos em pool de threads | Os cinco drivers são síncronos; o limite de concorrência é próprio |
| Fila de trabalhos no PostgreSQL (`SKIP LOCKED`) | Durável e na mesma transação de quem cria o trabalho, sem outro serviço |
| WeasyPrint para PDF | Cabeçalho, rodapé e numeração por CSS paginado, sem um navegador na imagem |
| JWT curto em memória e refresh token em cookie `httpOnly` | Nada de credencial no `localStorage`, com revogação imediata |
| `mssql-python` para SQL Server | Driver oficial; os demais testados falhavam em isolamento de erros ou em TLS |

## Repositório

```
backend/    API, robô de trabalhos, migrações e testes
frontend/   Aplicação React
e2e/        Testes de ponta a ponta (Playwright)
docker/     Inicialização dos bancos, interno e fictícios
docs/       Esta documentação
```

# Conectores e consultas

## Bancos

| | PostgreSQL | SQL Server | Oracle | MySQL e MariaDB |
|---|---|---|---|---|
| Driver | psycopg 3 | mssql-python | python-oracledb (thin) | PyMySQL |
| Sessão só de leitura | sim | depende da conta | sim | sim |

Cada conector (`app/connectors/<banco>.py`) define a configuração aceita, a conexão protegida e o
dialeto. Não se aceita connection string livre. O teste de conexão avisa quando o usuário consegue
escrever.

**Rede:** o DNS é resolvido uma vez, todos os IPs são validados e o driver conecta no IP validado.
Loopback, link-local, metadados de nuvem e o banco interno são bloqueados.

## Catálogo

- A descoberta lê só metadados: nomes, tipos, chaves e comentários.
- Redescobrir compara com o que já existe; o que sumiu fica marcado, e o que a pessoa editou é
  preservado.
- As ligações vêm do banco, são criadas à mão ou sugeridas pela IA, sempre com aprovação. São
  muitos-para-um e aceitam chave composta.
- Só entra em relatório o que está ligado no catálogo.

## Query Engine

`app/query_engine`: `plan.py` (definição e catálogo → plano), `compiler.py` (plano → `Select`),
`dialects.py` (diferenças por banco) e `execute.py` (execução na conexão protegida).

1. **Só as colunas usadas**, com os nomes citados pelo dialeto. Nunca `SELECT *`.
2. **Valores sempre como parâmetro**, inclusive em listas e em `LIKE`, com escape.
3. **Ligações por `LEFT OUTER JOIN`**: o registro sem o dado ligado continua no relatório.
4. **Cálculos por uma árvore de funções fechada**, com o mesmo resultado nos cinco bancos (divisão
   por zero dá vazio; meses e anos completos usam a mesma fórmula).
5. **Ordem igual em todos**: alfabética brasileira, vazios por último e a chave como desempate.
6. **Totais em consultas próprias**, sem o limite de linhas.
7. **Limite de linhas e tempo máximo** em toda execução.

O SQL de cada dialeto fica em `backend/tests/snapshots/query_engine`; qualquer mudança aparece no
diff.

## Bancos de demonstração

`hr-demo-db` sobe com o `make up`: 600 colaboradores sintéticos, com CPFs e CNPJs propositalmente
inválidos. Os demais sobem quando pedidos:

| Comando | Servidor · porta · banco |
|---|---|
| — | `hr-demo-db` · 5432 · `hr_demo` |
| `make demo-sqlserver` | `hr-demo-sqlserver` · 1433 · `hr_demo` |
| `make demo-oracle` | `hr-demo-oracle` · 1521 · `FREEPDB1` |
| `make demo-mysql` | `hr-demo-mysql` · 3306 · `hr_demo` |
| `make demo-mariadb` | `hr-demo-mariadb` · 3306 · `hr_demo` |

O usuário é `relatai_reader`, com a senha `HR_DEMO_READER_PASSWORD` do `.env`. SQL Server e Oracle
usam cerca de 2 GB de memória cada. `make demo-stop` para todos; `make demo-pesado` cria cerca de 2
milhões de lançamentos para testar relatórios demorados.

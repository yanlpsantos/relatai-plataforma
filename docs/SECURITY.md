# Segurança

## Fronteiras de confiança

O que vem do navegador, da IA e dos metadados do banco do cliente não é confiável. O backend valida
ao gravar e de novo ao executar.

## Ameaças e controles

| Ameaça | Controle |
|---|---|
| Injeção de SQL | Consultas montadas pelo SQLAlchemy Core, com parâmetros; identificadores só do catálogo |
| Acesso a dados de outra organização | Filtro na aplicação e Row-Level Security no PostgreSQL, com um papel sem posse das tabelas |
| Escrita no banco do cliente | Conta só de leitura recomendada, sessão só de leitura onde o banco permite e aviso quando a conta escreve |
| SSRF pela configuração de conexão | DNS resolvido uma vez, IPs validados, destinos internos bloqueados |
| Roubo de credenciais de conexão | Cifradas no banco; nunca voltam pela API nem vão para os logs |
| Força bruta e enumeração de contas | Argon2id, bloqueio por tentativas, limite por IP e respostas idênticas |
| Roubo de sessão | Token de acesso curto e só em memória; refresh token rotativo com detecção de reuso |
| Instruções maliciosas à IA | A IA só propõe operações tipadas, validadas com as permissões da pessoa |
| Vazamento de dados para a IA | Só metadados; nenhum registro é enviado |
| Fórmulas em arquivos Excel | Texto gravado sempre como texto |
| Consultas e arquivos pesados | Tempo máximo, limite de linhas e fila em segundo plano |

## Autenticação e sessões

- Senhas com Argon2id, de 12 a 128 caracteres.
- Refresh token em cookie `httpOnly` e `SameSite=Strict`; o banco guarda só o hash.
- Trocar ou redefinir a senha encerra as outras sessões na hora.
- Links de confirmação, convite e redefinição são de uso único, e o token vai no fragmento da URL,
  fora dos logs de servidor.

## Autorização

As permissões são definidas em código (`app/permissions/catalog.py`) e exigidas em cada rota.

| Papel | Pode |
|---|---|
| Administrador | Tudo |
| Desenvolvedor | Relatórios, SQL gerado, Copilot e ver fontes |
| Analista | Criar, editar e exportar relatórios, Copilot e ver fontes |
| Visualizador | Rodar e exportar relatórios |

Um campo desligado no catálogo não entra em nenhuma cláusula, nem em filtro ou cálculo. As ações
relevantes ficam na auditoria, que um gatilho no banco impede de alterar.

## Isolamento no banco

A aplicação usa o papel `relatai_app`, sem posse das tabelas. Cada transação informa a organização
atual, e as políticas de RLS filtram as linhas (`app/db/tenancy.py`).

## Produção

O backend se recusa a iniciar com segredo JWT fraco, chave de exemplo, cookie sem `Secure` ou
documentação da API aberta. As senhas do `.env.example` são só de demonstração.

## Verificação

`make security-check` procura dependências vulneráveis e roda os testes de invasão
(`tests/test_security_review.py`, `test_tenancy.py` e `test_security.py`).

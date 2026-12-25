# Copilot

A IA é um cliente da mesma especificação que o editor usa. Ela recebe o mínimo de contexto, responde
com operações tipadas, e o backend as valida como validaria uma edição manual da mesma pessoa.

```
Pedido em português
      │
      ▼
Contexto: resumo do relatório + parte relevante do catálogo
      │
      ▼
Provedor de IA ◄──► ferramentas de leitura do catálogo
      │
      ▼
Operações tipadas ──► validação ── erro ──► volta à IA para corrigir (até 3 vezes)
      │
      ▼
Proposta em linguagem simples ──► a pessoa aplica ou recusa
      │
      ▼
Versão nova do relatório, que pode ser desfeita
```

## O que a IA recebe

- Nomes, descrições e tipos das tabelas e dos campos ligados no catálogo.
- O resumo do relatório atual e o histórico da conversa.

## O que ela nunca recebe

- Registros do banco. Quando a resposta é um número, o backend calcula e mostra só na tela.
- Credenciais, endereços de servidor ou dados de outra organização.

## Operações

Uma lista fechada de modelos Pydantic (`app/copilot/operations.py`): campos, filtros, ordem, grupos,
totais, cálculos, página, blocos e gráficos. O JSON Schema de cada uma é entregue ao provedor como
ferramenta. Aplicar é uma função pura, `apply(definição, operação) → definição`, testável sem IA.

Operações, e não o documento inteiro, porque o resumo da mudança fica legível, custa menos tokens e
a IA não altera o que não foi pedido. Fórmulas são convertidas numa árvore de funções
(`formula.py`); nada é executado.

## Bancos com muitas tabelas

Enviar milhares de tabelas é caro e piora a resposta. `search.py` busca por nome amigável, nome
técnico, descrição e sinônimos de RH, com plural e acentos tratados. A IA pede o resto por
ferramentas de leitura.

Para bancos sem nomes amigáveis, `app/catalog/study.py` faz a IA sugerir nomes e ligações a partir
dos metadados. Nada entra no catálogo sem a aprovação de uma pessoa.

## Provedores

`AIProvider` isola o restante do código do formato de cada servidor. A implementação atende o Google
Gemini e servidores no formato da OpenAI (OpenAI, Ollama, vLLM), com um modelo de reserva opcional.
Os testes usam um provedor falso e nunca chamam a rede.

## Avaliação

`make copilot-eval` envia pedidos reais em português e confere o **sentido** do resultado: colunas,
grupos, totais e filtros testados contra valores de exemplo. Inclui pedidos que devem ser recusados,
como apagar dados, usar um campo bloqueado ou mudar as regras. As respostas certas são conferidas sem
IA nos testes comuns, para a régua não errar.

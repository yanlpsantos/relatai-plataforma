"""Busca no catálogo que aguenta banco grande: o pedido da pessoa e os nomes do banco
viram termos comparáveis.

- Sem acento e sem maiúsculas; plural vira singular (“cargos” = “cargo”, “lotações” =
  “lotação”, “filiais” = “filial”).
- Nomes técnicos são separados em palavras (`dt_admissao` → “dt admissao”, `NomePes` → “nome pes”).
- Sinônimos de RH: “funcionário” acha “Colaboradores”, “função” acha “Cargo”, “setor” acha
  “Local”, “holerite” acha “Eventos calculados”…
"""

import re
from collections.abc import Iterable

from app.catalog.naming import label_key

# Palavras que não ajudam a achar nada no catálogo.
_STOPWORDS_TEXT = (
    "a ao aos as com como da das de do dos e em entre for na nas no nos o os ou para pela "
    "pelas pelo pelos por que se sem so sua suas seu seus um uma uns umas me mostre mostrar "
    "quero queria coloque colocar inclua incluir adicione adicionar faca fazer monte montar "
    "crie criar gere gerar relatorio relatorios lista listagem tabela campo campos coluna "
    "colunas todos todas cada ja tambem mais menos isso esse essa este esta aqui ali depois "
    "antes favor ele ela eles elas dele dela deles delas onde quando qual quais quanto quantos "
    "ha tem ter traga trazer ver"
)
STOPWORDS = frozenset(_STOPWORDS_TEXT.split())

# Grupos de palavras que querem dizer a mesma coisa num relatório de RH (sem acento).
_SYNONYMS_TEXT = """
colaborador funcionario empregado trabalhador servidor
salario remuneracao vencimento ordenado
cargo funcao ocupacao
local setor departamento lotacao unidade area
demissao desligamento rescisao demitido desligado dispensa
admissao contratacao admitido contratado
afastamento licenca ausencia
situacao status
matricula cadastro registro
empresa companhia
filial estabelecimento
nascimento aniversario aniversariante
dependente filho
evento verba rubrica provento desconto
folha holerite contracheque pagamento
email mail
ferias descanso
escala jornada turno
cidade municipio
"""
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_SPLIT = re.compile(r"[^a-z0-9]+")


def stem(word: str) -> str:
    """Plural → singular, do jeito simples que basta para nomes de RH."""
    if len(word) <= 3:
        return word
    for ending, replacement in (("oes", "ao"), ("aes", "ao"), ("ais", "al"), ("eis", "el")):
        if word.endswith(ending):
            return word[: -len(ending)] + replacement
    if word.endswith(("res", "zes", "ses")) and len(word) > 4:
        return word[:-2]  # colaboradores → colaborador, meses → mes
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


SYNONYMS: dict[str, frozenset[str]] = {}
for _line in _SYNONYMS_TEXT.strip().splitlines():
    _group = frozenset(stem(word) for word in _line.split())
    for _word in _group:
        SYNONYMS[_word] = _group


def words(text: str) -> list[str]:
    """As palavras de um texto ou nome técnico, comparáveis (sem acento, singular)."""
    spaced = _CAMEL.sub(" ", text)
    return [stem(w) for w in _SPLIT.split(label_key(spaced)) if w]


def query_terms(text: str, limit: int = 12) -> list[frozenset[str]]:
    """Cada palavra útil do pedido, com os sinônimos dela."""
    seen: list[str] = []
    for word in words(text):
        if len(word) >= 3 and word not in STOPWORDS and word not in seen:
            seen.append(word)
    return [SYNONYMS.get(word, frozenset({word})) for word in seen[:limit]]


def _matches(term: frozenset[str], found: set[str]) -> bool:
    if term & found:
        return True
    # Começo de palavra (“admis” em “admissao”), só com pedaços de 4+ letras.
    return any(
        len(t) >= 4 and len(w) >= 4 and (w.startswith(t) or t.startswith(w))
        for t in term
        for w in found
    )


def score(terms: Iterable[frozenset[str]], text: str) -> int:
    """Quantos termos do pedido aparecem no texto."""
    found = set(words(text))
    return sum(1 for term in terms if _matches(term, found))

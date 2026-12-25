"""O que muda de um banco para outro na hora de montar a consulta.

Tudo aqui é SQL fixo nosso (palavras-chave e funções), nunca texto vindo do usuário. `name` é o
nome do dialeto SQLAlchemy: `postgresql`, `mssql`, `oracle` ou `mysql` (também MariaDB).
"""

from datetime import date
from typing import Any

from sqlalchemy import (
    Date,
    Integer,
    LargeBinary,
    String,
    and_,
    case,
    cast,
    extract,
    func,
    literal,
    literal_column,
    null,
    or_,
    type_coerce,
)
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.sql.compiler import SQLCompiler
from sqlalchemy.sql.elements import ColumnElement

# Caractere de escape do LIKE: "!" (a barra invertida é especial em strings do MySQL).
LIKE_ESCAPE = "!"


def like_pattern(name: str, text: str, *, prefix: bool, suffix: bool) -> str:
    """`%texto%` com os curingas do próprio texto tratados como letras comuns."""
    special = ["!", "%", "_"]
    if name == "mssql":
        special.append("[")  # no SQL Server, [abc] é um conjunto de caracteres no LIKE
    escaped = "".join(f"{LIKE_ESCAPE}{char}" if char in special else char for char in text)
    return f"{'%' if prefix else ''}{escaped}{'%' if suffix else ''}"


def empty_string_is_null(name: str) -> bool:
    """No Oracle, texto vazio é NULL: não há o que comparar com ''."""
    return name == "oracle"


def today(name: str) -> ColumnElement[Any]:
    if name == "mssql":
        return cast(func.getdate(), Date)
    if name == "oracle":
        # CURRENT_DATE do Oracle traz a hora; TRUNC tira.
        return literal_column("TRUNC(SYSDATE)", Date)
    return func.current_date(type_=Date)


def as_date(name: str, value: ColumnElement[Any]) -> ColumnElement[Any]:
    """Só a data (sem a hora)."""
    if name == "oracle":
        return func.trunc(value, type_=Date)
    if name == "mysql":
        return func.date(value, type_=Date)
    return cast(value, Date)


def days_between(
    name: str, start: ColumnElement[Any], end: ColumnElement[Any]
) -> ColumnElement[Any]:
    """Dias de `start` até `end` (negativo se `end` for antes)."""
    if name == "mssql":
        return func.datediff(literal_column("day"), start, end, type_=Integer)
    if name == "mysql":
        return func.datediff(end, start, type_=Integer)
    return cast(as_date(name, end) - as_date(name, start), Integer)


def months_between(start: ColumnElement[Any], end: ColumnElement[Any]) -> ColumnElement[Any]:
    """Meses completos de `start` até `end`, igual em todos os bancos.

    Conta pelos componentes da data (ano, mês, dia): de 31/01 a 28/02 ainda não fecha um mês.
    As funções prontas de cada banco discordam justamente nesses casos.
    """
    one = literal_column("1", Integer)
    zero = literal_column("0", Integer)
    raw = (extract("year", end) - extract("year", start)) * literal_column("12", Integer) + (
        extract("month", end) - extract("month", start)
    )
    day_start, day_end = extract("day", start), extract("day", end)
    months = case(
        (end >= start, raw - case((day_end < day_start, one), else_=zero)),
        else_=raw + case((day_end > day_start, one), else_=zero),
    )
    return cast(months, Integer)


def years_between(start: ColumnElement[Any], end: ColumnElement[Any]) -> ColumnElement[Any]:
    """Anos completos de `start` até `end` (como a idade: só conta depois do aniversário)."""
    one = literal_column("1", Integer)
    zero = literal_column("0", Integer)
    years = extract("year", end) - extract("year", start)
    month_start, month_end = extract("month", start), extract("month", end)
    day_start, day_end = extract("day", start), extract("day", end)
    before_anniversary = or_(
        month_end < month_start, and_(month_end == month_start, day_end < day_start)
    )
    after_anniversary = or_(
        month_end > month_start, and_(month_end == month_start, day_end > day_start)
    )
    whole = case(
        (end >= start, years - case((before_anniversary, one), else_=zero)),
        else_=years + case((after_anniversary, one), else_=zero),
    )
    return cast(whole, Integer)


def add_years(
    name: str, start: ColumnElement[Any], years: ColumnElement[Any]
) -> ColumnElement[Any]:
    """A data `years` anos depois (ou antes, se negativo) — ex.: o aniversário de admissão.

    Em todos os bancos, 29/02 num ano sem 29/02 vira 28/02, e o resto do dia fica igual. (O
    ADD_MONTHS do Oracle levaria 28/02 a 29/02 num ano bissexto: o ajuste desfaz isso.)
    """
    day = as_date(name, start)
    if name == "postgresql":
        return cast(day + func.make_interval(years), Date)
    if name == "mssql":
        return cast(func.dateadd(literal_column("year"), years, day), Date)
    if name == "oracle":
        moved = func.add_months(day, years * literal_column("12", Integer), type_=Date)
        extra = func.greatest(extract("day", moved) - extract("day", day), literal_column("0"))
        return moved - extra
    # MySQL e MariaDB
    return cast(func.timestampadd(literal_column("YEAR"), years, day), Date)


def add_months(
    name: str, start: ColumnElement[Any], months: ColumnElement[Any]
) -> ColumnElement[Any]:
    """A data `months` meses depois (ou antes). Mês mais curto: vai para o último dia dele (31/01
    + 1 mês = 28/02), igual em todos os bancos (o ADD_MONTHS do Oracle levaria 28/02 a 31/03)."""
    day = as_date(name, start)
    if name == "postgresql":
        return cast(day + func.make_interval(0, months), Date)
    if name == "mssql":
        return cast(func.dateadd(literal_column("month"), months, day), Date)
    if name == "oracle":
        moved = func.add_months(day, months, type_=Date)
        extra = func.greatest(extract("day", moved) - extract("day", day), literal_column("0"))
        return moved - extra
    return cast(func.timestampadd(literal_column("MONTH"), months, day), Date)


def next_anniversary(name: str, start: ColumnElement[Any]) -> ColumnElement[Any]:
    """O próximo aniversário da data (hoje, se for hoje): nascimento, admissão…

    29/02 vira 28/02 nos anos sem 29/02 (como em `add_years`)."""
    now = today(name)
    passed = or_(
        extract("month", start) < extract("month", now),
        and_(
            extract("month", start) == extract("month", now),
            extract("day", start) < extract("day", now),
        ),
    )
    years = extract("year", now) - extract("year", start)
    one, zero = literal_column("1", Integer), literal_column("0", Integer)
    return add_years(name, start, cast(years + case((passed, one), else_=zero), Integer))


def number_text(value: ColumnElement[Any]) -> ColumnElement[Any]:
    """Um número inteiro como texto (“15”), igual em todos os bancos."""
    return cast(value, String(20))


# Do texto montado com marcadores até as palavras (ver `interval_text`). Só símbolos e números
# nos padrões: o REPLACE do SQL Server segue a ordenação (sem diferença de maiúsculas e acentos).
_INTERVAL_STEPS = (
    # Partes zeradas somem, ajustando o separador (“,” vira “ e ” = “+”).
    ("+0&|", "|"),
    ("#,0$+", "#+"),
    ("#+0$|", "#|"),
    ("|0#,", "|"),
    ("|0#+", "|"),
    ("|0#|", "|"),
    # Singular.
    ("|1#", "|1 ano"),
    ("|1$", "|1 mês"),
    (",1$", ",1 mês"),
    ("+1$", "+1 mês"),
    ("|1&", "|1 dia"),
    ("+1&", "+1 dia"),
    # Plural.
    ("#", " anos"),
    ("$", " meses"),
    ("&", " dias"),
    # Separadores.
    (",", ", "),
    ("+", " e "),
    ("|", ""),
)


def interval_text(
    name: str, start: ColumnElement[Any], end: ColumnElement[Any]
) -> ColumnElement[Any]:
    """O tempo de `start` até `end` por extenso: “1 ano, 2 meses e 3 dias”, “8 meses e 15 dias”,
    “1 dia” (as partes zeradas somem; tudo zero = “0 dias”). `end` antes de `start`: vazio.

    Anos e meses completos (como `years_between` e `months_between`); os dias, do que sobra.
    Para o SQL não repetir a conta dezenas de vezes (cada CASE repetiria tudo), monta de uma vez
    “|anos#,meses$+dias&|” e acerta zeros, plural e separadores com REPLACE.
    """
    months_total = months_between(start, end)
    twelve = literal_column("12", Integer)
    years = cast(func.floor(months_total / twelve), Integer)
    days = days_between(name, add_months(name, start, months_total), end)
    no_days = case((days == literal_column("0", Integer), literal("+")), else_=literal(","))

    def text(value: Any) -> ColumnElement[Any]:
        return type_coerce(value, String())

    marked = (
        text(literal("|"))
        + number_text(years)
        + text(literal("#"))
        + text(no_days)
        + number_text(months_total % twelve)
        + text(literal("$+"))
        + number_text(days)
        + text(literal("&|"))
    )
    words: ColumnElement[Any] = marked
    for old, new in _INTERVAL_STEPS:
        words = func.replace(words, literal(old), literal(new), type_=String())
    return type_coerce(
        case(
            (or_(start.is_(None), end.is_(None), end < start), null()),
            else_=func.coalesce(func.nullif(words, literal("")), literal("0 dias")),
        ),
        String(),
    )


def is_empty(name: str, value: ColumnElement[Any], kind: str | None) -> ColumnElement[bool]:
    """Sem valor: NULL e, num texto, também o texto vazio (no Oracle, '' já é NULL)."""
    if kind == "text" and not empty_string_is_null(name):
        return or_(value.is_(None), value == literal_column("''"))
    return value.is_(None)


def left(name: str, text: ColumnElement[Any], count: ColumnElement[Any]) -> ColumnElement[Any]:
    """As primeiras `count` letras."""
    if name == "oracle":
        return func.substr(text, literal_column("1", Integer), count, type_=String())
    return func.left(text, count, type_=String())


def right(name: str, text: ColumnElement[Any], count: ColumnElement[Any]) -> ColumnElement[Any]:
    """As últimas `count` letras (o texto todo, se for menor)."""
    if name == "oracle":
        # SUBSTR com posição negativa maior que o texto dá NULL: aí vale o texto todo.
        return case(
            (func.length(text) <= count, text),
            else_=func.substr(text, -count, type_=String()),
        )
    return func.right(text, count, type_=String())


def length(name: str, text: ColumnElement[Any]) -> ColumnElement[Any]:
    """Quantidade de letras (vazio: 0)."""
    if name == "mssql":
        # LEN ignora os espaços do fim; DATALENGTH conta bytes. Com um caractere no fim e -1, conta
        # certo em qualquer texto.
        counted = func.len(text + literal_column("'x'")) - literal_column("1", Integer)
    elif name == "mysql":
        counted = func.char_length(text)
    else:
        counted = func.length(text)
    return func.coalesce(counted, literal_column("0", Integer), type_=Integer())


def trim(name: str, value: ColumnElement[Any]) -> ColumnElement[Any]:
    if name == "mssql":
        return func.ltrim(func.rtrim(value))  # TRIM só existe a partir do SQL Server 2017
    return func.trim(value)


def add_days(name: str, start: ColumnElement[Any], days: ColumnElement[Any]) -> ColumnElement[Any]:
    """A data `days` dias depois (ou antes, se negativo)."""
    day = as_date(name, start)
    if name == "postgresql":
        return cast(day + days, Date)
    if name == "mssql":
        return cast(func.dateadd(literal_column("day"), days, day), Date)
    if name == "oracle":
        return day + days
    return cast(func.timestampadd(literal_column("DAY"), days, day), Date)


_WEEKDAYS = ("Segunda-feira", "Terça-feira", "Quarta-feira", "Quinta-feira", "Sexta-feira")
WEEKDAYS = (*_WEEKDAYS, "Sábado", "Domingo")
MONTHS = (
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)


def _text(value: Any) -> ColumnElement[Any]:
    return type_coerce(value, String())


def weekday_name(name: str, day: ColumnElement[Any]) -> ColumnElement[Any]:
    """“Segunda-feira”… “Domingo”. Conta os dias desde uma segunda-feira (01/01/2001): o número
    do dia da semana de cada banco depende de configuração (DATEFIRST, NLS_TERRITORY)."""
    monday = literal(date(2001, 1, 1), Date())
    seven = literal_column("7", Integer)
    index = ((days_between(name, monday, day) % seven) + seven) % seven
    return _text(case({i: literal(text) for i, text in enumerate(WEEKDAYS)}, value=index))


def _month_names(day: ColumnElement[Any], names: tuple[str, ...]) -> ColumnElement[Any]:
    month = cast(extract("month", day), Integer)
    return _text(case({i + 1: literal(text) for i, text in enumerate(names)}, value=month))


def month_name(name: str, day: ColumnElement[Any]) -> ColumnElement[Any]:
    """“Janeiro”… “Dezembro”."""
    return _month_names(day, MONTHS)


def format_date(name: str, day: ColumnElement[Any], pattern: str) -> ColumnElement[Any]:
    """A data escrita num dos `DATE_PATTERNS`: “15/03”, “03/2020”, “15/03/2020”, “março de
    2020”, “5 de março”, “5 de março de 2020”."""

    def number(part: str) -> ColumnElement[Any]:
        return number_text(cast(extract(part, day), Integer))

    def padded(part: str) -> ColumnElement[Any]:
        return right(name, _text(literal("0")) + number(part), literal_column("2", Integer))

    slash, of = _text(literal("/")), _text(literal(" de "))
    month = _month_names(day, tuple(m.lower() for m in MONTHS))
    written = {
        "dd/mm": lambda: padded("day") + slash + padded("month"),
        "mm/aaaa": lambda: padded("month") + slash + number("year"),
        "dd/mm/aaaa": lambda: padded("day") + slash + padded("month") + slash + number("year"),
        "mês de aaaa": lambda: month + of + number("year"),
        "dd de mês": lambda: number("day") + of + month,
        "dd de mês de aaaa": lambda: number("day") + of + month + of + number("year"),
        "aaaa-mm": lambda: number("year") + _text(literal("-")) + padded("month"),
    }[pattern]()
    return _text(case((day.is_(None), null()), else_=written))


def _position(name: str, text: ColumnElement[Any], part: ColumnElement[Any]) -> ColumnElement[Any]:
    """Onde `part` começa em `text` (1 = primeira letra; 0 = não tem)."""
    if name == "postgresql":
        return func.strpos(text, part, type_=Integer())
    if name == "mssql":
        return func.charindex(part, text, type_=Integer())
    if name == "oracle":
        return func.instr(text, part, type_=Integer())
    return func.locate(part, text, type_=Integer())


def _rest(name: str, text: ColumnElement[Any], start: ColumnElement[Any]) -> ColumnElement[Any]:
    """De `start` até o fim."""
    if name == "mssql":
        return func.substring(text, start, length(name, text), type_=String())
    return func.substr(text, start, type_=String())


def _blank_is_empty(value: ColumnElement[Any]) -> ColumnElement[Any]:
    """Texto vazio vira vazio (NULL), como no Oracle: o mesmo resultado em todos os bancos."""
    return func.nullif(value, literal(""), type_=String())


def text_before(
    name: str, text: ColumnElement[Any], part: ColumnElement[Any]
) -> ColumnElement[Any]:
    """O que vem antes de `part` (o texto todo, se não tiver)."""
    found = _position(name, text, part)
    one = literal_column("1", Integer)
    before = case((found > literal_column("0", Integer), left(name, text, found - one)), else_=text)
    return _blank_is_empty(_text(before))


def text_after(name: str, text: ColumnElement[Any], part: ColumnElement[Any]) -> ColumnElement[Any]:
    """O que vem depois de `part` (vazio, se não tiver) — ex.: o domínio depois do @."""
    found = _position(name, text, part)
    after = case(
        (found > literal_column("0", Integer), _rest(name, text, found + length(name, part))),
        else_=null(),
    )
    return _blank_is_empty(_text(after))


def first_word(name: str, text: ColumnElement[Any]) -> ColumnElement[Any]:
    """A primeira palavra (ex.: o primeiro nome)."""
    return text_before(name, trim(name, text), _text(literal(" ")))


def last_word(name: str, text: ColumnElement[Any]) -> ColumnElement[Any]:
    """A última palavra (ex.: o último sobrenome)."""
    clean = trim(name, text)
    space = _text(literal(" "))
    if name == "postgresql":
        word = func.reverse(func.split_part(func.reverse(clean), space, 1))
    elif name == "mssql":
        found = func.charindex(space, func.reverse(clean) + space, type_=Integer())
        word = func.right(clean, found - literal_column("1", Integer))
    elif name == "oracle":
        word = func.substr(clean, func.instr(clean, space, -1) + literal_column("1", Integer))
    else:
        word = func.substring_index(clean, space, -1)
    return _blank_is_empty(_text(word))


_ACCENTS = {
    "a": "áàâãä",
    "A": "ÁÀÂÃÄ",
    "e": "éèêë",
    "E": "ÉÈÊË",
    "i": "íìîï",
    "I": "ÍÌÎÏ",
    "o": "óòôõö",
    "O": "ÓÒÔÕÖ",
    "u": "úùûü",
    "U": "ÚÙÛÜ",
    "c": "ç",
    "C": "Ç",
    "n": "ñ",
    "N": "Ñ",
}


def remove_accents(name: str, text: ColumnElement[Any]) -> ColumnElement[Any]:
    """“João Conceição” → “Joao Conceicao” (maiúsculas e minúsculas como estavam)."""
    accented = "".join(_ACCENTS.values())
    plain = "".join(base * len(chars) for base, chars in _ACCENTS.items())
    if name in {"postgresql", "oracle"}:
        return _text(func.translate(text, literal(accented), literal(plain)))
    # SQL Server (TRANSLATE só a partir do 2017) e MySQL: um REPLACE por letra. No SQL Server, com
    # a ordenação binária: senão “á” acharia também “Á” e “a”.
    result = text.collate("Latin1_General_100_BIN2") if name == "mssql" else text
    for old, new in zip(accented, plain, strict=True):
        result = func.replace(result, literal(old), literal(new), type_=String())
    return _text(result)


def replace(
    name: str, text: ColumnElement[Any], old: ColumnElement[Any], new: ColumnElement[Any]
) -> ColumnElement[Any]:
    """Troca um pedaço do texto por outro (no SQL Server, sem diferença de maiúsculas)."""
    return _text(func.replace(text, old, func.coalesce(new, literal("")), type_=String()))


# --- Ordem alfabética brasileira ------------------------------------------------------------------

# PostgreSQL: a ordem do Unicode (ICU), que para o português é a do dicionário. Vem em todo
# PostgreSQL 10+ compilado com ICU (o padrão desde o 16; também RDS, Azure e Cloud SQL).
POSTGRES_COLLATION = "und-x-icu"
# SQL Server: ignora maiúsculas; acentos logo depois da letra sem acento (e, é, f).
MSSQL_COLLATION = "Latin1_General_100_CI_AS"
MSSQL_EXACT = "Latin1_General_100_BIN2"
# Oracle: a ordem multilíngue (ISO 14651) ignorando maiúsculas.
ORACLE_SORT = "'NLS_SORT=GENERIC_M_CI'"


class _MysqlAlphabetical(ColumnElement[Any]):
    """MySQL/MariaDB: o texto em utf8mb4 com a ordem Unicode (vale para qualquer charset da
    coluna, até latin1)."""

    inherit_cache = True

    def __init__(self, expr: ColumnElement[Any]) -> None:
        self.expr = expr
        self.type = String()


@compiles(_MysqlAlphabetical)
def _mysql_alphabetical(element: _MysqlAlphabetical, compiler: SQLCompiler, **kw: Any) -> str:
    inner = compiler.process(element.expr, **kw)
    return f"CONVERT({inner} USING utf8mb4) COLLATE utf8mb4_unicode_ci"


def alphabetical(name: str, expr: ColumnElement[Any]) -> list[ColumnElement[Any]]:
    """Chaves de ordem de um texto em ordem alfabética brasileira, igual em todos os bancos:
    maiúsculas e minúsculas juntas, “Álvaro” perto de “Alvo” (não depois de “Zélia”), “Analista
    de Logística” antes de “Analista Financeiro”. Quando o banco acha dois textos iguais nessa
    ordem (ANA e Ana), a segunda chave, exata, mantém cada um junto — os grupos não se partem."""
    if name == "postgresql":
        return [expr.collate(POSTGRES_COLLATION)]  # o ICU já desempata pelo texto exato
    if name == "mssql":
        return [expr.collate(MSSQL_COLLATION), expr.collate(MSSQL_EXACT)]
    if name == "oracle":
        return [func.nlssort(expr, literal_column(ORACLE_SORT)), expr]
    if name == "mysql":
        return [_MysqlAlphabetical(expr), cast(expr, LargeBinary)]
    return [expr]

"""Fórmulas dos cálculos: texto simples → a expressão fechada do relatório (e de volta, em
português).

Quem escreve é a IA ou a pessoa (a “fórmula livre” do editor usa a mesma linguagem; a tela tem uma
cópia deste leitor em `frontend/src/features/editor/formula.ts`). Exemplos:

    years_between(admissao, today())
    tempo_entre(hoje(); proximo_aniversario([Data de nascimento]))   → “8 meses e 15 dias”
    se([Salário] > 5000; "Alto"; "Normal")
    [Salário] * 12 + coalesce([Bônus]; 0)

- **Campos**: entre colchetes (``[Data de admissão]``) ou um nome solto (``admissao``); quem chama
  resolve o nome.
- **Funções**: as da lista, em inglês ou em português (``se``, ``hoje``, ``ano``, ``anos_entre``…).
- Números, textos entre aspas, datas ``'AAAA-MM-DD'``, ``+ - * /``, parênteses, comparações
  (``= <> != > < >= <=``) e ``e``/``ou``/``não`` (ou ``and``/``or``/``not``).
- Argumentos separados por ``,`` ou ``;``. Com ``;`` (como no Excel), a vírgula também serve de
  decimal: ``1,5``.

Nada é executado: o resultado passa pela mesma validação de uma edição manual.
"""

import re
import unicodedata
from collections.abc import Callable
from typing import Any

from app.reports.definition import DATE_PATTERNS, MAX_EXPRESSION_DEPTH

Expr = dict[str, Any]

FUNCTIONS: dict[str, tuple[int, int]] = {
    "today": (0, 0),
    "year": (1, 1),
    "month": (1, 1),
    "day": (1, 1),
    "add_years": (2, 2),
    "add_months": (2, 2),
    "next_anniversary": (1, 1),
    "interval_text": (2, 2),
    "add_days": (2, 2),
    "weekday_name": (1, 1),
    "month_name": (1, 1),
    "format_date": (2, 2),
    "years_between": (2, 2),
    "months_between": (2, 2),
    "days_between": (2, 2),
    "round": (2, 2),
    "coalesce": (2, 10),
    "concat": (2, 10),
    "upper": (1, 1),
    "lower": (1, 1),
    "trim": (1, 1),
    "if": (3, 3),
    "is_empty": (1, 1),
    "abs": (1, 1),
    "left": (2, 2),
    "right": (2, 2),
    "length": (1, 1),
    "first_word": (1, 1),
    "last_word": (1, 1),
    "text_before": (2, 2),
    "text_after": (2, 2),
    "remove_accents": (1, 1),
    "replace": (3, 3),
}
# Os nomes em português (sem acento) de cada função.
ALIASES: dict[str, str] = {
    "hoje": "today",
    "ano": "year",
    "mes": "month",
    "dia": "day",
    "somar_anos": "add_years",
    "somar_meses": "add_months",
    "proximo_aniversario": "next_anniversary",
    "tempo_entre": "interval_text",
    "somar_dias": "add_days",
    "dia_semana": "weekday_name",
    "dia_da_semana": "weekday_name",
    "nome_mes": "month_name",
    "nome_do_mes": "month_name",
    "formatar_data": "format_date",
    "primeira_palavra": "first_word",
    "ultima_palavra": "last_word",
    "antes_de": "text_before",
    "depois_de": "text_after",
    "sem_acentos": "remove_accents",
    "substituir": "replace",
    "anos_entre": "years_between",
    "meses_entre": "months_between",
    "dias_entre": "days_between",
    "arredondar": "round",
    "primeiro_preenchido": "coalesce",
    "juntar": "concat",
    "maiusculas": "upper",
    "minusculas": "lower",
    "aparar": "trim",
    "se": "if",
    "vazio": "is_empty",
    "absoluto": "abs",
    "esquerda": "left",
    "direita": "right",
    "tamanho": "length",
}
OPERATORS = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide"}
COMPARISONS = {"=": "eq", "<>": "ne", "!=": "ne", ">": "gt", "<": "lt", ">=": "ge", "<=": "le"}
LOGIC = {"e": "and", "and": "and", "ou": "or", "or": "or", "nao": "not", "not": "not"}
MAX_LENGTH = 1000

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<number>\d+(?:[.,]\d+)?)
      | (?P<string>'[^']*'|"[^"]*"|“[^”]*”)
      | (?P<field>\[[^\]]*\])
      | (?P<name>[^\W\d]\w*)
      | (?P<op>>=|<=|<>|!=|[-+*/(),;=<>])
    )""",
    re.VERBOSE,
)


class FormulaError(ValueError):
    """Fórmula que não dá para ler; a mensagem volta para quem escreveu corrigir."""


def _plain(word: str) -> str:
    """Minúsculas e sem acento (“Mês” → “mes”)."""
    decomposed = unicodedata.normalize("NFD", word.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _tokens(text: str) -> list[tuple[str, str]]:
    # Com “;” separando argumentos (fora dos textos), a vírgula de “1,5” é decimal.
    outside = re.sub(r"'[^']*'|\"[^\"]*\"|“[^”]*”|\[[^\]]*\]", "", text)
    comma_decimal = ";" in outside
    tokens: list[tuple[str, str]] = []
    position = 0
    text = text.rstrip()
    while position < len(text):
        found = _TOKEN.match(text, position)
        if found is None or found.end() == position:
            raise FormulaError(f"Não entendi a fórmula a partir de “{text[position:][:20]}”.")
        kind = found.lastgroup or ""
        value = found.group(kind)
        if kind == "number" and "," in value and not comma_decimal:
            # “1,5” com vírgula separando argumentos: são dois números.
            whole, _, rest = value.partition(",")
            tokens += [("number", whole), ("op", ","), ("number", rest)]
        else:
            tokens.append((kind, value))
        position = found.end()
    return tokens


class _Parser:
    def __init__(self, text: str, field: Callable[[str], Expr]) -> None:
        self.tokens = _tokens(text)
        self.index = 0
        self.field = field

    def peek(self) -> tuple[str, str] | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def word(self) -> str | None:
        """A palavra de lógica que vem agora (“e”, “ou”, “não”), se houver."""
        token = self.peek()
        if token is None or token[0] != "name":
            return None
        following = self.tokens[self.index + 1] if self.index + 1 < len(self.tokens) else None
        if following is not None and following[1] == "(" and _plain(token[1]) not in {"nao", "not"}:
            return None  # é uma função
        return LOGIC.get(_plain(token[1]))

    def take(self, value: str | None = None) -> tuple[str, str]:
        token = self.peek()
        if token is None:
            raise FormulaError("A fórmula terminou antes da hora (falta fechar algo?).")
        if value is not None and token[1] != value:
            raise FormulaError(f"Esperava “{value}” e veio “{token[1]}”.")
        self.index += 1
        return token

    def parse(self) -> Expr:
        expr = self.logic_or(0)
        if (token := self.peek()) is not None:
            raise FormulaError(f"Sobrou “{token[1]}” no fim da fórmula.")
        return expr

    def _depth(self, depth: int) -> int:
        if depth > MAX_EXPRESSION_DEPTH:
            raise FormulaError(
                f"A fórmula tem níveis demais (máximo {MAX_EXPRESSION_DEPTH}); simplifique."
            )
        return depth + 1

    def logic_or(self, depth: int) -> Expr:
        items = [self.logic_and(depth)]
        while self.word() == "or":
            self.take()
            items.append(self.logic_and(depth))
        return items[0] if len(items) == 1 else {"fn": "or", "args": items}

    def logic_and(self, depth: int) -> Expr:
        items = [self.logic_not(depth)]
        while self.word() == "and":
            self.take()
            items.append(self.logic_not(depth))
        return items[0] if len(items) == 1 else {"fn": "and", "args": items}

    def logic_not(self, depth: int) -> Expr:
        if self.word() == "not":
            self.take()
            return {"fn": "not", "args": [self.logic_not(self._depth(depth))]}
        return self.comparison(depth)

    def comparison(self, depth: int) -> Expr:
        left = self.sum(depth)
        if (token := self.peek()) is not None and token[1] in COMPARISONS:
            self.take()
            right = self.sum(depth)
            return {"fn": COMPARISONS[token[1]], "args": [left, right]}
        return left

    def sum(self, depth: int) -> Expr:
        left = self.product(depth)
        while (token := self.peek()) is not None and token[1] in {"+", "-"}:
            self.take()
            right = self.product(depth)
            left = {"fn": OPERATORS[token[1]], "args": [left, right]}
        return left

    def product(self, depth: int) -> Expr:
        left = self.unary(depth)
        while (token := self.peek()) is not None and token[1] in {"*", "/"}:
            self.take()
            right = self.unary(depth)
            left = {"fn": OPERATORS[token[1]], "args": [left, right]}
        return left

    def unary(self, depth: int) -> Expr:
        token = self.peek()
        if token is not None and token[1] == "-":
            self.take()
            inner = self.unary(depth)
            value = inner.get("value")
            if isinstance(value, int | float) and not isinstance(value, bool):
                return {"value": -value}
            return {"fn": "subtract", "args": [{"value": 0}, inner]}
        return self.primary(depth)

    def primary(self, depth: int) -> Expr:
        kind, text = self.take()
        if kind == "number":
            number = text.replace(",", ".")
            return {"value": float(number) if "." in number else int(number)}
        if kind == "string":
            return {"value": text[1:-1]}
        if kind == "field":
            name = text[1:-1].strip()
            if not name:
                raise FormulaError("Há um campo vazio “[]” na fórmula.")
            return self.field(name)
        if text == "(":
            inner = self.logic_or(self._depth(depth))
            self.take(")")
            return inner
        if kind != "name":
            raise FormulaError(f"Não esperava “{text}” aqui.")
        following = self.peek()
        if following is None or following[1] != "(":
            plain = _plain(text)
            if plain in {"verdadeiro", "true"}:
                return {"value": True}
            if plain in {"falso", "false"}:
                return {"value": False}
            return self.field(text)
        name = ALIASES.get(_plain(text), _plain(text))
        if name not in FUNCTIONS:
            known = ", ".join(sorted(ALIASES))
            raise FormulaError(f"“{text}” não é uma função conhecida. Funções: {known}.")
        self.take("(")
        args: list[Expr] = []
        if (token := self.peek()) is not None and token[1] != ")":
            args.append(self.logic_or(self._depth(depth)))
            while (token := self.peek()) is not None and token[1] in {",", ";"}:
                self.take()
                args.append(self.logic_or(self._depth(depth)))
        self.take(")")
        low, high = FUNCTIONS[name]
        if not low <= len(args) <= high:
            expected = str(low) if low == high else f"de {low} a {high}"
            raise FormulaError(f"{text} recebe {expected} argumento(s); veio {len(args)}.")
        if name == "format_date" and isinstance(args[1].get("value"), str):
            # “mes de aaaa”, “MM/AAAA”: o jeito oficial de escrever (com acento, minúsculas).
            wanted = _plain(args[1]["value"])
            args[1] = {
                "value": next((p for p in DATE_PATTERNS if _plain(p) == wanted), args[1]["value"])
            }
        return {"fn": name, "args": args} if args else {"fn": name}


def parse_formula(text: str, field: Callable[[str], Expr]) -> Expr:
    """A fórmula como expressão do relatório. `field(nome)` resolve um campo pelo nome."""
    text = text.strip()
    if not text:
        raise FormulaError("A fórmula está vazia.")
    if len(text) > MAX_LENGTH:
        raise FormulaError(f"A fórmula pode ter no máximo {MAX_LENGTH} caracteres.")
    return _Parser(text, field).parse()


# --- A conta em português (a mesma do editor, `explainExpr`) -------------------------------------

_INFIX = {"add": "+", "subtract": "−", "multiply": "×", "divide": "÷"}
_COMPARE = {"eq": "=", "ne": "≠", "gt": ">", "lt": "<", "ge": "≥", "le": "≤"}
_BETWEEN = {
    "years_between": "anos completos",
    "months_between": "meses completos",
    "days_between": "dias",
}
_PART_OF = {"year": "ano", "month": "mês", "day": "dia"}
_GROUPED = {
    *_INFIX,
    *_COMPARE,
    *("add_years", "add_months", "add_days", "coalesce", "round", "and", "or", "if", "is_empty"),
}


def explain(expr: Expr, name: Callable[[dict[str, Any]], str]) -> str:
    """A conta em português — ex.: “Data de admissão + (ano de hoje − ano de Data de admissão)
    anos”; “se Salário > 5.000, então “Alto”; senão “Normal””. `name(ref)` dá o nome de um campo."""

    def inner(item: Expr) -> str:
        return f"({text(item)})" if item.get("fn") in _GROUPED else text(item)

    def number(value: float) -> str:
        shown = (
            f"{value:,.6f}".rstrip("0").rstrip(".") if isinstance(value, float) else f"{value:,}"
        )
        return shown.replace(",", "_").replace(".", ",").replace("_", ".")

    def text(item: Expr) -> str:
        if "field" in item:
            return name(item["field"])
        if "param" in item:
            return f"resposta de “{item['param']}”"
        if "value" in item:
            value = item["value"]
            if isinstance(value, bool):
                return "Sim" if value else "Não"
            if isinstance(value, int | float):
                return number(value)
            found = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(value))
            return f"{found[3]}/{found[2]}/{found[1]}" if found else f"“{value}”"
        fn, args = item.get("fn", ""), item.get("args", [])
        if fn in _INFIX and len(args) == 2:
            return f"{inner(args[0])} {_INFIX[fn]} {inner(args[1])}"
        if fn in _COMPARE and len(args) == 2:
            return f"{inner(args[0])} {_COMPARE[fn]} {inner(args[1])}"
        if fn in {"and", "or"}:
            return f" {'e' if fn == 'and' else 'ou'} ".join(inner(a) for a in args)
        if fn == "not" and args:
            return f"não {inner(args[0])}"
        if fn == "if" and len(args) == 3:
            return f"se {text(args[0])}, então {inner(args[1])}; senão {inner(args[2])}"
        if fn == "is_empty" and args:
            return f"{inner(args[0])} está vazio"
        if fn == "today":
            return "hoje"
        if fn in _PART_OF and args:
            return f"{_PART_OF[fn]} de {inner(args[0])}"
        if fn == "add_years" and len(args) == 2:
            years = "1 ano" if args[1].get("value") == 1 else f"{inner(args[1])} anos"
            return f"{inner(args[0])} + {years}"
        if fn == "add_months" and len(args) == 2:
            months = "1 mês" if args[1].get("value") == 1 else f"{inner(args[1])} meses"
            return f"{inner(args[0])} + {months}"
        if fn == "add_days" and len(args) == 2:
            days = "1 dia" if args[1].get("value") == 1 else f"{inner(args[1])} dias"
            return f"{inner(args[0])} + {days}"
        if fn == "weekday_name" and args:
            return f"dia da semana de {inner(args[0])}"
        if fn == "month_name" and args:
            return f"nome do mês de {inner(args[0])}"
        if fn == "format_date" and len(args) == 2:
            return f"{inner(args[0])} escrita como “{args[1].get('value')}”"
        if fn in {"first_word", "last_word"} and args:
            which = "primeira" if fn == "first_word" else "última"
            return f"{which} palavra de {inner(args[0])}"
        if fn in {"text_before", "text_after"} and len(args) == 2:
            where = "antes" if fn == "text_before" else "depois"
            return f"o que vem {where} de {inner(args[1])} em {inner(args[0])}"
        if fn == "remove_accents" and args:
            return f"{inner(args[0])} sem acentos"
        if fn == "replace" and len(args) == 3:
            return f"{inner(args[0])} trocando {inner(args[1])} por {inner(args[2])}"
        if fn == "next_anniversary" and args:
            return f"próximo aniversário de {inner(args[0])}"
        if fn == "interval_text" and len(args) == 2:
            start, end = (inner(a) for a in args)
            if args[1].get("fn") == "today":
                return f"tempo desde {start} até hoje, por extenso"
            return f"tempo de {start} até {end}, por extenso"
        if fn in _BETWEEN and len(args) == 2:
            if args[1].get("fn") == "today":
                return f"{_BETWEEN[fn]} desde {inner(args[0])} até hoje"
            return f"{_BETWEEN[fn]} de {inner(args[0])} até {inner(args[1])}"
        if fn == "round" and len(args) == 2:
            places = int(args[1].get("value", 0))
            how = (
                "sem casas decimais"
                if places == 0
                else f"com {places} {'casa decimal' if places == 1 else 'casas decimais'}"
            )
            return f"{inner(args[0])}, arredondado {how}"
        if fn == "coalesce":
            return " (se vazio: ".join(inner(a) for a in args) + ")" * (len(args) - 1)
        if fn == "concat":
            return "juntar " + ", ".join(inner(a) for a in args)
        if fn == "abs" and args:
            return f"valor absoluto de {inner(args[0])}"
        if fn in {"left", "right"} and len(args) == 2:
            which = "primeiras" if fn == "left" else "últimas"
            return f"{which} {inner(args[1])} letras de {inner(args[0])}"
        if fn == "length" and args:
            return f"quantidade de letras de {inner(args[0])}"
        if fn in {"upper", "lower", "trim"} and args:
            words = {
                "upper": "em maiúsculas",
                "lower": "em minúsculas",
                "trim": "sem espaços nas pontas",
            }
            return f"{inner(args[0])} {words[fn]}"
        return f"{fn}({', '.join(text(a) for a in args)})"

    return text(expr)

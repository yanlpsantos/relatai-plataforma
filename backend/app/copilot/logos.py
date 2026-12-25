"""As logos das empresas de um banco de dados, como o Copilot e o editor as veem (ver
`app/images/database_logo.py`, que as acha e busca no banco)."""

from dataclasses import dataclass

from app.copilot.operations import OperationError


@dataclass(frozen=True)
class Logo:
    key: str  # código da empresa (ex.: "1"); "" quando a tabela não diz a empresa
    label: str  # “Aurora”, “Empresa 1”
    image_id: str


@dataclass(frozen=True)
class CompanyLogos:
    # De onde vêm (ex.: "erp.cad_logo"); None = o banco não tem uma tabela de logo.
    origin: str | None = None
    items: tuple[Logo, ...] = ()
    # A busca no banco falhou (o motivo, para a IA explicar).
    problem: str | None = None

    def pick(self, company: str | None) -> Logo:
        """A logo pedida (pelo código ou pelo nome da empresa); sem pedir, a primeira."""
        if not self.items:
            if self.origin is None:
                raise OperationError(
                    "Não encontrei uma tabela com a logo da empresa no banco deste relatório."
                )
            raise OperationError(
                f"Não consegui obter a logo da empresa em {self.origin}"
                + (f": {self.problem}" if self.problem else ".")
            )
        if not company:
            return self.items[0]
        wanted = company.strip().casefold()
        for logo in self.items:
            if wanted in (logo.key.casefold(), logo.label.casefold()):
                return logo
        for logo in self.items:
            if wanted in logo.label.casefold():
                return logo
        options = "; ".join(f"{logo.key} = {logo.label}" for logo in self.items)
        raise OperationError(f"Não há logo da empresa “{company}”. Empresas: {options}.")

    def label_of(self, image_id: str | None) -> str | None:
        return next((logo.label for logo in self.items if logo.image_id == image_id), None)

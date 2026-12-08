"""Formatação do status dos estacionamentos para console, JSON e painel."""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass
class StatusBloco:
    """Status de um estacionamento."""
    chave: str
    nome: str
    ocupadas: int
    livres: int
    capacidade: int
    entradas: int = 0
    saidas: int = 0
    erro: str | None = None  # preenchido quando o processamento do bloco falhou

    @property
    def taxa(self) -> float:
        return self.ocupadas / self.capacidade if self.capacidade > 0 else 0.0

    @property
    def status_emoji(self) -> str:
        if self.erro:
            return "❌"
        if self.ocupadas == 0:
            return "🟢"
        if self.taxa < 0.5:
            return "✅"
        if self.taxa < 0.9:
            return "⚠️"
        return "🔴"

    @property
    def status_texto(self) -> str:
        if self.erro:
            return "ERRO"
        if self.ocupadas == 0:
            return "Vazio"
        if self.taxa < 0.9:
            return f"{int(self.taxa * 100)}% ocupado"
        return "LOTADO"

    def to_dict(self) -> dict[str, Any]:
        return {
            "chave": self.chave,
            "nome": self.nome,
            "ocupadas": self.ocupadas,
            "livres": self.livres,
            "capacidade": self.capacidade,
            "taxa": round(self.taxa, 2),
            "entradas": self.entradas,
            "saidas": self.saidas,
            "status": self.status_texto,
            "erro": self.erro,
        }


@dataclass
class StatusGeral:
    """Status consolidado de todos os estacionamentos."""
    blocos: list[StatusBloco]

    @property
    def blocos_ok(self) -> list[StatusBloco]:
        """Blocos processados com sucesso (os totais ignoram os que falharam)."""
        return [b for b in self.blocos if not b.erro]

    @property
    def total_ocupadas(self) -> int:
        return sum(b.ocupadas for b in self.blocos_ok)

    @property
    def total_livres(self) -> int:
        return sum(b.livres for b in self.blocos_ok)

    @property
    def total_capacidade(self) -> int:
        return sum(b.capacidade for b in self.blocos_ok)

    @property
    def taxa_geral(self) -> float:
        return self.total_ocupadas / self.total_capacidade if self.total_capacidade > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "blocos": [b.to_dict() for b in self.blocos],
            "total_ocupadas": self.total_ocupadas,
            "total_livres": self.total_livres,
            "total_capacidade": self.total_capacidade,
            "taxa_geral": round(self.taxa_geral, 2),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def formatar_console(self) -> str:
        """Formata o status para exibição no terminal (largura ajustada aos nomes)."""
        larg_nome = max([len("Bloco"), *(len(b.nome) for b in self.blocos)])
        larg_ocup = max([len("Ocupadas"), *(len(f"{b.ocupadas}/{b.capacidade}") for b in self.blocos)])
        larg_livres = max([len("Livres"), *(len(str(b.livres)) for b in self.blocos)])
        larg_status = max([len("Status"), *(len(b.status_texto) + 3 for b in self.blocos)])

        def linha_tabela(nome: str, ocup: str, livres: str, status: str) -> str:
            return (
                f"  {nome.ljust(larg_nome)} │ {ocup.ljust(larg_ocup)} │ "
                f"{livres.ljust(larg_livres)} │ {status.ljust(larg_status)}"
            )

        cabecalho = linha_tabela("Bloco", "Ocupadas", "Livres", "Status")
        largura = len(cabecalho)
        linhas = [
            "═" * largura,
            "  IntelPark - Status dos Estacionamentos",
            "═" * largura,
            cabecalho,
            "  " + "─" * (largura - 2),
        ]
        for b in self.blocos:
            if b.erro:
                linhas.append(linha_tabela(b.nome, "-", "-", f"{b.status_emoji} {b.status_texto}"))
            else:
                linhas.append(linha_tabela(
                    b.nome, f"{b.ocupadas}/{b.capacidade}", str(b.livres),
                    f"{b.status_emoji} {b.status_texto}",
                ))
        linhas.append("═" * largura)
        linhas.append(
            f"  Total: {self.total_livres} vagas livres de {self.total_capacidade} "
            f"({int(self.taxa_geral * 100)}% ocupado)"
        )
        falhas = [b for b in self.blocos if b.erro]
        if falhas:
            linhas.append(f"  (sem contar: {', '.join(b.nome for b in falhas)})")
        linhas.append("═" * largura)
        return "\n".join(linhas)

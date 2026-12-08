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

    @property
    def taxa(self) -> float:
        return self.ocupadas / self.capacidade if self.capacidade > 0 else 0.0

    @property
    def status_emoji(self) -> str:
        if self.ocupadas == 0:
            return "🟢"
        if self.taxa < 0.5:
            return "✅"
        if self.taxa < 0.9:
            return "⚠️"
        return "🔴"

    @property
    def status_texto(self) -> str:
        if self.ocupadas == 0:
            return "Vazio"
        if self.taxa < 0.5:
            return f"{int(self.taxa * 100)}% ocupado"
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
        }


@dataclass
class StatusGeral:
    """Status consolidado de todos os estacionamentos."""
    blocos: list[StatusBloco]

    @property
    def total_ocupadas(self) -> int:
        return sum(b.ocupadas for b in self.blocos)

    @property
    def total_livres(self) -> int:
        return sum(b.livres for b in self.blocos)

    @property
    def total_capacidade(self) -> int:
        return sum(b.capacidade for b in self.blocos)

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
        """Formata o status para exibição no terminal."""
        linhas = []
        linhas.append("╔══════════════════════════════════════════════════════════╗")
        linhas.append("║  🅿️  IntelPark - Status dos Estacionamentos             ║")
        linhas.append("╠══════════════════════════════════════════════════════════╣")
        linhas.append("║  Bloco       │ Ocupadas │ Livres │ Status               ║")
        linhas.append("║  ────────────┼──────────┼────────┼──────────            ║")
        for bloco in self.blocos:
            nome = bloco.nome.ljust(12)
            ocupadas = f"{bloco.ocupadas}/{bloco.capacidade}".ljust(8)
            livres = str(bloco.livres).ljust(6)
            status = f"{bloco.status_emoji} {bloco.status_texto}".ljust(20)
            linhas.append(f"║  {nome} │ {ocupadas} │ {livres} │ {status} ║")
        linhas.append("╠══════════════════════════════════════════════════════════╣")
        linhas.append(
            f"║  Total: {self.total_livres} vagas livres de {self.total_capacidade} "
            f"({int(self.taxa_geral * 100)}% ocupado){' ' * 10}║"
        )
        linhas.append("╚══════════════════════════════════════════════════════════╝")
        return "\n".join(linhas)
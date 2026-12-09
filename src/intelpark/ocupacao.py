"""Estado de ocupação de um estacionamento a partir de entradas e saídas.

    ocupadas = ocupação inicial + entradas - saídas   (limitado a [0, capacidade])
    livres   = capacidade - ocupadas

Não sabe nada de vídeo: recebe eventos e mantém o estado. Os limites existem
porque a contagem por linha erra (IDs trocados, oclusão); quando um evento
empurraria a ocupação para fora do intervalo válido, o evento é registado na
mesma, mas marcado como ``saturado`` para que o erro fique visível nos dados em
vez de ser escondido.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class TipoEvento(str, Enum):
    ENTRADA = "entrada"
    SAIDA = "saida"


@dataclass(frozen=True)
class Evento:
    instante_s: float
    tipo: TipoEvento
    tracker_id: int | None
    ocupadas: int
    livres: int
    saturado: bool = False


@dataclass
class Ocupacao:
    capacidade: int
    ocupacao_inicial: int = 0
    entradas: int = 0
    saidas: int = 0
    eventos: list[Evento] = field(default_factory=list)
    _ocupadas: int = field(init=False)

    def __post_init__(self) -> None:
        if self.capacidade <= 0:
            raise ValueError("capacidade deve ser positiva")
        if not 0 <= self.ocupacao_inicial <= self.capacidade:
            raise ValueError(
                f"ocupacao_inicial ({self.ocupacao_inicial}) fora de [0, {self.capacidade}]"
            )
        self._ocupadas = self.ocupacao_inicial

    @property
    def ocupadas(self) -> int:
        return self._ocupadas

    @property
    def livres(self) -> int:
        return self.capacidade - self._ocupadas

    @property
    def taxa(self) -> float:
        return self._ocupadas / self.capacidade

    def ajustar_inicial(self, novo_valor: int) -> None:
        """Ajusta a ocupação inicial (usado na detecção de carros estacionados).

        O valor é limitado ao intervalo [0, capacidade]. Reseta entradas/saidas
        e eventos, pois a contagem começa a partir deste novo estado.
        """
        if not 0 <= novo_valor <= self.capacidade:
            novo_valor = max(0, min(self.capacidade, novo_valor))
        self._ocupadas = novo_valor
        self.ocupacao_inicial = novo_valor
        self.entradas = 0
        self.saidas = 0
        self.eventos.clear()

    def registar(
        self, tipo: TipoEvento, instante_s: float, tracker_id: int | None = None
    ) -> Evento:
        if tipo is TipoEvento.ENTRADA:
            self.entradas += 1
            saturado = self._ocupadas >= self.capacidade
            self._ocupadas = min(self.capacidade, self._ocupadas + 1)
        else:
            self.saidas += 1
            saturado = self._ocupadas <= 0
            self._ocupadas = max(0, self._ocupadas - 1)

        evento = Evento(
            instante_s=instante_s,
            tipo=tipo,
            tracker_id=tracker_id,
            ocupadas=self._ocupadas,
            livres=self.livres,
            saturado=saturado,
        )
        self.eventos.append(evento)
        return evento
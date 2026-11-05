"""Carregamento e validação da configuração do IntelPark.

A configuração vive em ``config/intelpark.toml`` (não versionado), criado a
partir de ``config/intelpark.example.toml``. Usa-se TOML porque o Python 3.11+
lê TOML na biblioteca padrão (``tomllib``), evitando uma dependência extra.

Valores que ainda não foram determinados — capacidade total do pátio, ocupação
inicial, coordenadas da linha virtual — ficam a zero no exemplo. Este módulo
distingue "não configurado" de "configurado com zero" e falha com uma mensagem
explícita, em vez de produzir contagens silenciosamente erradas.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from intelpark.relogio import Relogio

# Raiz do repositório: .../intelPark/src/intelpark/config.py -> .../intelPark
RAIZ_PROJETO = Path(__file__).resolve().parents[2]

CAMINHO_CONFIG = RAIZ_PROJETO / "config" / "intelpark.toml"
CAMINHO_CONFIG_EXEMPLO = RAIZ_PROJETO / "config" / "intelpark.example.toml"

METODOS_CONTAGEM = {"linha", "origem_destino"}


class ErroDeConfiguracao(RuntimeError):
    """A configuração está ausente, malformada ou incompleta."""


@dataclass(frozen=True)
class Linha:
    """Linha virtual de contagem, em coordenadas de pixel do frame."""

    inicio: tuple[int, int]
    fim: tuple[int, int]
    sentido: str = "normal"

    @property
    def calibrada(self) -> bool:
        """True quando a linha tem extremos distintos e não degenerados."""
        return self.inicio != self.fim and self.fim != (0, 0)

    @property
    def invertida(self) -> bool:
        return self.sentido == "invertido"

    def exigir_calibrada(self) -> None:
        if not self.calibrada:
            raise ErroDeConfiguracao(
                "A linha virtual de contagem ainda não foi calibrada "
                f"(inicio={self.inicio}, fim={self.fim}). Defina as "
                "coordenadas em config/intelpark.toml a partir de um frame "
                "real do vídeo. Ver Etapa 2 em CONTEXTO_E_PLANO.md."
            )


@dataclass(frozen=True)
class Estacionamento:
    """Um dos pátios do SENAI, com a sua capacidade e calibração próprias."""

    chave: str
    nome: str
    capacidade_total: int
    ocupacao_inicial: int
    video: str
    linha: Linha
    # "linha" (supervision.LineZone) ou "origem_destino" (zona do portão).
    metodo: str = "linha"
    # Polígono da zona do portão, usado por metodo = "origem_destino".
    portao: tuple[tuple[int, int], ...] = ()
    # Calibração do relógio da gravação: (segundo do vídeo, "AAAA-MM-DD HH:MM:SS").
    relogio_pontos: tuple[tuple[float, str], ...] = ()

    @property
    def relogio(self) -> Relogio | None:
        """Conversor tempo de vídeo -> hora real, ou None se não calibrado."""
        return Relogio.de_textos(self.relogio_pontos) if self.relogio_pontos else None

    def exigir_portao(self) -> tuple[tuple[int, int], ...]:
        if len(self.portao) < 3:
            raise ErroDeConfiguracao(
                f"'{self.nome}' usa metodo = \"origem_destino\" mas a zona do portão "
                "não está definida. Indique pelo menos 3 pontos em "
                f"[estacionamentos.{self.chave}.portao].poligono."
            )
        return self.portao

    @property
    def capacidade_definida(self) -> bool:
        return self.capacidade_total > 0

    def exigir_capacidade(self) -> int:
        """Devolve a capacidade, falhando se ainda não foi determinada."""
        if not self.capacidade_definida:
            raise ErroDeConfiguracao(
                f"A capacidade total de '{self.nome}' ainda não foi definida "
                "(capacidade_total = 0). Conte as vagas no local e registe o "
                "valor em config/intelpark.toml. Sem este número não é "
                "possível calcular vagas livres."
            )
        return self.capacidade_total


@dataclass(frozen=True)
class Deteccao:
    modelo: str = "yolov8n.pt"
    device: str = "cpu"
    confianca_minima: float = 0.30
    resolucao_inferencia: int = 640
    classes: tuple[int, ...] = (2,)  # só carros
    amostragem_frames: int = 1


@dataclass(frozen=True)
class Rastreamento:
    limiar_ativacao: float = 0.25
    limiar_perda_track: int = 30
    limiar_correspondencia: float = 0.8


@dataclass(frozen=True)
class Config:
    """Configuração completa, já validada."""

    estacionamento_ativo: str
    estacionamentos: dict[str, Estacionamento]
    deteccao: Deteccao
    rastreamento: Rastreamento
    dir_video: Path
    caminho_sqlite: Path
    dir_saida: Path
    origem: Path = field(repr=False, default=CAMINHO_CONFIG)

    @property
    def ativo(self) -> Estacionamento:
        return self.estacionamentos[self.estacionamento_ativo]

    def caminho_video(self, estacionamento: Estacionamento | None = None) -> Path:
        """Caminho absoluto do vídeo de um estacionamento."""
        est = estacionamento or self.ativo
        if not est.video:
            raise ErroDeConfiguracao(
                f"Nenhum vídeo definido para '{est.nome}'. Indique o nome do "
                f"ficheiro em config/intelpark.toml (relativo a {self.dir_video})."
            )
        return self.dir_video / est.video


def _par_de_coordenadas(valor: Any, contexto: str) -> tuple[int, int]:
    if not isinstance(valor, (list, tuple)) or len(valor) != 2:
        raise ErroDeConfiguracao(
            f"{contexto}: esperado um par [x, y], obtido {valor!r}."
        )
    try:
        return (int(valor[0]), int(valor[1]))
    except (TypeError, ValueError) as exc:
        raise ErroDeConfiguracao(
            f"{contexto}: coordenadas devem ser números inteiros, obtido {valor!r}."
        ) from exc


def _inteiro_nao_negativo(valor: Any, contexto: str) -> int:
    try:
        numero = int(valor)
    except (TypeError, ValueError) as exc:
        raise ErroDeConfiguracao(
            f"{contexto}: esperado um inteiro, obtido {valor!r}."
        ) from exc
    if numero < 0:
        raise ErroDeConfiguracao(f"{contexto}: não pode ser negativo ({numero}).")
    return numero


def _resolver(bruto: str, omissao: str) -> Path:
    """Resolve um caminho da configuração relativamente à raiz do projeto."""
    caminho = Path(bruto or omissao)
    return caminho if caminho.is_absolute() else RAIZ_PROJETO / caminho


def _ler_estacionamento(chave: str, bruto: dict[str, Any]) -> Estacionamento:
    contexto = f"[estacionamentos.{chave}]"
    if not isinstance(bruto, dict):
        raise ErroDeConfiguracao(f"{contexto}: esperada uma tabela TOML.")

    linha_bruta = bruto.get("linha", {})
    if not isinstance(linha_bruta, dict):
        raise ErroDeConfiguracao(f"{contexto}.linha: esperada uma tabela TOML.")

    sentido = str(linha_bruta.get("sentido", "normal"))
    if sentido not in {"normal", "invertido"}:
        raise ErroDeConfiguracao(
            f"{contexto}.linha.sentido: deve ser 'normal' ou 'invertido', "
            f"obtido {sentido!r}."
        )

    capacidade = _inteiro_nao_negativo(
        bruto.get("capacidade_total", 0), f"{contexto}.capacidade_total"
    )
    ocupacao_inicial = _inteiro_nao_negativo(
        bruto.get("ocupacao_inicial", 0), f"{contexto}.ocupacao_inicial"
    )

    if capacidade > 0 and ocupacao_inicial > capacidade:
        raise ErroDeConfiguracao(
            f"{contexto}: ocupacao_inicial ({ocupacao_inicial}) é maior que "
            f"capacidade_total ({capacidade})."
        )

    metodo = str(bruto.get("metodo", "linha"))
    if metodo not in METODOS_CONTAGEM:
        raise ErroDeConfiguracao(
            f"{contexto}.metodo: deve ser um de {sorted(METODOS_CONTAGEM)}, obtido {metodo!r}."
        )

    portao_bruto = bruto.get("portao", {})
    if not isinstance(portao_bruto, dict):
        raise ErroDeConfiguracao(f"{contexto}.portao: esperada uma tabela TOML.")
    portao = tuple(
        _par_de_coordenadas(p, f"{contexto}.portao.poligono[{i}]")
        for i, p in enumerate(portao_bruto.get("poligono", []))
    )

    relogio_bruto = bruto.get("relogio", {})
    if not isinstance(relogio_bruto, dict):
        raise ErroDeConfiguracao(f"{contexto}.relogio: esperada uma tabela TOML.")
    relogio_pontos: list[tuple[float, str]] = []
    for i, ponto in enumerate(relogio_bruto.get("pontos", [])):
        if not isinstance(ponto, (list, tuple)) or len(ponto) != 2:
            raise ErroDeConfiguracao(
                f"{contexto}.relogio.pontos[{i}]: esperado [segundo_do_video, "
                f'"AAAA-MM-DD HH:MM:SS"], obtido {ponto!r}.'
            )
        relogio_pontos.append((float(ponto[0]), str(ponto[1])))
    if relogio_pontos:
        try:
            Relogio.de_textos(relogio_pontos)
        except ValueError as exc:
            raise ErroDeConfiguracao(f"{contexto}.relogio: {exc}") from exc

    return Estacionamento(
        chave=chave,
        nome=str(bruto.get("nome", chave)),
        capacidade_total=capacidade,
        ocupacao_inicial=ocupacao_inicial,
        video=str(bruto.get("video", "")),
        metodo=metodo,
        portao=portao,
        relogio_pontos=tuple(relogio_pontos),
        linha=Linha(
            inicio=_par_de_coordenadas(
                linha_bruta.get("inicio", [0, 0]), f"{contexto}.linha.inicio"
            ),
            fim=_par_de_coordenadas(
                linha_bruta.get("fim", [0, 0]), f"{contexto}.linha.fim"
            ),
            sentido=sentido,
        ),
    )


def carregar_config(caminho: Path | str | None = None) -> Config:
    """Lê, valida e devolve a configuração do projeto.

    Levanta ``ErroDeConfiguracao`` com uma mensagem acionável quando o
    ficheiro não existe, não é TOML válido, ou está internamente inconsistente.
    Valores ainda por determinar (capacidade, linha) não impedem o carregamento:
    são verificados no ponto de uso, via ``exigir_capacidade`` / ``exigir_calibrada``.
    """
    destino = Path(caminho) if caminho else CAMINHO_CONFIG

    if not destino.is_file():
        raise ErroDeConfiguracao(
            f"Configuração não encontrada em {destino}.\n"
            f"Crie-a a partir do exemplo:\n"
            f"    Copy-Item {CAMINHO_CONFIG_EXEMPLO.relative_to(RAIZ_PROJETO)} "
            f"{CAMINHO_CONFIG.relative_to(RAIZ_PROJETO)}"
        )

    try:
        with destino.open("rb") as handle:
            bruto = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ErroDeConfiguracao(f"{destino} não é TOML válido: {exc}") from exc

    estacionamentos_brutos = bruto.get("estacionamentos", {})
    if not estacionamentos_brutos:
        raise ErroDeConfiguracao(
            f"{destino}: nenhuma seção [estacionamentos.*] definida."
        )

    estacionamentos = {
        chave: _ler_estacionamento(chave, valor)
        for chave, valor in estacionamentos_brutos.items()
    }

    ativo = str(bruto.get("app", {}).get("estacionamento_ativo", ""))
    if not ativo:
        raise ErroDeConfiguracao(f"{destino}: [app].estacionamento_ativo não definido.")
    if ativo not in estacionamentos:
        disponiveis = ", ".join(sorted(estacionamentos)) or "(nenhum)"
        raise ErroDeConfiguracao(
            f"{destino}: [app].estacionamento_ativo = {ativo!r} não corresponde "
            f"a nenhum estacionamento definido. Disponíveis: {disponiveis}."
        )

    det_bruta = bruto.get("deteccao", {})
    amostragem = int(det_bruta.get("amostragem_frames", 1))
    if amostragem < 1:
        raise ErroDeConfiguracao(
            "[deteccao].amostragem_frames deve ser >= 1 "
            f"(1 = processar todos os frames), obtido {amostragem}."
        )

    confianca = float(det_bruta.get("confianca_minima", 0.30))
    if not 0.0 < confianca < 1.0:
        raise ErroDeConfiguracao(
            f"[deteccao].confianca_minima deve estar entre 0 e 1, obtido {confianca}."
        )

    deteccao = Deteccao(
        modelo=str(det_bruta.get("modelo", "yolov8n.pt")),
        device=str(det_bruta.get("device", "cpu")),
        confianca_minima=confianca,
        resolucao_inferencia=int(det_bruta.get("resolucao_inferencia", 640)),
        classes=tuple(int(c) for c in det_bruta.get("classes", (2,))),
        amostragem_frames=amostragem,
    )

    rast_bruto = bruto.get("rastreamento", {})
    rastreamento = Rastreamento(
        limiar_ativacao=float(rast_bruto.get("limiar_ativacao", 0.25)),
        limiar_perda_track=int(rast_bruto.get("limiar_perda_track", 30)),
        limiar_correspondencia=float(rast_bruto.get("limiar_correspondencia", 0.8)),
    )

    return Config(
        estacionamento_ativo=ativo,
        estacionamentos=estacionamentos,
        deteccao=deteccao,
        rastreamento=rastreamento,
        dir_video=_resolver(bruto.get("video", {}).get("diretorio", ""), "videos"),
        caminho_sqlite=_resolver(
            bruto.get("dados", {}).get("sqlite", ""), "data/intelpark.db"
        ),
        dir_saida=_resolver(bruto.get("saida", {}).get("diretorio", ""), "output"),
        origem=destino,
    )

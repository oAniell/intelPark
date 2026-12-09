"""Contagem de entradas e saídas (Etapa 2).

Dois métodos, com a mesma interface (``atualizar`` por frame, ``finalizar`` no
fim do vídeo), escolhidos por ``[estacionamentos.*].metodo``:

``ContadorLinha`` — ``supervision.LineZone``: conta quando a base da caixa de
um veículo atravessa uma linha virtual. Simples, mas exige que o rastreamento
*veja* o cruzamento.

``ContadorOrigemDestino`` — classifica cada trajetória pela zona onde nasce e
onde termina. Criado porque, no bloco H, a linha fica no portão, onde a deteção
é pior (veículos pequenos, faróis a ofuscar a câmara): os rastros começam ou
acabam mesmo em cima da linha e o cruzamento perde-se.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
import supervision as sv

from intelpark.config import Estacionamento, Linha
from intelpark.ocupacao import Evento, Ocupacao, TipoEvento

# Ponto da caixa usado para decidir de que lado da linha o veículo está. A base
# da caixa é o ponto mais próximo do chão: numa câmara rasante é o que melhor
# representa a posição real do veículo.
ANCORA = sv.Position.BOTTOM_CENTER


class ContadorLinha:
    def __init__(
        self,
        linha: Linha,
        ocupacao: Ocupacao,
        frames_minimos_cruzamento: int = 2,
    ) -> None:
        linha.exigir_calibrada()
        self.linha = linha
        self.ocupacao = ocupacao
        # minimum_crossing_threshold: o veículo tem de ficar N frames processados
        # do outro lado antes de o cruzamento contar. Filtra o "tremor" da caixa
        # de carros parados em cima da linha.
        self.zona = sv.LineZone(
            start=sv.Point(*linha.inicio),
            end=sv.Point(*linha.fim),
            triggering_anchors=(ANCORA,),
            minimum_crossing_threshold=frames_minimos_cruzamento,
        )

    def atualizar(self, deteccoes: sv.Detections, instante_s: float) -> list[Evento]:
        if len(deteccoes) == 0 or deteccoes.tracker_id is None:
            return []

        cruzou_in, cruzou_out = self.zona.trigger(deteccoes)
        if self.linha.invertida:
            cruzou_in, cruzou_out = cruzou_out, cruzou_in

        eventos: list[Evento] = []
        for i in range(len(deteccoes)):
            tid = int(deteccoes.tracker_id[i])
            if cruzou_in[i]:
                eventos.append(self.ocupacao.registar(TipoEvento.ENTRADA, instante_s, tid))
            if cruzou_out[i]:
                eventos.append(self.ocupacao.registar(TipoEvento.SAIDA, instante_s, tid))
        return eventos

    def finalizar(self, instante_s: float) -> list[Evento]:  # noqa: ARG002
        return []


@dataclass
class _Trajetoria:
    inicio_s: float
    inicio_xy: tuple[float, float]
    nasceu_no_portao: bool
    pre_existente: bool
    fim_s: float = 0.0
    fim_xy: tuple[float, float] = (0.0, 0.0)
    ultimo_frame: int = 0
    pontos: int = 0
    # Paragem fora do portão: ponto onde o veículo está "parado" (dentro de
    # um raio) desde ``parado_desde_s``, e a paragem mais longa já vista.
    parado_xy: tuple[float, float] | None = None
    parado_desde_s: float = 0.0
    maior_paragem_fora_s: float = 0.0
    # A entrada é registada assim que fica clara (ver ``atualizar``).
    entrada_registada: bool = False


class ContadorOrigemDestino:
    """Entrada/saída pela origem e destino de cada trajetória.

    * **entrada** — a trajetória nasce na zona do portão e termina fora dela;
    * **saída** — nasce fora da zona do portão e termina dentro dela;
    * nasce e termina do mesmo lado (manobra, carro estacionado) — nada.

    A **entrada** é registada assim que fica clara — a trajetória nasceu no
    portão e o veículo já está fora dele, longe ou parado (ver filtros) — sem
    esperar que ele desapareça: num pátio grande o carro pode continuar visível
    durante dezenas de segundos depois de entrar. Se essa mesma trajetória
    acabar por terminar outra vez no portão (deu meia-volta), regista-se uma
    saída que a compensa. A **saída** só se decide quando a trajetória termina,
    isto é, quando o ``tracker_id`` deixa de aparecer durante
    ``frames_expiracao`` frames processados (ou no fim do vídeo, via
    ``finalizar``): como o veículo some no próprio portão, o atraso é de poucos
    segundos. Os eventos levam o instante real: a entrada o instante em que o
    veículo apareceu, a saída o instante em que desapareceu.

    Filtros: deslocamento mínimo entre origem e destino (descarta caixas a
    tremer), número mínimo de observações (descarta deteções espúrias) e
    distância mínima ao portão da ponta que fica fora dele: numa entrada o
    destino, numa saída a origem. Este último descarta veículos que só passam
    rente ao portão e desaparecem logo a seguir (ex.: a rua de trás do bloco H,
    onde os carros cruzam a borda do polígono e somem atrás dos estacionados);
    um carro que entra ou sai de facto percorre o pátio e termina longe dele,
    *ou* estaciona logo ao lado do portão — por isso a distância é dispensada
    quando o veículo ficou parado fora do portão pelo menos
    ``paragem_minima_s`` (quem só passa rente não para: some ainda a andar).
    Trajetórias já presentes no primeiro frame não geram entrada: são veículos
    que estavam no pátio quando o processamento começou.
    """

    def __init__(
        self,
        portao: tuple[tuple[int, int], ...],
        ocupacao: Ocupacao,
        frames_expiracao: int = 30,
        deslocamento_minimo_px: float = 50.0,
        observacoes_minimas: int = 3,
        distancia_minima_portao_px: float = 80.0,
        paragem_minima_s: float = 2.0,
        raio_paragem_px: float = 15.0,
    ) -> None:
        if len(portao) < 3:
            raise ValueError("a zona do portão precisa de pelo menos 3 pontos")
        self.portao = np.array(portao, dtype=np.int32)
        self.ocupacao = ocupacao
        self.frames_expiracao = frames_expiracao
        self.deslocamento_minimo_px = deslocamento_minimo_px
        self.observacoes_minimas = observacoes_minimas
        self.distancia_minima_portao_px = distancia_minima_portao_px
        self.paragem_minima_s = paragem_minima_s
        self.raio_paragem_px = raio_paragem_px
        self._ativas: dict[int, _Trajetoria] = {}
        self._frame = 0

    def no_portao(self, x: float, y: float) -> bool:
        return cv2.pointPolygonTest(self.portao, (float(x), float(y)), False) >= 0

    def distancia_ao_portao(self, x: float, y: float) -> float:
        """Distância (px) de um ponto fora do portão até à borda dele; 0 se dentro."""
        return max(0.0, -cv2.pointPolygonTest(self.portao, (float(x), float(y)), True))

    def atualizar(self, deteccoes: sv.Detections, instante_s: float) -> list[Evento]:
        self._frame += 1
        eventos: list[Evento] = []
        if len(deteccoes) and deteccoes.tracker_id is not None:
            ancoras = deteccoes.get_anchors_coordinates(ANCORA)
            for tid, (x, y) in zip(deteccoes.tracker_id, ancoras):
                tid = int(tid)
                traj = self._ativas.get(tid)
                if traj is None:
                    traj = self._ativas[tid] = _Trajetoria(
                        inicio_s=instante_s,
                        inicio_xy=(float(x), float(y)),
                        nasceu_no_portao=self.no_portao(x, y),
                        pre_existente=self._frame == 1,
                    )
                traj.fim_s = instante_s
                traj.fim_xy = (float(x), float(y))
                self._atualizar_paragem(traj, float(x), float(y), instante_s)
                traj.ultimo_frame = self._frame
                traj.pontos += 1
                if not traj.entrada_registada and self._classificar(traj) is TipoEvento.ENTRADA:
                    traj.entrada_registada = True
                    eventos.append(
                        self.ocupacao.registar(TipoEvento.ENTRADA, traj.inicio_s, tid)
                    )

        expiradas = [
            tid for tid, t in self._ativas.items()
            if self._frame - t.ultimo_frame > self.frames_expiracao
        ]
        return eventos + self._encerrar(expiradas)

    def _atualizar_paragem(self, traj: _Trajetoria, x: float, y: float, t: float) -> None:
        if self.no_portao(x, y):
            traj.parado_xy = None
            return
        if traj.parado_xy is None or np.hypot(
            x - traj.parado_xy[0], y - traj.parado_xy[1]
        ) > self.raio_paragem_px:
            traj.parado_xy = (x, y)
            traj.parado_desde_s = t
            return
        traj.maior_paragem_fora_s = max(traj.maior_paragem_fora_s, t - traj.parado_desde_s)

    def _longe_ou_parou(self, traj: _Trajetoria, ponta_fora: tuple[float, float]) -> bool:
        return (
            self.distancia_ao_portao(*ponta_fora) >= self.distancia_minima_portao_px
            or traj.maior_paragem_fora_s >= self.paragem_minima_s
        )

    def finalizar(self, instante_s: float) -> list[Evento]:  # noqa: ARG002
        """Classifica as trajetórias ainda ativas no fim do vídeo/trecho."""
        return self._encerrar(list(self._ativas))

    def _encerrar(self, tids: list[int]) -> list[Evento]:
        pendentes: list[tuple[float, TipoEvento, int]] = []
        for tid in tids:
            traj = self._ativas.pop(tid)
            if traj.entrada_registada:
                # Entrada já registada; se voltou a sumir no portão, compensa.
                if self.no_portao(*traj.fim_xy):
                    pendentes.append((traj.fim_s, TipoEvento.SAIDA, tid))
                continue
            tipo = self._classificar(traj)
            if tipo is TipoEvento.ENTRADA:
                pendentes.append((traj.inicio_s, tipo, tid))
            elif tipo is TipoEvento.SAIDA:
                pendentes.append((traj.fim_s, tipo, tid))
        pendentes.sort()
        return [self.ocupacao.registar(tipo, t, tid) for t, tipo, tid in pendentes]

    def _classificar(self, traj: _Trajetoria) -> TipoEvento | None:
        if traj.pontos < self.observacoes_minimas:
            return None
        dx = traj.fim_xy[0] - traj.inicio_xy[0]
        dy = traj.fim_xy[1] - traj.inicio_xy[1]
        if np.hypot(dx, dy) < self.deslocamento_minimo_px:
            return None
        terminou_no_portao = self.no_portao(*traj.fim_xy)
        if traj.nasceu_no_portao and not terminou_no_portao and not traj.pre_existente:
            return TipoEvento.ENTRADA if self._longe_ou_parou(traj, traj.fim_xy) else None
        if not traj.nasceu_no_portao and terminou_no_portao:
            return TipoEvento.SAIDA if self._longe_ou_parou(traj, traj.inicio_xy) else None
        return None


Contador = ContadorLinha | ContadorOrigemDestino


def criar_contador(
    est: Estacionamento,
    ocupacao: Ocupacao,
    linha: Linha | None = None,
    frames_expiracao: int = 30,
) -> Contador:
    """Instancia o contador do método configurado para o estacionamento.

    ``linha`` permite sobrepor a linha da configuração (testes de calibração).
    ``frames_expiracao`` deve acompanhar o ``track_buffer`` do ByteTrack: antes
    disso o tracker ainda pode recuperar o mesmo ID.
    """
    if est.metodo == "origem_destino":
        return ContadorOrigemDestino(
            est.exigir_portao(), ocupacao, frames_expiracao=frames_expiracao
        )
    return ContadorLinha(linha or est.linha, ocupacao)

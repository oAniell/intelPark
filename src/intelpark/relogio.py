"""Conversão do tempo do vídeo para a hora real da gravação.

As gravações do CFTV não correm em tempo real: no ``corte_ch96`` os 60 min de
vídeo cobrem ~1h40 de relógio (17:59:59 → 19:40:28), com o ritmo a variar ao
longo da gravação. Por isso não basta somar o tempo do vídeo à hora de início.

A calibração é uma tabela de pontos (segundo do vídeo → hora mostrada na
imagem pela câmara), lida a olho a intervalos regulares. Entre pontos
interpola-se linearmente; fora do intervalo extrapola-se com o ritmo do
segmento mais próximo. A precisão é a da leitura (~1 min nos pontos onde os
segundos estão ilegíveis).
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from datetime import datetime, timedelta

FORMATO = "%Y-%m-%d %H:%M:%S"


class Relogio:
    def __init__(self, pontos: Sequence[tuple[float, datetime]]) -> None:
        if not pontos:
            raise ValueError("o relógio precisa de pelo menos um ponto")
        ordenados = sorted(pontos)
        segundos = [s for s, _ in ordenados]
        if len(set(segundos)) != len(segundos):
            raise ValueError("pontos do relógio com segundos de vídeo repetidos")
        for (_, h1), (_, h2) in zip(ordenados, ordenados[1:]):
            if h2 < h1:
                raise ValueError(f"o relógio anda para trás entre {h1} e {h2}")
        self._s = segundos
        self._h = [h for _, h in ordenados]

    @classmethod
    def de_textos(cls, pontos: Sequence[tuple[float, str]]) -> Relogio:
        return cls([(float(s), datetime.strptime(h, FORMATO)) for s, h in pontos])

    def para_real(self, video_s: float) -> datetime:
        if len(self._s) == 1:
            return self._h[0] + timedelta(seconds=video_s - self._s[0])
        i = bisect_right(self._s, video_s) - 1
        i = min(max(i, 0), len(self._s) - 2)  # extrapola com o segmento da ponta
        s0, s1 = self._s[i], self._s[i + 1]
        h0, h1 = self._h[i], self._h[i + 1]
        ritmo = (h1 - h0).total_seconds() / (s1 - s0)
        return h0 + timedelta(seconds=(video_s - s0) * ritmo)

    def texto(self, video_s: float) -> str:
        return self.para_real(video_s).strftime(FORMATO)

"""Testes do ContadorLinha com trajetórias sintéticas (sem vídeo nem YOLO).

Geometria igual à do bloco H: linha horizontal traçada da direita para a
esquerda, de modo que descer na imagem (vir em direção à câmara) é entrada.
"""

import unittest

import numpy as np
import supervision as sv

from intelpark.config import ErroDeConfiguracao, Linha
from intelpark.contagem import ContadorLinha
from intelpark.ocupacao import Ocupacao, TipoEvento

LINHA = Linha(inicio=(300, 100), fim=(100, 100))


def _caixa(tid: int, y_base: float, x: float = 200) -> sv.Detections:
    return sv.Detections(
        xyxy=np.array([[x - 20, y_base - 40, x + 20, y_base]], dtype=float),
        tracker_id=np.array([tid]),
        class_id=np.array([2]),
    )


def _percorrer(contador: ContadorLinha, tid: int, ys: list[float]) -> list:
    eventos = []
    for i, y in enumerate(ys):
        eventos += contador.atualizar(_caixa(tid, y), float(i))
    return eventos


class TestContadorLinha(unittest.TestCase):
    def novo(self, linha: Linha = LINHA, inicial: int = 5) -> ContadorLinha:
        return ContadorLinha(linha, Ocupacao(capacidade=10, ocupacao_inicial=inicial))

    def test_vir_para_a_camara_e_entrada(self) -> None:
        c = self.novo()
        eventos = _percorrer(c, 1, [60, 80, 120, 140, 160])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.ENTRADA])
        self.assertEqual(c.ocupacao.ocupadas, 6)

    def test_afastar_da_camara_e_saida(self) -> None:
        c = self.novo()
        eventos = _percorrer(c, 1, [160, 140, 80, 60, 40])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.SAIDA])
        self.assertEqual(c.ocupacao.ocupadas, 4)

    def test_sentido_invertido(self) -> None:
        c = self.novo(Linha(inicio=LINHA.inicio, fim=LINHA.fim, sentido="invertido"))
        eventos = _percorrer(c, 1, [60, 80, 120, 140, 160])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.SAIDA])

    def test_carro_parado_a_tremer_na_linha_nao_conta(self) -> None:
        c = self.novo()
        eventos = _percorrer(c, 1, [95, 105, 95, 105, 95, 105])
        self.assertEqual(eventos, [])

    def test_fora_dos_limites_da_linha_nao_conta(self) -> None:
        c = self.novo()
        eventos = []
        for i, y in enumerate([60, 80, 120, 140]):
            eventos += c.atualizar(_caixa(1, y, x=500), float(i))
        self.assertEqual(eventos, [])

    def test_linha_por_calibrar_falha(self) -> None:
        with self.assertRaises(ErroDeConfiguracao):
            self.novo(Linha(inicio=(0, 0), fim=(0, 0)))


if __name__ == "__main__":
    unittest.main()

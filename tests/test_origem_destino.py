"""Testes do ContadorOrigemDestino com trajetórias sintéticas.

Portão = quadrado ao fundo da imagem (y pequeno); o pátio fica por baixo.
"""

import unittest

import numpy as np
import supervision as sv

from intelpark.config import ErroDeConfiguracao, Estacionamento, Linha
from intelpark.contagem import ContadorLinha, ContadorOrigemDestino, criar_contador
from intelpark.ocupacao import Ocupacao, TipoEvento

PORTAO = ((100, 0), (300, 0), (300, 100), (100, 100))
EXPIRACAO = 5


def _det(pontos: dict[int, tuple[float, float]]) -> sv.Detections:
    """Uma caixa por tracker_id, com a base (âncora) no ponto dado."""
    if not pontos:
        return sv.Detections.empty()
    xyxy = [[x - 20, y - 40, x + 20, y] for x, y in pontos.values()]
    return sv.Detections(
        xyxy=np.array(xyxy, dtype=float),
        tracker_id=np.array(list(pontos)),
        class_id=np.full(len(pontos), 2),
    )


class TestOrigemDestino(unittest.TestCase):
    def setUp(self) -> None:
        self.ocupacao = Ocupacao(capacidade=10, ocupacao_inicial=5)
        self.c = ContadorOrigemDestino(PORTAO, self.ocupacao, frames_expiracao=EXPIRACAO)
        self.t = 0
        # Primeiro frame vazio: trajetórias do teste não são "pré-existentes".
        self._passo({})

    def _passo(self, pontos: dict[int, tuple[float, float]]) -> list:
        self.t += 1
        return self.c.atualizar(_det(pontos), float(self.t))

    def _percorrer(self, tid: int, caminho: list[tuple[float, float]]) -> list:
        eventos = []
        for p in caminho:
            eventos += self._passo({tid: p})
        for _ in range(EXPIRACAO + 1):  # deixa o ID expirar
            eventos += self._passo({})
        return eventos

    def test_nasce_no_portao_e_entra_no_patio_e_entrada(self) -> None:
        eventos = self._percorrer(1, [(200, 80), (200, 200), (200, 350)])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.ENTRADA])
        self.assertEqual(eventos[0].instante_s, 2.0)  # instante em que apareceu
        self.assertEqual(self.ocupacao.ocupadas, 6)

    def test_vem_do_patio_e_some_no_portao_e_saida(self) -> None:
        eventos = self._percorrer(1, [(200, 350), (200, 200), (200, 60)])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.SAIDA])
        self.assertEqual(eventos[0].instante_s, 4.0)  # instante em que desapareceu
        self.assertEqual(self.ocupacao.ocupadas, 4)

    def test_passa_de_lado_rente_ao_portao_nao_conta(self) -> None:
        # Carro na rua de trás: cruza a borda lateral do portão e some logo a
        # seguir (atrás dos estacionados), sem entrar no pátio.
        entrou_de_lado = self._percorrer(1, [(250, 50), (180, 50), (60, 50)])
        saiu_de_lado = self._percorrer(2, [(40, 50), (150, 50), (250, 50)])
        self.assertEqual(entrou_de_lado + saiu_de_lado, [])
        self.assertEqual(self.ocupacao.ocupadas, 5)

    def test_estaciona_logo_ao_lado_do_portao_e_entrada(self) -> None:
        # Mesmo sítio onde somem os da rua de trás, mas o carro PARA (vaga
        # colada ao portão): a distância mínima não se aplica.
        eventos = self._percorrer(1, [(180, 50), (120, 50), (60, 50), (61, 51), (60, 50), (60, 51)])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.ENTRADA])

    def test_sai_de_vaga_ao_lado_do_portao_e_saida(self) -> None:
        eventos = self._percorrer(1, [(40, 50), (41, 50), (40, 51), (40, 50), (150, 50), (250, 50)])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.SAIDA])

    def test_paragem_dentro_do_portao_nao_dispensa_distancia(self) -> None:
        # Parado à espera no portão e depois passa rente: continua a não contar.
        eventos = self._percorrer(1, [(180, 50), (180, 50), (181, 50), (180, 51), (120, 50), (60, 50)])
        self.assertEqual(eventos, [])

    def test_distancia_minima_ao_portao_configuravel(self) -> None:
        # O mesmo trajeto lateral conta se o filtro estiver desligado (0 px).
        self.c.distancia_minima_portao_px = 0
        eventos = self._percorrer(1, [(250, 50), (180, 50), (60, 50)])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.ENTRADA])

    def test_entrada_conta_assim_que_o_carro_se_afasta_do_portao(self) -> None:
        # Não espera o ID expirar: o carro pode continuar visível no pátio.
        self.assertEqual(self._passo({1: (200, 80)}), [])
        self.assertEqual(self._passo({1: (200, 200)}), [])
        eventos = self._passo({1: (200, 350)})
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.ENTRADA])
        self.assertEqual(eventos[0].instante_s, 2.0)  # instante em que apareceu
        for _ in range(EXPIRACAO + 1):  # e não conta outra vez ao expirar
            self.assertEqual(self._passo({}), [])

    def test_saida_so_sai_depois_de_o_id_expirar(self) -> None:
        for p in [(200, 350), (200, 200), (200, 60)]:
            self.assertEqual(self._passo({1: p}), [])
        for _ in range(EXPIRACAO):
            self.assertEqual(self._passo({}), [])
        self.assertEqual([e.tipo for e in self._passo({})], [TipoEvento.SAIDA])

    def test_entra_e_da_meia_volta_compensa_com_saida(self) -> None:
        eventos = self._percorrer(1, [(200, 80), (200, 200), (200, 350), (200, 200), (200, 60)])
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.ENTRADA, TipoEvento.SAIDA])
        self.assertEqual(self.ocupacao.ocupadas, 5)

    def test_manobra_dentro_do_patio_nao_conta(self) -> None:
        self.assertEqual(self._percorrer(1, [(50, 300), (400, 300), (600, 350)]), [])

    def test_manobra_dentro_do_portao_nao_conta(self) -> None:
        self.assertEqual(self._percorrer(1, [(110, 10), (290, 90), (120, 20)]), [])

    def test_deslocamento_pequeno_nao_conta(self) -> None:
        # Caixa a tremer na fronteira da zona: nasce dentro, termina fora.
        self.assertEqual(self._percorrer(1, [(200, 95), (200, 110), (200, 120)]), [])

    def test_poucas_observacoes_nao_conta(self) -> None:
        self.assertEqual(self._percorrer(1, [(200, 80), (200, 400)]), [])

    def test_presente_no_primeiro_frame_nao_e_entrada(self) -> None:
        c = ContadorOrigemDestino(PORTAO, Ocupacao(10, 5), frames_expiracao=EXPIRACAO)
        eventos = []
        for i, p in enumerate([(200, 80), (200, 200), (200, 350)]):
            eventos += c.atualizar(_det({1: p}), float(i))
        eventos += c.finalizar(3.0)
        self.assertEqual(eventos, [])

    def test_finalizar_classifica_trajetorias_ativas(self) -> None:
        for p in [(200, 350), (200, 200), (200, 60)]:
            self._passo({1: p})
        eventos = self.c.finalizar(float(self.t))
        self.assertEqual([e.tipo for e in eventos], [TipoEvento.SAIDA])

    def test_varias_trajetorias_simultaneas(self) -> None:
        caminho_entra = [(200, 80), (200, 200), (200, 350)]
        caminho_sai = [(250, 350), (250, 200), (250, 50)]
        eventos = []
        for a, b in zip(caminho_entra, caminho_sai):
            eventos += self._passo({1: a, 2: b})
        eventos += self.c.finalizar(float(self.t))
        self.assertEqual(
            sorted(e.tipo.value for e in eventos), ["entrada", "saida"]
        )
        self.assertEqual(self.ocupacao.ocupadas, 5)


class TestCriarContador(unittest.TestCase):
    def _est(self, **kw) -> Estacionamento:
        base = dict(
            chave="h", nome="H", capacidade_total=10, ocupacao_inicial=0, video="v.mp4",
            linha=Linha(inicio=(0, 10), fim=(100, 10)),
        )
        return Estacionamento(**{**base, **kw})

    def test_metodo_linha(self) -> None:
        c = criar_contador(self._est(metodo="linha"), Ocupacao(10))
        self.assertIsInstance(c, ContadorLinha)

    def test_metodo_origem_destino(self) -> None:
        c = criar_contador(self._est(metodo="origem_destino", portao=PORTAO), Ocupacao(10))
        self.assertIsInstance(c, ContadorOrigemDestino)

    def test_origem_destino_sem_portao_falha(self) -> None:
        with self.assertRaises(ErroDeConfiguracao):
            criar_contador(self._est(metodo="origem_destino"), Ocupacao(10))


if __name__ == "__main__":
    unittest.main()

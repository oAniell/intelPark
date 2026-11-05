import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from intelpark.ocupacao import Ocupacao, TipoEvento
from intelpark.persistencia import BaseDados, NovaExecucao
from intelpark.relogio import Relogio


def _nova(estacionamento: str = "bloco_h", ocupacao_inicial: int = 40) -> NovaExecucao:
    return NovaExecucao(
        estacionamento=estacionamento, nome_estacionamento="H", video="v.mp4",
        metodo="origem_destino", capacidade=60, ocupacao_inicial=ocupacao_inicial,
        parametros={"modelo": "yolov8n.pt"},
    )


class TestBaseDados(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / "teste.db"
        self.base = BaseDados(self.caminho)

    def tearDown(self) -> None:
        self.base.fechar()
        self.tmp.cleanup()

    def _execucao_com_eventos(self, tipos: list[TipoEvento], inicial: int = 40) -> int:
        exec_id = self.base.iniciar_execucao(_nova(ocupacao_inicial=inicial))
        ocupacao = Ocupacao(60, inicial)
        for i, tipo in enumerate(tipos):
            ev = ocupacao.registar(tipo, float(i), tracker_id=i)
            self.base.registar_evento(exec_id, "bloco_h", ev, 60, f"2026-08-27 18:00:{i:02d}")
        self.base.terminar_execucao(exec_id, "concluida")
        return exec_id

    def test_execucao_e_eventos_persistem_apos_reabrir(self) -> None:
        exec_id = self._execucao_com_eventos(
            [TipoEvento.ENTRADA, TipoEvento.ENTRADA, TipoEvento.SAIDA]
        )
        self.base.fechar()
        self.base = BaseDados(self.caminho)

        execucao = self.base.execucoes()[0]
        self.assertEqual(execucao["id"], exec_id)
        self.assertEqual(execucao["estado"], "concluida")
        self.assertEqual((execucao["entradas"], execucao["saidas"]), (2, 1))
        self.assertEqual(execucao["ocupacao_final"], 41)
        eventos = self.base.eventos(exec_id)
        self.assertEqual([e["ocupadas"] for e in eventos], [41, 42, 41])
        self.assertEqual(eventos[0]["instante"], "2026-08-27 18:00:00")

    def test_ocupacao_atual_usa_a_execucao_mais_recente(self) -> None:
        self._execucao_com_eventos([TipoEvento.ENTRADA])
        self._execucao_com_eventos([TipoEvento.SAIDA, TipoEvento.SAIDA], inicial=10)
        atual = self.base.ocupacao_atual()
        self.assertEqual(len(atual), 1)
        self.assertEqual((atual[0]["ocupadas"], atual[0]["livres"]), (8, 52))
        self.assertEqual(self.base.ultima_ocupacao("bloco_h"), 8)

    def test_execucao_sem_eventos_usa_ocupacao_inicial(self) -> None:
        self.base.iniciar_execucao(_nova(ocupacao_inicial=33))
        self.assertEqual(self.base.ultima_ocupacao("bloco_h"), 33)

    def test_estacionamento_desconhecido(self) -> None:
        self.assertIsNone(self.base.ultima_ocupacao("bloco_x"))

    def test_execucao_orfa_fica_interrompida(self) -> None:
        exec_id = self.base.iniciar_execucao(_nova())
        # Simula um processo que já morreu.
        self.base.conexao.execute("UPDATE execucoes SET pid = 999999 WHERE id = ?", (exec_id,))
        self.base.conexao.commit()
        self.base.fechar()
        self.base = BaseDados(self.caminho)
        self.assertEqual(self.base.execucoes()[0]["estado"], "interrompida")

    def test_execucao_do_proprio_processo_nao_e_orfa(self) -> None:
        self.base.iniciar_execucao(_nova())
        self.base.fechar()
        self.base = BaseDados(self.caminho)
        self.assertEqual(self.base.execucoes()[0]["estado"], "em_curso")

    def test_restricoes_do_esquema(self) -> None:
        exec_id = self.base.iniciar_execucao(_nova())
        with self.assertRaises(sqlite3.IntegrityError):
            self.base.conexao.execute(
                "INSERT INTO eventos (execucao_id, estacionamento, instante_video_s, tipo,"
                " ocupadas, livres, capacidade) VALUES (?, 'bloco_h', 0, 'outro', 0, 0, 60)",
                (exec_id,),
            )

    def test_base_mais_recente_que_o_codigo_falha(self) -> None:
        self.base.conexao.execute("PRAGMA user_version = 99")
        self.base.fechar()
        with self.assertRaises(RuntimeError):
            BaseDados(self.caminho)
        self.base = BaseDados(":memory:")


class TestRelogio(unittest.TestCase):
    def setUp(self) -> None:
        self.r = Relogio.de_textos([
            (0, "2026-08-27 18:00:00"),
            (600, "2026-08-27 18:10:00"),   # tempo real
            (1200, "2026-08-27 18:30:00"),  # 2x acelerado
        ])

    def test_interpola_dentro_dos_segmentos(self) -> None:
        self.assertEqual(self.r.texto(300), "2026-08-27 18:05:00")
        self.assertEqual(self.r.texto(900), "2026-08-27 18:20:00")

    def test_extrapola_com_o_ritmo_da_ponta(self) -> None:
        self.assertEqual(self.r.texto(1500), "2026-08-27 18:40:00")
        self.assertEqual(self.r.texto(-60), "2026-08-27 17:59:00")

    def test_um_so_ponto_assume_tempo_real(self) -> None:
        r = Relogio([(0.0, datetime(2026, 8, 27, 18))])
        self.assertEqual(r.texto(90), "2026-08-27 18:01:30")

    def test_relogio_a_andar_para_tras_falha(self) -> None:
        with self.assertRaises(ValueError):
            Relogio.de_textos([(0, "2026-08-27 18:00:00"), (60, "2026-08-27 17:00:00")])


if __name__ == "__main__":
    unittest.main()

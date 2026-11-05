import unittest

from intelpark.ocupacao import Ocupacao, TipoEvento


class TestOcupacao(unittest.TestCase):
    def test_entradas_e_saidas(self) -> None:
        o = Ocupacao(capacidade=10, ocupacao_inicial=3)
        o.registar(TipoEvento.ENTRADA, 1.0)
        o.registar(TipoEvento.ENTRADA, 2.0)
        o.registar(TipoEvento.SAIDA, 3.0)
        self.assertEqual((o.entradas, o.saidas, o.ocupadas, o.livres), (2, 1, 4, 6))
        self.assertEqual(len(o.eventos), 3)
        self.assertFalse(any(e.saturado for e in o.eventos))

    def test_nao_desce_abaixo_de_zero(self) -> None:
        o = Ocupacao(capacidade=10, ocupacao_inicial=0)
        ev = o.registar(TipoEvento.SAIDA, 1.0)
        self.assertEqual(o.ocupadas, 0)
        self.assertTrue(ev.saturado)
        self.assertEqual(o.saidas, 1)  # o evento conta na mesma

    def test_nao_ultrapassa_capacidade(self) -> None:
        o = Ocupacao(capacidade=2, ocupacao_inicial=2)
        ev = o.registar(TipoEvento.ENTRADA, 1.0)
        self.assertEqual((o.ocupadas, o.livres), (2, 0))
        self.assertTrue(ev.saturado)

    def test_valida_parametros(self) -> None:
        with self.assertRaises(ValueError):
            Ocupacao(capacidade=0)
        with self.assertRaises(ValueError):
            Ocupacao(capacidade=5, ocupacao_inicial=6)


if __name__ == "__main__":
    unittest.main()

"""Testes do status consolidado (intelpark.status)."""
from intelpark.status import StatusBloco, StatusGeral


def _bloco(chave: str, ocupadas: int, capacidade: int = 60, erro: str | None = None) -> StatusBloco:
    return StatusBloco(
        chave=chave, nome=f"Estacionamento {chave}", ocupadas=ocupadas,
        livres=capacidade - ocupadas, capacidade=capacidade, erro=erro,
    )


def test_bloco_com_erro_nao_aparece_como_vazio():
    bloco = _bloco("x", 0, erro="video nao encontrado")
    assert bloco.status_texto == "ERRO"
    assert bloco.to_dict()["erro"] == "video nao encontrado"


def test_totais_ignoram_blocos_com_erro():
    geral = StatusGeral(blocos=[_bloco("h", 40), _bloco("c", 0, erro="falhou")])
    assert geral.total_ocupadas == 40
    assert geral.total_capacidade == 60
    assert geral.total_livres == 20


def test_tabela_alinhada_com_nomes_longos():
    geral = StatusGeral(blocos=[_bloco("H", 40), _bloco("A/B (muito longo)", 10)])
    linhas = geral.formatar_console().splitlines()
    # as linhas da tabela têm o separador de colunas na mesma posição
    posicoes = {linha.index("│") for linha in linhas if "│" in linha}
    assert len(posicoes) == 1

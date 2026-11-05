"""Consulta e manutenção da base SQLite do IntelPark (Etapa 3).

Subcomandos:
    ocupacao            estado atual de cada estacionamento
    execucoes [-n N]    últimas execuções (processamentos de vídeo)
    eventos ID          eventos de uma execução
    importar CSV        importa um CSV de eventos de contar.py como execução

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\consultar_base.py ocupacao
    .\\.venv\\Scripts\\python.exe scripts\\consultar_base.py eventos 1
    .\\.venv\\Scripts\\python.exe scripts\\consultar_base.py importar output\\contagem\\corte_ch96_0s_origem_destino_eventos.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from intelpark.config import carregar_config
from intelpark.ocupacao import Evento, Ocupacao, TipoEvento
from intelpark.persistencia import BaseDados, NovaExecucao

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")


def _tabela(linhas: list[dict], colunas: list[str]) -> None:
    if not linhas:
        print("(vazio)")
        return
    larguras = {c: max(len(c), *(len(str(l.get(c, "") or "")) for l in linhas)) for c in colunas}
    print("  ".join(c.ljust(larguras[c]) for c in colunas))
    print("  ".join("-" * larguras[c] for c in colunas))
    for l in linhas:
        print("  ".join(str(l.get(c, "") if l.get(c) is not None else "").ljust(larguras[c])
                        for c in colunas))


def cmd_ocupacao(base: BaseDados, _: argparse.Namespace) -> int:
    linhas = base.ocupacao_atual()
    for l in linhas:
        l["taxa"] = f"{l['taxa']:.0%}"
    _tabela(linhas, ["estacionamento", "nome_estacionamento", "ocupadas", "livres",
                     "capacidade", "taxa", "ultimo_evento", "execucao_id", "estado"])
    return 0


def cmd_execucoes(base: BaseDados, args: argparse.Namespace) -> int:
    _tabela(base.execucoes(args.n), ["id", "estacionamento", "video", "metodo", "estado",
                                     "ocupacao_inicial", "entradas", "saidas",
                                     "ocupacao_final", "iniciada_em", "terminada_em"])
    return 0


def cmd_eventos(base: BaseDados, args: argparse.Namespace) -> int:
    _tabela(base.eventos(args.execucao), ["id", "instante", "instante_video_s", "tipo",
                                          "tracker_id", "ocupadas", "livres", "saturado"])
    return 0


def cmd_importar(base: BaseDados, args: argparse.Namespace) -> int:
    """Reaplica os eventos de um CSV, por ordem temporal, sobre a ocupação inicial.

    A ocupação de cada evento é recalculada (e não copiada do CSV) para que a
    ocupação inicial e a capacidade sejam as atuais da configuração.
    """
    config = carregar_config()
    est = config.ativo
    capacidade = est.exigir_capacidade()
    ocupacao_inicial = (
        args.ocupacao_inicial if args.ocupacao_inicial is not None else est.ocupacao_inicial
    )
    relogio = est.relogio

    with args.csv.open(encoding="utf-8") as f:
        brutos = sorted(csv.DictReader(f), key=lambda r: float(r["instante_s"]))

    metodo = "origem_destino" if "_origem_destino" in args.csv.stem else "linha"
    ocupacao = Ocupacao(capacidade=capacidade, ocupacao_inicial=ocupacao_inicial)
    execucao_id = base.iniciar_execucao(NovaExecucao(
        estacionamento=est.chave,
        nome_estacionamento=est.nome,
        video=est.video,
        metodo=metodo,
        capacidade=capacidade,
        ocupacao_inicial=ocupacao_inicial,
        parametros={"importado_de": args.csv.name},
    ))
    for r in brutos:
        tid = int(r["tracker_id"]) if r.get("tracker_id") else None
        ev: Evento = ocupacao.registar(TipoEvento(r["tipo"]), float(r["instante_s"]), tid)
        hora = relogio.texto(ev.instante_s) if relogio else None
        base.registar_evento(execucao_id, est.chave, ev, capacidade, hora)
    base.terminar_execucao(execucao_id, "concluida")

    print(
        f"Execução #{execucao_id}: {len(brutos)} eventos importados de {args.csv.name} "
        f"({ocupacao.entradas} entradas, {ocupacao.saidas} saídas, "
        f"ocupação {ocupacao_inicial} -> {ocupacao.ocupadas})"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = analisador.add_subparsers(dest="comando", required=True)
    sub.add_parser("ocupacao", help="Estado atual de cada estacionamento.")
    p = sub.add_parser("execucoes", help="Últimas execuções.")
    p.add_argument("-n", type=int, default=20)
    p = sub.add_parser("eventos", help="Eventos de uma execução.")
    p.add_argument("execucao", type=int)
    p = sub.add_parser("importar", help="Importa um CSV de eventos de contar.py.")
    p.add_argument("csv", type=Path)
    p.add_argument("--ocupacao-inicial", type=int)
    args = analisador.parse_args(argv)

    comandos = {
        "ocupacao": cmd_ocupacao, "execucoes": cmd_execucoes,
        "eventos": cmd_eventos, "importar": cmd_importar,
    }
    with BaseDados(carregar_config().caminho_sqlite) as base:
        return comandos[args.comando](base, args)


if __name__ == "__main__":
    sys.exit(main())

"""Orquestrador — processa todos os estacionamentos em paralelo.

Lanca um processo por bloco (bloco_h, bloco_ab, bloco_c), cada um rodando o
pipeline de contagem do contar.py de forma independente. Usamos subprocess
(processos, nao threads) porque a inferencia YOLO e CPU-bound e o GIL do
Python serializaria threads.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\start_cameras.py
    .\\.venv\\Scripts\\python.exe scripts\\start_cameras.py --inicio 30 --duracao 60
    .\\.venv\\Scripts\\python.exe scripts\\start_cameras.py --com-video
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
import sys
import time
from pathlib import Path

from intelpark.config import RAIZ_PROJETO, carregar_config
from intelpark.status import StatusBloco, StatusGeral

# Regioes de recorte (x1 y1 x2 y2) por bloco, descobertas na calibracao.
# None = processar o frame inteiro. Migrar para o config quando o painel ao
# vivo entrar (cada camera tera seu recorte no TOML).
RECORTES: dict[str, tuple[int, int, int, int] | None] = {
    "bloco_h":  None,
    "bloco_ab": None,
    "bloco_c":  (1000, 0, 1920, 480),
}


def ler_csv_eventos(caminho: Path) -> tuple[int, int, int]:
    """Lê o CSV de eventos e retorna (entradas, saidas, ocupacao_final)."""
    if not caminho.exists():
        return 0, 0, 0
    entradas = 0
    saidas = 0
    ocupadas = 0
    with caminho.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row["tipo"] == "entrada":
                entradas += 1
                ocupadas = int(row["ocupadas"])
            elif row["tipo"] == "saida":
                saidas += 1
                ocupadas = int(row["ocupadas"])
    return entradas, saidas, ocupadas


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("--inicio", type=float, default=0.0, help="Inicio do trecho (s).")
    analisador.add_argument("--duracao", type=float, default=0.0, help="Duracao (s); 0 = video inteiro.")
    analisador.add_argument("--com-video", action="store_true", help="Gravar video anotado de cada bloco.")
    args = analisador.parse_args(argv)

    config = carregar_config()
    python = sys.executable
    env = {**os.environ, "PYTHONPATH": "src"}

    print("\n🚀 Iniciando processamento dos estacionamentos...\n")
    processos = []
    for chave in config.estacionamentos:
        cmd = [python, str(RAIZ_PROJETO / "scripts" / "contar.py"),
               "--estacionamento", chave,
               "--inicio", str(args.inicio),
               "--duracao", str(args.duracao)]
        if not args.com_video:
            cmd.append("--sem-video")
        recorte = RECORTES.get(chave)
        if recorte:
            cmd += ["--recorte", *[str(v) for v in recorte]]
        print(f"  -> {chave}: {' '.join(cmd[1:])}")
        processos.append((chave, subprocess.Popen(cmd, env=env, cwd=RAIZ_PROJETO)))

    inicio = time.perf_counter()
    falhas = []
    for chave, proc in processos:
        proc.wait()
        if proc.returncode != 0:
            falhas.append(chave)
    decorrido = time.perf_counter() - inicio

    print(f"\n⏱️  {len(processos)} câmeras processadas em {decorrido:.0f}s\n")
    if falhas:
        print(f"  ⚠️  Falharam: {', '.join(falhas)}\n")

    # Montar o status consolidado
    status_blocos = []
    for chave, est in config.estacionamentos.items():
        csv_path = RAIZ_PROJETO / "output" / "contagem" / f"{est.video.rsplit('.', 1)[0]}_{int(args.inicio)}s_origem_destino_eventos.csv"
        entradas, saidas, ocupadas = ler_csv_eventos(csv_path)
        livres = est.capacidade_total - ocupadas
        status_blocos.append(StatusBloco(
            chave=chave,
            nome=est.nome,
            ocupadas=ocupadas,
            livres=livres,
            capacidade=est.capacidade_total,
            entradas=entradas,
            saidas=saidas,
        ))

    status_geral = StatusGeral(blocos=status_blocos)

    # Exibir no console
    print(status_geral.formatar_console())
    print()

    # Salvar JSON para o banco de dados / API
    json_path = RAIZ_PROJETO / "output" / "status.json"
    json_path.write_text(status_geral.to_json(), encoding="utf-8")
    print(f"💾 Status salvo em: {json_path.relative_to(RAIZ_PROJETO)}\n")

    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
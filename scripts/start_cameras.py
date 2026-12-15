"""Orquestrador — processa todos os estacionamentos em paralelo.

Lanca um processo por bloco (bloco_h, bloco_ab, bloco_c), cada um rodando o
pipeline de contagem do contar.py de forma independente. Usamos subprocess
(processos, nao threads) porque a inferencia YOLO e CPU-bound e o GIL do
Python serializaria threads.

Cada contar.py grava o seu resumo final em output/status/<bloco>.json (e o
log em output/status/<bloco>.log); no fim o orquestrador junta esses resumos
num status consolidado em output/status.json.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\start_cameras.py
    .\\.venv\\Scripts\\python.exe scripts\\start_cameras.py --inicio 30 --duracao 60
    .\\.venv\\Scripts\\python.exe scripts\\start_cameras.py --com-video
"""
from __future__ import annotations

import argparse
import json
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
    "bloco_c":  (1240, 80, 1920, 760),  # faixa da direita (linha y=310)
}

DIR_RESUMOS = RAIZ_PROJETO / "output" / "status"


def ultima_linha_util(caminho: Path) -> str:
    """Ultima linha nao vazia do log de um bloco (normalmente a mensagem de erro)."""
    if not caminho.exists():
        return "sem log"
    linhas = caminho.read_text(encoding="utf-8", errors="replace").splitlines()
    linhas = [linha.strip() for linha in linhas if linha.strip()]
    return linhas[-1] if linhas else "terminou sem mensagem"


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("--inicio", type=float, default=0.0, help="Inicio do trecho (s).")
    analisador.add_argument("--duracao", type=float, default=0.0, help="Duracao (s); 0 = video inteiro.")
    analisador.add_argument("--com-video", action="store_true", help="Gravar video anotado de cada bloco.")
    args = analisador.parse_args(argv)

    config = carregar_config()
    python = sys.executable
    env = {**os.environ, "PYTHONPATH": "src", "PYTHONIOENCODING": "utf-8"}
    DIR_RESUMOS.mkdir(parents=True, exist_ok=True)

    print("\n🚀 Iniciando processamento dos estacionamentos...\n")
    processos = []
    for chave in config.estacionamentos:
        resumo = DIR_RESUMOS / f"{chave}.json"
        log = DIR_RESUMOS / f"{chave}.log"
        resumo.unlink(missing_ok=True)  # nao reaproveitar o resultado de uma execucao antiga
        cmd = [python, str(RAIZ_PROJETO / "scripts" / "contar.py"),
               "--estacionamento", chave,
               "--inicio", str(args.inicio),
               "--duracao", str(args.duracao),
               "--resumo-json", str(resumo)]
        if not args.com_video:
            cmd.append("--sem-video")
        recorte = RECORTES.get(chave)
        if recorte:
            cmd += ["--recorte", *[str(v) for v in recorte]]
        print(f"  -> {chave}  (log: {log.relative_to(RAIZ_PROJETO)})")
        arquivo_log = log.open("w", encoding="utf-8")
        proc = subprocess.Popen(
            cmd, env=env, cwd=RAIZ_PROJETO, stdout=arquivo_log, stderr=subprocess.STDOUT
        )
        processos.append((chave, proc, arquivo_log))

    inicio = time.perf_counter()
    falhas = []
    for chave, proc, arquivo_log in processos:
        proc.wait()
        arquivo_log.close()
        if proc.returncode != 0:
            falhas.append(chave)
    decorrido = time.perf_counter() - inicio

    print(f"\n⏱️  {len(processos)} câmeras processadas em {decorrido:.0f}s\n")

    # Montar o status consolidado a partir do resumo que cada contar.py gravou
    status_blocos = []
    for chave, est in config.estacionamentos.items():
        resumo = DIR_RESUMOS / f"{chave}.json"
        if chave in falhas or not resumo.exists():
            erro = ultima_linha_util(DIR_RESUMOS / f"{chave}.log")
            print(f"  ❌ {chave}: {erro}")
            status_blocos.append(StatusBloco(
                chave=chave, nome=est.nome, ocupadas=0, livres=0,
                capacidade=est.capacidade_total, erro=erro,
            ))
            continue
        dados = json.loads(resumo.read_text(encoding="utf-8"))
        status_blocos.append(StatusBloco(
            chave=chave,
            nome=est.nome,
            ocupadas=dados["ocupadas"],
            livres=dados["livres"],
            capacidade=dados["capacidade"],
            entradas=dados["entradas"],
            saidas=dados["saidas"],
        ))
    if falhas:
        print()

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

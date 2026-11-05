"""Verificação do ambiente do IntelPark.

Script de diagnóstico da Etapa 0. Confirma que o interpretador, as
dependências, os diretórios e a configuração estão no estado esperado antes de
avançar para a deteção de veículos.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\check_env.py
    .\\.venv\\Scripts\\python.exe scripts\\check_env.py --etapa 1

Código de saída 0 quando o ambiente está pronto para a etapa indicada; 1 caso
contrário. Dependências de etapas posteriores à pedida são reportadas como
pendências, não como falhas.
"""

from __future__ import annotations

import argparse
import importlib.metadata as metadata
import os
import platform
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]

# O console do Windows usa por omissão uma codepage legada (cp850/cp1252), que
# estropia os acentos. Forçar UTF-8 na saída evita isso sem afetar quem já corre
# num terminal UTF-8.
for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

OK = "[ ok ]"
AVISO = "[aviso]"
FALHA = "[falha]"

# Dependências por etapa do plano. Uma dependência é tratada como obrigatória
# quando a sua etapa é menor ou igual à etapa que se está a verificar; caso
# contrário é só uma pendência informativa.
#
# (módulo importável, nome da distribuição, etapa em que passa a ser necessária)
DEPENDENCIAS = [
    ("numpy", "numpy", 1),
    ("cv2", "opencv-python", 1),
    ("torch", "torch", 1),
    ("ultralytics", "ultralytics", 1),
    ("supervision", "supervision", 2),
    ("lap", "lap", 2),  # usado pelo ByteTrack do ultralytics
    ("pandas", "pandas", 4),
    ("plotly", "plotly", 4),
    ("streamlit", "streamlit", 4),
    ("langchain", "langchain", 5),
]

NOMES_ETAPAS = {
    0: "preparar o projeto",
    1: "deteção de veículos",
    2: "rastreamento e contagem",
    3: "persistência com SQLite",
    4: "dashboard operacional",
    5: "assistente de consultas",
    6: "integração e demonstração",
}

DIRETORIOS = ["src", "scripts", "config", "videos", "data", "output"]


class Relatorio:
    """Acumula resultados e decide o código de saída."""

    def __init__(self) -> None:
        self.falhas: list[str] = []
        self.avisos: list[str] = []

    def ok(self, mensagem: str) -> None:
        print(f"  {OK} {mensagem}")

    def aviso(self, mensagem: str) -> None:
        print(f"  {AVISO} {mensagem}")
        self.avisos.append(mensagem)

    def falha(self, mensagem: str) -> None:
        print(f"  {FALHA} {mensagem}")
        self.falhas.append(mensagem)


def secao(titulo: str) -> None:
    print(f"\n{titulo}")
    print("-" * len(titulo))


def verificar_interpretador(rel: Relatorio) -> None:
    secao("Interpretador")
    rel.ok(f"Python {platform.python_version()} ({platform.machine()})")
    print(f"         {sys.executable}")

    if sys.version_info < (3, 11):
        rel.falha(
            f"Python {platform.python_version()} é anterior a 3.11; o projeto "
            "usa tomllib da biblioteca padrão."
        )

    # Um venv tem sys.prefix diferente de sys.base_prefix.
    em_venv = sys.prefix != sys.base_prefix
    esperado = RAIZ / ".venv"
    if not em_venv:
        rel.falha(
            "A correr fora de um ambiente virtual. Ative o venv do projeto:\n"
            "           .\\.venv\\Scripts\\Activate.ps1"
        )
    elif Path(sys.prefix).resolve() != esperado.resolve():
        rel.aviso(f"Venv ativo ({sys.prefix}) não é o do projeto ({esperado}).")
    else:
        rel.ok("Ambiente virtual do projeto ativo")


def verificar_dependencias(rel: Relatorio, etapa_alvo: int) -> None:
    secao("Dependências")
    for modulo, distribuicao, etapa_dep in DEPENDENCIAS:
        obrigatoria = etapa_dep <= etapa_alvo
        try:
            __import__(modulo)
        except ImportError:
            alvo = rel.falha if obrigatoria else rel.aviso
            alvo(f"{distribuicao} não instalada — necessária na Etapa {etapa_dep}")
            continue

        try:
            versao = metadata.version(distribuicao)
        except metadata.PackageNotFoundError:
            versao = "versão desconhecida"
        rel.ok(f"{distribuicao} {versao}")

    try:
        import intelpark

        rel.ok(f"intelpark {intelpark.__version__} (pacote do projeto importável)")
    except ImportError:
        rel.falha(
            "O pacote 'intelpark' não é importável. Instale o projeto em modo "
            "editável:\n           .\\.venv\\Scripts\\python.exe -m pip install -e ."
        )


def verificar_hardware(rel: Relatorio) -> None:
    secao("Hardware de inferência")
    rel.ok(f"CPUs lógicas disponíveis: {os.cpu_count()}")

    try:
        import torch
    except ImportError:
        rel.aviso("torch não instalado; não é possível verificar o dispositivo.")
        return

    rel.ok(f"torch {torch.__version__}, threads: {torch.get_num_threads()}")

    if torch.cuda.is_available():
        rel.ok(f"CUDA disponível: {torch.cuda.get_device_name(0)}")
    else:
        # Esperado nesta máquina: Radeon 840M integrada, sem CUDA.
        rel.ok(
            "Sem CUDA — inferência em CPU (esperado nesta máquina). "
            "Usar yolov8n e amostragem de frames."
        )


def verificar_diretorios(rel: Relatorio) -> None:
    secao("Estrutura de diretórios")
    for nome in DIRETORIOS:
        caminho = RAIZ / nome
        if caminho.is_dir():
            rel.ok(f"{nome}/")
        else:
            rel.falha(f"{nome}/ não existe")


def verificar_configuracao(rel: Relatorio, etapa_alvo: int) -> None:
    secao("Configuração")
    try:
        from intelpark.config import ErroDeConfiguracao, carregar_config
    except ImportError:
        rel.aviso("Pacote 'intelpark' indisponível; configuração não verificada.")
        return

    try:
        config = carregar_config()
    except ErroDeConfiguracao as exc:
        rel.falha(f"{exc}")
        return

    rel.ok(f"Carregada de {config.origem.relative_to(RAIZ)}")
    rel.ok(
        f"Estacionamentos definidos: {len(config.estacionamentos)} "
        f"(ativo: {config.ativo.nome})"
    )
    rel.ok(
        f"Deteção: {config.deteccao.modelo} em {config.deteccao.device}, "
        f"1 em cada {config.deteccao.amostragem_frames} frames"
    )

    est = config.ativo

    # A capacidade só é indispensável a partir da Etapa 3, quando se passa a
    # calcular vagas livres e a persistir ocupação.
    if not est.capacidade_definida:
        alvo = rel.falha if etapa_alvo >= 3 else rel.aviso
        alvo(
            f"Capacidade total de '{est.nome}' ainda por definir "
            "(contar as vagas no local)."
        )
    else:
        rel.ok(f"Capacidade de '{est.nome}': {est.capacidade_total} vagas")

    # A linha virtual só é indispensável a partir da Etapa 2, quando começa a
    # contagem de cruzamentos. A Etapa 1 é só deteção.
    if not est.linha.calibrada:
        alvo = rel.falha if etapa_alvo >= 2 else rel.aviso
        alvo(
            f"Linha virtual de '{est.nome}' ainda por calibrar "
            "(precisa de um frame do vídeo)."
        )
    else:
        rel.ok(
            f"Linha virtual: {est.linha.inicio} -> {est.linha.fim} "
            f"(sentido {est.linha.sentido})"
        )


def verificar_videos(rel: Relatorio, etapa_alvo: int) -> None:
    secao("Vídeos")
    # A partir da Etapa 1 não há nada a processar sem gravações: passa a bloqueio.
    exigidos = etapa_alvo >= 1
    # Se a configuração não estiver legível, cai no diretório por omissão: esta
    # verificação é informativa e não deve mascarar o erro já reportado acima.
    dir_video = RAIZ / "videos"
    try:
        from intelpark.config import carregar_config
    except ImportError:
        pass
    else:
        try:
            dir_video = carregar_config().dir_video
        except Exception:  # noqa: BLE001 — erro já reportado em verificar_configuracao
            pass

    if not dir_video.is_dir():
        rel.falha(f"{dir_video} não existe")
        return

    extensoes = {".mp4", ".avi", ".mkv", ".mov", ".dav", ".wmv", ".asf"}
    encontrados = sorted(
        p for p in dir_video.rglob("*") if p.suffix.lower() in extensoes
    )
    if not encontrados:
        alvo = rel.falha if exigidos else rel.aviso
        alvo(
            f"Nenhum vídeo em {dir_video.relative_to(RAIZ)}/ — copiar as gravações "
            "da pasta partilhada do professor antes da Etapa 1."
        )
        return

    for video in encontrados:
        tamanho = video.stat().st_size / (1024 * 1024)
        rel.ok(f"{video.relative_to(dir_video)} ({tamanho:.1f} MB)")


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(
        description=(
            "Verifica se o ambiente está pronto para uma determinada etapa do "
            "plano do IntelPark."
        )
    )
    analisador.add_argument(
        "--etapa",
        type=int,
        default=0,
        choices=sorted(NOMES_ETAPAS),
        help=(
            "Etapa do plano a validar. Dependências de etapas posteriores são "
            "reportadas como pendências, não como falhas. Omissão: 0."
        ),
    )
    args = analisador.parse_args(argv)
    etapa = args.etapa

    print("=" * 68)
    print(f"IntelPark — verificação do ambiente para a Etapa {etapa} "
          f"({NOMES_ETAPAS[etapa]})")
    print(f"Raiz do projeto: {RAIZ}")
    print("=" * 68)

    rel = Relatorio()
    verificar_interpretador(rel)
    verificar_dependencias(rel, etapa)
    verificar_hardware(rel)
    verificar_diretorios(rel)
    verificar_configuracao(rel, etapa)
    verificar_videos(rel, etapa)

    secao("Resumo")
    if rel.falhas:
        print(f"  {len(rel.falhas)} problema(s) bloqueiam a Etapa {etapa}:")
        for item in rel.falhas:
            print(f"    - {item.splitlines()[0]}")
    else:
        print(f"  Ambiente pronto para a Etapa {etapa} ({NOMES_ETAPAS[etapa]}).")

    if rel.avisos:
        print(f"\n  {len(rel.avisos)} pendência(s) conhecida(s):")
        for item in rel.avisos:
            print(f"    - {item.splitlines()[0]}")

    print()
    return 1 if rel.falhas else 0


if __name__ == "__main__":
    sys.exit(main())

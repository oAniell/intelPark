"""Inspeção das gravações: metadados e frames de amostra.

Para cada vídeo em ``videos/`` imprime resolução, fps, duração e codec, e grava
alguns frames espaçados uniformemente em ``output/frames/<video>/``. Esses
frames servem para escolher o vídeo de teste (Etapa 1) e para calibrar a linha
virtual (Etapa 2).

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\inspecionar_videos.py
    .\\.venv\\Scripts\\python.exe scripts\\inspecionar_videos.py --frames 8 corte_ch87.mp4
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2

RAIZ = Path(__file__).resolve().parents[1]
EXTENSOES = {".mp4", ".avi", ".mkv", ".mov", ".dav", ".wmv", ".asf"}

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")


def _formatar_duracao(segundos: float) -> str:
    minutos, seg = divmod(int(segundos), 60)
    horas, minutos = divmod(minutos, 60)
    return f"{horas:d}:{minutos:02d}:{seg:02d}"


def inspecionar(video: Path, n_frames: int, destino: Path) -> None:
    captura = cv2.VideoCapture(str(video))
    if not captura.isOpened():
        print(f"{video.name}: não foi possível abrir")
        return

    try:
        fps = captura.get(cv2.CAP_PROP_FPS) or 0.0
        total = int(captura.get(cv2.CAP_PROP_FRAME_COUNT))
        largura = int(captura.get(cv2.CAP_PROP_FRAME_WIDTH))
        altura = int(captura.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fourcc = int(captura.get(cv2.CAP_PROP_FOURCC))
        codec = fourcc.to_bytes(4, "little").decode("ascii", errors="replace")
        duracao = total / fps if fps else 0.0

        print(
            f"{video.name}: {largura}x{altura}, {fps:.2f} fps, {total} frames, "
            f"{_formatar_duracao(duracao)}, codec {codec}"
        )

        if n_frames <= 0 or total <= 0:
            return

        pasta = destino / video.stem
        pasta.mkdir(parents=True, exist_ok=True)
        passo = total / (n_frames + 1)
        for i in range(1, n_frames + 1):
            indice = int(i * passo)
            captura.set(cv2.CAP_PROP_POS_FRAMES, indice)
            ok, frame = captura.read()
            if not ok:
                print(f"    frame {indice}: falha na leitura")
                continue
            instante = _formatar_duracao(indice / fps if fps else 0).replace(":", "-")
            caminho = pasta / f"{video.stem}_{instante}_f{indice}.jpg"
            cv2.imwrite(str(caminho), frame)
        print(f"    {n_frames} frames em {pasta.relative_to(RAIZ)}")
    finally:
        captura.release()


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument(
        "videos", nargs="*", help="Ficheiros em videos/ (omissão: todos)."
    )
    analisador.add_argument(
        "--frames", type=int, default=4, help="Frames de amostra por vídeo (0 = só metadados)."
    )
    args = analisador.parse_args(argv)

    dir_video = RAIZ / "videos"
    if args.videos:
        alvos = [dir_video / nome for nome in args.videos]
    else:
        alvos = sorted(p for p in dir_video.iterdir() if p.suffix.lower() in EXTENSOES)

    if not alvos:
        print(f"Nenhum vídeo em {dir_video}")
        return 1

    destino = RAIZ / "output" / "frames"
    for video in alvos:
        if not video.is_file():
            print(f"{video.name}: não encontrado")
            continue
        inspecionar(video, args.frames, destino)
    return 0


if __name__ == "__main__":
    sys.exit(main())

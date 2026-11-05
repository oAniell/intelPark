"""Mapa de movimento de veículos ao longo de uma gravação.

Amostra o vídeo a intervalos regulares. Em cada amostra lê dois frames
próximos, calcula a diferença entre eles e mantém só o movimento que cai dentro
de caixas de veículos detetadas pelo YOLO — assim pessoas, árvores e ruído de
imagem ficam de fora.

Produz, em ``output/movimento/``:
  * ``<video>_mapa.jpg`` — mapa de calor sobre um frame: onde os veículos
    circulam. Serve para escolher a câmara e posicionar a linha virtual.
  * ``<video>_atividade.csv`` — instante e quantidade de movimento em cada
    amostra. Serve para encontrar trechos com cruzamentos e validar a contagem.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\mapa_movimento.py corte_ch96.mp4
    .\\.venv\\Scripts\\python.exe scripts\\mapa_movimento.py --passo 5 corte_ch96.mp4 corte_ch98.mp4
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from intelpark.config import RAIZ_PROJETO, Deteccao, ErroDeConfiguracao, carregar_config
from intelpark.deteccao import DetectorVeiculos, info_video

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

# Abaixo disto a diferença entre frames é ruído de compressão/iluminação.
LIMIAR_DIFERENCA = 25
# Fração mínima de pixels em movimento numa caixa para a considerar em movimento.
FRACAO_MINIMA = 0.15


def _par_de_frames(
    captura: cv2.VideoCapture, indice: int, intervalo: int
) -> tuple[np.ndarray, np.ndarray] | None:
    captura.set(cv2.CAP_PROP_POS_FRAMES, indice)
    ok, a = captura.read()
    if not ok:
        return None
    for _ in range(intervalo - 1):
        if not captura.grab():
            return None
    ok, b = captura.read()
    return (a, b) if ok else None


def mapear(video: Path, detector: DetectorVeiculos, passo_s: float, destino: Path) -> None:
    info = info_video(video)
    intervalo = max(1, round(info.fps * 0.5))  # frames a ~0,5 s de distância
    passo = max(1, round(info.fps * passo_s))

    calor = np.zeros((info.altura, info.largura), dtype=np.float32)
    fundo: np.ndarray | None = None
    linhas_csv: list[tuple[float, int, int]] = []

    captura = cv2.VideoCapture(str(video))
    inicio = time.perf_counter()
    try:
        for indice in range(0, info.total_frames - intervalo, passo):
            par = _par_de_frames(captura, indice, intervalo)
            if par is None:
                break
            a, b = par
            if fundo is None:
                fundo = a.copy()

            ga = cv2.GaussianBlur(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), (5, 5), 0)
            gb = cv2.GaussianBlur(cv2.cvtColor(b, cv2.COLOR_BGR2GRAY), (5, 5), 0)
            movimento = cv2.absdiff(ga, gb) > LIMIAR_DIFERENCA

            det = detector.detectar(a)
            em_movimento = 0
            for x1, y1, x2, y2 in det.xyxy.astype(int):
                regiao = movimento[y1:y2, x1:x2]
                if regiao.size and regiao.mean() >= FRACAO_MINIMA:
                    em_movimento += 1
                    calor[y1:y2, x1:x2] += regiao

            linhas_csv.append((indice / info.fps, len(det), em_movimento))
    finally:
        captura.release()

    if fundo is None:
        print(f"{video.name}: nenhum frame lido")
        return

    destino.mkdir(parents=True, exist_ok=True)

    # Mapa: escala logarítmica para que corredores com pouco tráfego apareçam.
    norma = np.log1p(calor)
    if norma.max() > 0:
        norma /= norma.max()
    cores = cv2.applyColorMap((norma * 255).astype(np.uint8), cv2.COLORMAP_JET)
    mascara = (norma > 0.05)[..., None]
    mapa = np.where(mascara, cv2.addWeighted(fundo, 0.4, cores, 0.6, 0), fundo)
    cv2.imwrite(str(destino / f"{video.stem}_mapa.jpg"), mapa)

    with (destino / f"{video.stem}_atividade.csv").open("w", newline="", encoding="utf-8") as f:
        escritor = csv.writer(f)
        escritor.writerow(["instante_s", "veiculos", "veiculos_em_movimento"])
        escritor.writerows((f"{t:.1f}", n, m) for t, n, m in linhas_csv)

    amostras_ativas = [t for t, _, m in linhas_csv if m]
    print(
        f"{video.name}: {len(linhas_csv)} amostras em {time.perf_counter() - inicio:.0f}s | "
        f"com veículos em movimento: {len(amostras_ativas)} "
        f"({100 * len(amostras_ativas) / max(1, len(linhas_csv)):.0f}%)"
    )


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("videos", nargs="*", help="Ficheiros em videos/ (omissão: todos).")
    analisador.add_argument("--passo", type=float, default=5.0, help="Segundos entre amostras.")
    args = analisador.parse_args(argv)

    try:
        cfg = carregar_config().deteccao
    except ErroDeConfiguracao:
        cfg = Deteccao()

    dir_video = RAIZ_PROJETO / "videos"
    alvos = [dir_video / v for v in args.videos] or sorted(dir_video.glob("*.mp4"))
    detector = DetectorVeiculos(cfg)
    destino = RAIZ_PROJETO / "output" / "movimento"
    for video in alvos:
        mapear(video, detector, args.passo, destino)
    return 0


if __name__ == "__main__":
    sys.exit(main())

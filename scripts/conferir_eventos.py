"""Folhas de conferência dos eventos de contagem.

Para cada evento de um CSV gerado por ``contar.py`` recorta a região da linha
virtual em três instantes (antes, no cruzamento, depois) e junta tudo em folhas
JPG. Permite validar entradas/saídas olhando para imagens em vez de rever a
gravação inteira: cada linha da folha deve mostrar um veículo a atravessar a
linha amarela no sentido indicado.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\conferir_eventos.py output\\contagem\\corte_ch96_0s_eventos.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import cv2
import numpy as np

from intelpark.config import RAIZ_PROJETO, carregar_config

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

DESVIOS_S = (-1.5, 0.0, 1.5)
LARGURA_MINIATURA = 480
EVENTOS_POR_FOLHA = 12


def _recorte(pontos: list[tuple[int, int]], w: int, h: int) -> tuple[int, int, int, int]:
    """Janela à volta da linha/zona, com margem, limitada ao frame."""
    xs = [p[0] for p in pontos]
    ys = [p[1] for p in pontos]
    margem_x = max(150, (max(xs) - min(xs)) // 2)
    x1, x2 = max(0, min(xs) - margem_x), min(w, max(xs) + margem_x)
    y1, y2 = max(0, min(ys) - 100), min(h, max(ys) + 250)
    return x1, y1, x2, y2


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("csv", type=Path, help="CSV de eventos gerado por contar.py.")
    analisador.add_argument("--video", help="Vídeo (omissão: o do estacionamento ativo).")
    args = analisador.parse_args(argv)

    config = carregar_config()
    est = config.ativo
    # Os CSV de origem/destino têm o método no nome (ver contar.py).
    origem_destino = "_origem_destino" in args.csv.stem
    if origem_destino:
        geometria = [tuple(p) for p in est.exigir_portao()]
    else:
        geometria = [est.linha.inicio, est.linha.fim]
    video = config.dir_video / args.video if args.video else config.caminho_video()

    with args.csv.open(encoding="utf-8") as f:
        eventos = list(csv.DictReader(f))
    if not eventos:
        print("Sem eventos no CSV.")
        return 0

    captura = cv2.VideoCapture(str(video))
    w = int(captura.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(captura.get(cv2.CAP_PROP_FRAME_HEIGHT))
    x1, y1, x2, y2 = _recorte(geometria, w, h)
    poligono = np.array(geometria, np.int32).reshape(-1, 1, 2)
    escala = LARGURA_MINIATURA / (x2 - x1)
    altura_mini = int((y2 - y1) * escala)

    linhas_img: list[np.ndarray] = []
    for n, ev in enumerate(eventos, 1):
        t = float(ev["instante_s"])
        miniaturas = []
        # Origem/destino: a entrada leva o instante em que o veículo apareceu e
        # a saída o instante em que desapareceu, por isso olha-se para depois
        # e para antes, respetivamente.
        desvios = DESVIOS_S
        if origem_destino:
            desvios = (0.0, 1.5, 3.0) if ev["tipo"] == "entrada" else (-3.0, -1.5, 0.0)
        for desvio in desvios:
            captura.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t + desvio) * 1000)
            ok, frame = captura.read()
            if not ok:
                frame = np.zeros((h, w, 3), np.uint8)
            cv2.polylines(frame, [poligono], origem_destino, (0, 255, 255), 2)
            mini = cv2.resize(frame[y1:y2, x1:x2], (LARGURA_MINIATURA, altura_mini))
            cv2.putText(mini, f"{desvio:+.1f}s", (8, altura_mini - 10),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            miniaturas.append(mini)

        cor = (0, 200, 0) if ev["tipo"] == "entrada" else (0, 0, 230)
        rotulo = np.full((altura_mini, 220, 3), 30, np.uint8)
        for i, texto in enumerate(
            [f"#{n}", ev["tipo"].upper(), ev["instante"], f"id {ev['tracker_id']}"]
        ):
            cv2.putText(rotulo, texto, (10, 35 + i * 35), cv2.FONT_HERSHEY_SIMPLEX,
                        0.8, cor if i == 1 else (230, 230, 230), 2)
        linhas_img.append(np.hstack([rotulo, *miniaturas]))
    captura.release()

    destino = args.csv.resolve().with_name(args.csv.stem.replace("_eventos", "") + "_conferencia")
    destino.mkdir(parents=True, exist_ok=True)
    for pagina, inicio in enumerate(range(0, len(linhas_img), EVENTOS_POR_FOLHA), 1):
        folha = np.vstack(linhas_img[inicio:inicio + EVENTOS_POR_FOLHA])
        caminho = destino / f"folha_{pagina:02d}.jpg"
        cv2.imwrite(str(caminho), folha)
        print(caminho.relative_to(RAIZ_PROJETO))
    print(f"{len(eventos)} eventos em {pagina} folha(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

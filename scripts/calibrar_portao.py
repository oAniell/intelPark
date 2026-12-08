from __future__ import annotations

import argparse
import sys

import cv2
import numpy as np

from intelpark.config import RAIZ_PROJETO, carregar_config

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

JANELA = "IntelPark - calibrar portao (clique nos vertices, Enter confirma, z desfaz, r recomeca)"
COR = (0, 255, 255)
Ponto = tuple[int, int]


def formatar_toml(chave: str, pontos: list[Ponto]) -> str:
    lista = ", ".join(f"[{x}, {y}]" for x, y in pontos)
    return f"[estacionamentos.{chave}.portao]\npoligono = [{lista}]"


def desenhar(base: np.ndarray, pontos: list[Ponto]) -> np.ndarray:
    tela = base.copy()
    if len(pontos) >= 3:
        camada = tela.copy()
        cv2.fillPoly(camada, [np.array(pontos, np.int32)], COR)
        tela = cv2.addWeighted(camada, 0.25, tela, 0.75, 0)
    if len(pontos) >= 2:
        cv2.polylines(tela, [np.array(pontos, np.int32).reshape(-1, 1, 2)], len(pontos) >= 3, COR, 3)
    for i, (x, y) in enumerate(pontos, 1):
        cv2.circle(tela, (x, y), 8, COR, -1)
        cv2.putText(tela, str(i), (x + 12, y - 12), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2)
    return tela


def gravar_imagem(caminho, imagem: np.ndarray) -> None:
    # imencode + tofile: o cv2.imwrite falha em silêncio com acentos no Windows.
    ok, buffer = cv2.imencode(".jpg", imagem)
    if ok:
        buffer.tofile(str(caminho))


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description="Calibração interativa da zona do portão.")
    analisador.add_argument("--instante", type=float, default=0.0, help="Instante do frame (s).")
    analisador.add_argument("--sem-mapa", action="store_true", help="Usar o frame, não o mapa.")
    args = analisador.parse_args(argv)

    config = carregar_config()
    est = config.ativo
    video = config.caminho_video()
    mapa = RAIZ_PROJETO / "output" / "movimento" / f"{video.stem}_mapa.jpg"

    if mapa.is_file() and not args.sem_mapa:
        base = cv2.imdecode(np.fromfile(str(mapa), np.uint8), cv2.IMREAD_COLOR)
        print(f"Fundo: mapa de movimento {mapa.relative_to(RAIZ_PROJETO)}")
    else:
        captura = cv2.VideoCapture(str(video))
        captura.set(cv2.CAP_PROP_POS_MSEC, args.instante * 1000)
        ok, base = captura.read()
        captura.release()
        if not ok:
            print(f"Não foi possível ler o frame em {args.instante}s de {video.name}")
            return 1
        print(f"Fundo: frame em {args.instante:.0f}s de {video.name}")

    pontos: list[Ponto] = [(int(x), int(y)) for x, y in est.portao]

    def ao_clicar(evento: int, x: int, y: int, *_: object) -> None:
        if evento == cv2.EVENT_LBUTTONDOWN:
            pontos.append((x, y))

    cv2.namedWindow(JANELA, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(JANELA, 1280, 720)
    cv2.setMouseCallback(JANELA, ao_clicar)

    confirmado = False
    while True:
        cv2.imshow(JANELA, desenhar(base, pontos))
        tecla = cv2.waitKey(30) & 0xFF
        if tecla == 27 or cv2.getWindowProperty(JANELA, cv2.WND_PROP_VISIBLE) < 1:
            break
        if tecla == ord("r"):
            pontos.clear()
        if tecla == ord("z") and pontos:
            pontos.pop()
        if tecla in (13, 32) and len(pontos) >= 3:
            confirmado = True
            break
    cv2.destroyAllWindows()

    if not confirmado:
        print("Calibração cancelada.")
        return 1

    destino = RAIZ_PROJETO / "output" / "calibracao"
    destino.mkdir(parents=True, exist_ok=True)
    imagem = destino / f"{est.chave}_portao.jpg"
    gravar_imagem(imagem, desenhar(base, pontos))

    print(f"\nCopie para config/intelpark.toml (substitui a secção do portão):\n")
    print(formatar_toml(est.chave, pontos))
    print(f"\nImagem de conferência: {imagem.relative_to(RAIZ_PROJETO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
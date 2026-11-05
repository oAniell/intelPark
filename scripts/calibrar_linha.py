"""Calibração interativa da linha virtual de contagem.

Abre um frame do vídeo do estacionamento ativo (ou, se existir, o mapa de
movimento gerado por ``mapa_movimento.py``, que mostra onde os veículos
circulam). Clique dois pontos para definir a linha; o script imprime o bloco
TOML a copiar para ``config/intelpark.toml``.

A seta desenhada indica o sentido "in" do ``supervision.LineZone``: um veículo
cujo ponto de referência (base da caixa) atravessa a linha no sentido da seta
conta como ENTRADA com ``sentido = "normal"``. Se a seta apontar para fora do
pátio, use ``sentido = "invertido"`` — ou clique os pontos na ordem inversa.

Teclas:  clique = ponto  |  r = recomeçar  |  Enter/espaço = confirmar  |  Esc = sair

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\calibrar_linha.py
    .\\.venv\\Scripts\\python.exe scripts\\calibrar_linha.py --instante 900 --sem-mapa
"""

from __future__ import annotations

import argparse
import sys

import cv2
import numpy as np

from intelpark.config import RAIZ_PROJETO, carregar_config

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

JANELA = "IntelPark - calibrar linha (clique 2 pontos, Enter confirma, r recomeça)"


def seta_in(inicio: tuple[int, int], fim: tuple[int, int]) -> tuple[tuple[int, int], tuple[int, int]]:
    """Seta perpendicular à linha, no sentido que o LineZone conta como "in".

    No supervision, "in" corresponde a passar para o lado onde o produto
    vetorial (fim - inicio) x (ponto - inicio) é negativo; em coordenadas de
    imagem (y para baixo) isso é a normal (dy, -dx).
    """
    (x1, y1), (x2, y2) = inicio, fim
    dx, dy = x2 - x1, y2 - y1
    comprimento = max(1.0, float(np.hypot(dx, dy)))
    nx, ny = dy / comprimento, -dx / comprimento
    meio = ((x1 + x2) // 2, (y1 + y2) // 2)
    tamanho = 80
    origem = (int(meio[0] - nx * tamanho), int(meio[1] - ny * tamanho))
    destino = (int(meio[0] + nx * tamanho), int(meio[1] + ny * tamanho))
    return origem, destino


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("--instante", type=float, default=0.0, help="Instante do frame (s).")
    analisador.add_argument("--sem-mapa", action="store_true", help="Usar o frame, não o mapa.")
    args = analisador.parse_args(argv)

    config = carregar_config()
    est = config.ativo
    video = config.caminho_video()

    mapa = RAIZ_PROJETO / "output" / "movimento" / f"{video.stem}_mapa.jpg"
    if mapa.is_file() and not args.sem_mapa:
        base = cv2.imread(str(mapa))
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

    pontos: list[tuple[int, int]] = []
    if est.linha.calibrada:
        pontos = [est.linha.inicio, est.linha.fim]

    def ao_clicar(evento: int, x: int, y: int, *_: object) -> None:
        if evento == cv2.EVENT_LBUTTONDOWN:
            if len(pontos) >= 2:
                pontos.clear()
            pontos.append((x, y))

    cv2.namedWindow(JANELA, cv2.WINDOW_NORMAL)
    cv2.resizeWindow(JANELA, 1280, 720)
    cv2.setMouseCallback(JANELA, ao_clicar)

    confirmado = False
    while True:
        tela = base.copy()
        for p in pontos:
            cv2.circle(tela, p, 8, (0, 255, 255), -1)
        if len(pontos) == 2:
            cv2.line(tela, pontos[0], pontos[1], (0, 255, 255), 3)
            origem, destino = seta_in(pontos[0], pontos[1])
            cv2.arrowedLine(tela, origem, destino, (0, 255, 0), 4, tipLength=0.3)
            cv2.putText(tela, "IN", destino, cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 255, 0), 3)
        cv2.imshow(JANELA, tela)

        tecla = cv2.waitKey(30) & 0xFF
        if tecla == 27 or cv2.getWindowProperty(JANELA, cv2.WND_PROP_VISIBLE) < 1:
            break
        if tecla == ord("r"):
            pontos.clear()
        if tecla in (13, 32) and len(pontos) == 2:
            confirmado = True
            break
    cv2.destroyAllWindows()

    if not confirmado:
        print("Calibração cancelada.")
        return 1

    (x1, y1), (x2, y2) = pontos
    print(f"\nCopie para config/intelpark.toml, secção [estacionamentos.{est.chave}.linha]:\n")
    print(f"inicio = [{x1}, {y1}]")
    print(f"fim = [{x2}, {y2}]")
    print('sentido = "normal"   # "invertido" se a seta IN apontar para fora do pátio')
    print(
        f"\nOu teste antes de gravar:\n    .\\.venv\\Scripts\\python.exe scripts\\contar.py "
        f"--linha {x1} {y1} {x2} {y2}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

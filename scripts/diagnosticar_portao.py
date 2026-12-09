"""Diagnóstico do método origem/destino: o que o detetor vê junto ao portão.

Corre o detetor + ByteTrack num trecho do vídeo (sem gravar vídeo) e responde
a três perguntas:

  1. O YOLO deteta carros na região do portão? (frames com deteção / total)
  2. Que trajetórias passaram por lá e porque é que cada uma contou ou não?
     (nasceu/terminou dentro do portão, deslocamento, observações)
  3. Como é que isso se vê? Grava folhas de miniaturas da região, com caixas,
     IDs, confiança e o polígono do portão, em ``output/diagnostico/``.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\diagnosticar_portao.py --inicio 1410 --duracao 60 --resolucao 1280
    .\\.venv\\Scripts\\python.exe scripts\\diagnosticar_portao.py --inicio 1410 --duracao 60 --confianca 0.1
    .\\.venv\\Scripts\\python.exe scripts\\diagnosticar_portao.py --inicio 1410 --duracao 60 --modelo yolov8s.pt
    .\\.venv\\Scripts\\python.exe scripts\\diagnosticar_portao.py --inicio 1410 --duracao 90 --recorte 1000 0 1920 480

--recorte X1 Y1 X2 Y2 corre o detetor só nessa janela do frame, à resolução
nativa: um carro pequeno e distante ocupa muito mais píxeis do que quando o
frame inteiro é reduzido para 640/1280, e a inferência fica mais rápida.
"""

from __future__ import annotations

import argparse
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np

from intelpark.config import RAIZ_PROJETO, ErroDeConfiguracao, carregar_config
from intelpark.contagem import ANCORA, ContadorOrigemDestino
from intelpark.deteccao import NOMES_CLASSES, DetectorVeiculos, info_video, ler_frames
from intelpark.ocupacao import Ocupacao

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

COLUNAS_FOLHA = 2
LINHAS_FOLHA = 3
LARGURA_MINIATURA = 640


def _hms(segundos: float) -> str:
    m, s = divmod(int(segundos), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}"


@dataclass
class Trilho:
    tid: int
    t0: float
    xy0: tuple[float, float]
    t1: float
    xy1: tuple[float, float]
    primeiro_frame: bool
    pontos: int = 1
    alturas: list[float] = field(default_factory=list)
    confiancas: list[float] = field(default_factory=list)
    na_regiao: bool = False


def veredito(t: Trilho, contador: ContadorOrigemDestino) -> str:
    """Repete a decisão de ``ContadorOrigemDestino._classificar``, com o motivo."""
    if t.pontos < contador.observacoes_minimas:
        return f"descartado: só {t.pontos} observações (mínimo {contador.observacoes_minimas})"
    desloc = float(np.hypot(t.xy1[0] - t.xy0[0], t.xy1[1] - t.xy0[1]))
    if desloc < contador.deslocamento_minimo_px:
        return f"descartado: deslocou-se {desloc:.0f}px (mínimo {contador.deslocamento_minimo_px:.0f}px)"
    nasceu = contador.no_portao(*t.xy0)
    terminou = contador.no_portao(*t.xy1)
    minimo = contador.distancia_minima_portao_px
    if nasceu and not terminou:
        if t.primeiro_frame:
            return "descartado: já estava no 1º frame (pré-existente)"
        dist = contador.distancia_ao_portao(*t.xy1)
        if dist < minimo:
            return f"descartado: terminou a {dist:.0f}px do portão (mínimo {minimo:.0f}px; conta na mesma se parou ≥2 s fora dele)"
        return "ENTRADA"
    if not nasceu and terminou:
        dist = contador.distancia_ao_portao(*t.xy0)
        if dist < minimo:
            return f"descartado: nasceu a {dist:.0f}px do portão (mínimo {minimo:.0f}px; conta na mesma se parou ≥2 s fora dele)"
        return "SAÍDA"
    return (
        f"sem evento: nasceu {'dentro' if nasceu else 'fora'} do portão e "
        f"terminou {'dentro' if terminou else 'fora'}"
    )


def montar_folhas(miniaturas: list[np.ndarray], destino: Path, prefixo: str) -> list[Path]:
    por_folha = COLUNAS_FOLHA * LINHAS_FOLHA
    caminhos: list[Path] = []
    for n, inicio in enumerate(range(0, len(miniaturas), por_folha), 1):
        grupo = miniaturas[inicio:inicio + por_folha]
        h, w = grupo[0].shape[:2]
        grupo += [np.zeros((h, w, 3), np.uint8)] * (por_folha - len(grupo))
        linhas = [
            np.hstack(grupo[r * COLUNAS_FOLHA:(r + 1) * COLUNAS_FOLHA]) for r in range(LINHAS_FOLHA)
        ]
        caminho = destino / f"{prefixo}_folha_{n:02d}.jpg"
        ok, buffer = cv2.imencode(".jpg", np.vstack(linhas))
        if ok:
            # imencode + tofile: o cv2.imwrite falha em silêncio com acentos no Windows.
            buffer.tofile(str(caminho))
            caminhos.append(caminho)
    return caminhos


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description="Diagnóstico do método origem/destino.")
    analisador.add_argument("--video", help="Sobrepõe o vídeo do estacionamento ativo.")
    analisador.add_argument("--inicio", type=float, default=0.0, help="Início do trecho (s).")
    analisador.add_argument("--duracao", type=float, default=60.0, help="Duração do trecho (s).")
    analisador.add_argument("--resolucao", type=int, help="Sobrepõe [deteccao].resolucao_inferencia.")
    analisador.add_argument("--amostragem", type=int, help="Sobrepõe [deteccao].amostragem_frames.")
    analisador.add_argument("--confianca", type=float, help="Sobrepõe [deteccao].confianca_minima.")
    analisador.add_argument("--modelo", help="Sobrepõe [deteccao].modelo (ex.: yolov8s.pt).")
    analisador.add_argument(
        "--classes", type=int, nargs="+",
        help="Sobrepõe [deteccao].classes (COCO: 2 carro, 3 mota, 5 autocarro, 7 camião).",
    )
    analisador.add_argument(
        "--regiao", type=int, nargs=4, metavar=("X1", "Y1", "X2", "Y2"),
        help="Região a observar (omissão: à volta do portão).",
    )
    analisador.add_argument(
        "--recorte", type=int, nargs=4, metavar=("X1", "Y1", "X2", "Y2"),
        help="Corre o detetor só nesta janela do frame, à resolução nativa.",
    )
    analisador.add_argument("--a-cada", type=float, default=3.0, help="Segundos entre miniaturas.")
    analisador.add_argument("--max-folhas", type=int, default=3, help="Máximo de folhas a gravar.")
    args = analisador.parse_args(argv)

    try:
        config = carregar_config()
        est = config.ativo
        portao = est.exigir_portao()
        capacidade = est.exigir_capacidade()
    except ErroDeConfiguracao as exc:
        print(f"Erro de configuração: {exc}")
        return 1

    video = Path(args.video) if args.video else config.caminho_video()
    if not video.is_file():
        video = config.dir_video / video.name

    cfg_det = config.deteccao
    sobreposicoes = {
        "resolucao_inferencia": args.resolucao,
        "amostragem_frames": args.amostragem,
        "confianca_minima": args.confianca,
        "modelo": args.modelo,
        "classes": tuple(args.classes) if args.classes else None,
    }
    cfg_det = replace(cfg_det, **{k: v for k, v in sobreposicoes.items() if v is not None})
    recorte = tuple(args.recorte) if args.recorte else None
    if recorte and args.resolucao is None:
        lado = max(recorte[2] - recorte[0], recorte[3] - recorte[1])
        cfg_det = replace(cfg_det, resolucao_inferencia=-(-lado // 32) * 32)
    detector = DetectorVeiculos(cfg_det, config.rastreamento)
    contador = ContadorOrigemDestino(
        portao,
        Ocupacao(capacidade=capacidade, ocupacao_inicial=est.ocupacao_inicial),
        frames_expiracao=config.rastreamento.limiar_perda_track,
    )

    info = info_video(video)
    xs = [p[0] for p in portao]
    ys = [p[1] for p in portao]
    if args.regiao:
        rx1, ry1, rx2, ry2 = args.regiao
    elif recorte:
        rx1, ry1, rx2, ry2 = recorte
    else:
        rx1, ry1 = max(0, min(xs) - 400), 0
        rx2, ry2 = min(info.largura, max(xs) + 250), min(info.altura, max(ys) + 260)

    print(
        f"{est.nome} | {video.name} | trecho {_hms(args.inicio)} +{_hms(args.duracao)} | "
        f"{cfg_det.modelo}, {cfg_det.resolucao_inferencia}px, conf >= {cfg_det.confianca_minima}, "
        f"classes {list(cfg_det.classes)}, 1 em cada {cfg_det.amostragem_frames} frames"
    )
    print(f"Portão {list(portao)} | região observada x {rx1}-{rx2}, y {ry1}-{ry2}")
    if recorte:
        print(f"Detetor só no recorte {list(recorte)} a {cfg_det.resolucao_inferencia}px (resolução nativa)")

    trilhos: dict[int, Trilho] = {}
    eventos = []
    miniaturas: list[np.ndarray] = []
    max_miniaturas = args.max_folhas * COLUNAS_FOLHA * LINHAS_FOLHA
    ultima_miniatura = -1e9
    n_frames = frames_com_detecao = 0
    ultimo_instante = args.inicio
    poligono = np.array(portao, np.int32).reshape(-1, 1, 2)
    inicio = time.perf_counter()

    for frame in ler_frames(video, cfg_det.amostragem_frames, args.inicio, args.duracao):
        ultimo_instante = frame.instante_s
        if recorte:
            cx1, cy1, cx2, cy2 = recorte
            det = detector.rastrear(frame.imagem[cy1:cy2, cx1:cx2])
            if len(det):  # de volta às coordenadas do frame inteiro
                det.xyxy = det.xyxy + np.array([cx1, cy1, cx1, cy1], dtype=det.xyxy.dtype)
        else:
            det = detector.rastrear(frame.imagem)
        eventos += contador.atualizar(det, frame.instante_s)
        n_frames += 1

        na_regiao_agora = 0
        if len(det):
            ancoras = det.get_anchors_coordinates(ANCORA)
            for i, (x, y) in enumerate(ancoras):
                x, y = float(x), float(y)
                tid = int(det.tracker_id[i])
                altura = float(det.xyxy[i][3] - det.xyxy[i][1])
                conf = float(det.confidence[i]) if det.confidence is not None else 0.0
                t = trilhos.get(tid)
                if t is None:
                    t = trilhos[tid] = Trilho(
                        tid=tid, t0=frame.instante_s, xy0=(x, y), t1=frame.instante_s,
                        xy1=(x, y), primeiro_frame=n_frames == 1, pontos=0,
                    )
                t.t1, t.xy1 = frame.instante_s, (x, y)
                t.pontos += 1
                t.alturas.append(altura)
                t.confiancas.append(conf)
                if rx1 <= x <= rx2 and ry1 <= y <= ry2:
                    t.na_regiao = True
                    na_regiao_agora += 1
        if na_regiao_agora:
            frames_com_detecao += 1

        if len(miniaturas) < max_miniaturas and frame.instante_s - ultima_miniatura >= args.a_cada:
            ultima_miniatura = frame.instante_s
            img = frame.imagem.copy()
            cv2.polylines(img, [poligono], True, (0, 255, 255), 2)
            for i in range(len(det)):
                x1, y1, x2, y2 = (int(v) for v in det.xyxy[i])
                tid = int(det.tracker_id[i])
                conf = float(det.confidence[i]) if det.confidence is not None else 0.0
                nome = NOMES_CLASSES.get(int(det.class_id[i]), "?") if det.class_id is not None else "?"
                cv2.rectangle(img, (x1, y1), (x2, y2), (0, 255, 0), 2)
                cv2.putText(img, f"#{tid} {nome} {conf:.2f}", (x1, max(15, y1 - 6)),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
            mini = img[ry1:ry2, rx1:rx2]
            escala = LARGURA_MINIATURA / mini.shape[1]
            mini = cv2.resize(mini, (LARGURA_MINIATURA, int(mini.shape[0] * escala)))
            cv2.putText(mini, _hms(frame.instante_s), (10, 28),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2)
            miniaturas.append(mini)

    eventos += contador.finalizar(ultimo_instante)
    decorrido = time.perf_counter() - inicio

    print(f"\n{n_frames} frames processados em {decorrido:.0f}s")
    print(f"Frames com pelo menos 1 deteção na região: {frames_com_detecao} de {n_frames}")
    entradas = sum(e.tipo.value == "entrada" for e in eventos)
    print(f"Eventos que o contador gera: {len(eventos)} (entradas {entradas}, saídas {len(eventos) - entradas})")

    na_regiao = sorted((t for t in trilhos.values() if t.na_regiao), key=lambda t: t.t0)
    if not na_regiao:
        print("\nNenhum carro foi detetado/rastreado na região. Experimente --confianca 0.1,")
        print("--resolucao 1280 ou um modelo maior (--modelo yolov8s.pt) e compare as miniaturas.")
    else:
        print(f"\nTrilhos que passaram pela região ({len(na_regiao)}):")
        print("  id     início              fim                 obs  alt.med  conf.med  veredito")
        for t in na_regiao:
            alt = float(np.median(t.alturas)) if t.alturas else 0.0
            conf = float(np.median(t.confiancas)) if t.confiancas else 0.0
            print(
                f"  {t.tid:<5} {_hms(t.t0)} ({t.xy0[0]:4.0f},{t.xy0[1]:4.0f})  "
                f"{_hms(t.t1)} ({t.xy1[0]:4.0f},{t.xy1[1]:4.0f})  {t.pontos:>3}  "
                f"{alt:>6.0f}  {conf:>8.2f}  {veredito(t, contador)}"
            )

    if miniaturas:
        destino = RAIZ_PROJETO / "output" / "diagnostico"
        destino.mkdir(parents=True, exist_ok=True)
        prefixo = f"{video.stem}_{int(args.inicio)}s"
        for caminho in montar_folhas(miniaturas, destino, prefixo):
            print(caminho.relative_to(RAIZ_PROJETO))
    return 0


if __name__ == "__main__":
    sys.exit(main())
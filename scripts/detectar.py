"""Etapa 1 — deteção de veículos num trecho de vídeo.

Corre o YOLOv8 num intervalo do vídeo, grava um vídeo anotado em ``output/`` e
imprime estatísticas: velocidade de processamento, deteções por frame e por
classe. Serve para validar visualmente as deteções e medir se a amostragem de
frames configurada é viável em CPU.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\detectar.py corte_ch96.mp4
    .\\.venv\\Scripts\\python.exe scripts\\detectar.py corte_ch96.mp4 --inicio 600 --duracao 30
    .\\.venv\\Scripts\\python.exe scripts\\detectar.py corte_ch96.mp4 --amostragem 1 --sem-video
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

import cv2
import supervision as sv

from intelpark.config import RAIZ_PROJETO, Deteccao, ErroDeConfiguracao, carregar_config
from intelpark.deteccao import NOMES_CLASSES, DetectorVeiculos, info_video, ler_frames

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")


def _config_deteccao() -> Deteccao:
    """Usa a configuração local se existir; senão, os valores por omissão."""
    try:
        return carregar_config().deteccao
    except ErroDeConfiguracao as exc:
        print(f"[aviso] {exc.args[0].splitlines()[0]} — a usar valores por omissão.")
        return Deteccao(amostragem_frames=3)


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("video", help="Ficheiro em videos/ ou caminho para um vídeo.")
    analisador.add_argument("--inicio", type=float, default=0.0, help="Início do trecho (s).")
    analisador.add_argument("--duracao", type=float, default=60.0, help="Duração do trecho (s).")
    analisador.add_argument("--amostragem", type=int, help="Sobrepõe [deteccao].amostragem_frames.")
    analisador.add_argument("--confianca", type=float, help="Sobrepõe [deteccao].confianca_minima.")
    analisador.add_argument("--modelo", help="Sobrepõe [deteccao].modelo (ex.: yolov8s.pt).")
    analisador.add_argument("--sem-video", action="store_true", help="Não gravar vídeo anotado.")
    args = analisador.parse_args(argv)

    caminho = Path(args.video)
    if not caminho.is_file():
        caminho = RAIZ_PROJETO / "videos" / args.video
    if not caminho.is_file():
        print(f"Vídeo não encontrado: {args.video}")
        return 1

    cfg = _config_deteccao()
    sobreposicoes = {
        "amostragem_frames": args.amostragem,
        "confianca_minima": args.confianca,
        "modelo": args.modelo,
    }
    cfg = replace(cfg, **{k: v for k, v in sobreposicoes.items() if v is not None})

    info = info_video(caminho)
    print(
        f"{caminho.name}: {info.largura}x{info.altura} @ {info.fps:.2f} fps | "
        f"trecho {args.inicio:.0f}s +{args.duracao:.0f}s | {cfg.modelo} em {cfg.device}, "
        f"1 em cada {cfg.amostragem_frames} frames, conf >= {cfg.confianca_minima}"
    )

    detector = DetectorVeiculos(cfg)

    escritor = None
    caminho_saida = None
    if not args.sem_video:
        dir_saida = RAIZ_PROJETO / "output" / "deteccao"
        dir_saida.mkdir(parents=True, exist_ok=True)
        caminho_saida = dir_saida / f"{caminho.stem}_{int(args.inicio)}s_det.mp4"
        escritor = cv2.VideoWriter(
            str(caminho_saida),
            cv2.VideoWriter_fourcc(*"mp4v"),
            info.fps / cfg.amostragem_frames,
            (info.largura, info.altura),
        )

    anotador_caixa = sv.BoxAnnotator(thickness=2)
    anotador_rotulo = sv.LabelAnnotator(text_scale=0.6, text_thickness=1)

    por_classe: Counter[str] = Counter()
    deteccoes_por_frame: list[int] = []
    tempo_inferencia = 0.0
    inicio = time.perf_counter()

    for frame in ler_frames(caminho, cfg.amostragem_frames, args.inicio, args.duracao):
        t0 = time.perf_counter()
        det = detector.detectar(frame.imagem)
        tempo_inferencia += time.perf_counter() - t0

        deteccoes_por_frame.append(len(det))
        por_classe.update(NOMES_CLASSES.get(int(c), str(c)) for c in det.class_id)

        if escritor is not None:
            rotulos = [
                f"{NOMES_CLASSES.get(int(c), c)} {conf:.2f}"
                for c, conf in zip(det.class_id, det.confidence)
            ]
            anotada = anotador_caixa.annotate(frame.imagem.copy(), det)
            anotada = anotador_rotulo.annotate(anotada, det, labels=rotulos)
            cv2.putText(
                anotada, f"t={frame.instante_s:7.1f}s  veiculos={len(det)}",
                (20, info.altura - 30), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 255), 2,
            )
            escritor.write(anotada)

        n = len(deteccoes_por_frame)
        if n % 25 == 0:
            print(f"  {n} frames, t={frame.instante_s:.0f}s, {n / tempo_inferencia:.1f} fps inferência")

    total = time.perf_counter() - inicio
    if escritor is not None:
        escritor.release()

    n = len(deteccoes_por_frame)
    if n == 0:
        print("Nenhum frame processado (trecho fora do vídeo?).")
        return 1

    duracao_video = n * cfg.amostragem_frames / info.fps
    print("\nResumo")
    print(f"  frames processados: {n} ({duracao_video:.1f}s de vídeo)")
    print(f"  tempo total: {total:.1f}s  |  inferência: {tempo_inferencia / n * 1000:.0f} ms/frame")
    print(f"  velocidade: {duracao_video / total:.2f}x tempo real")
    print(
        f"  estimativa para 1h de vídeo: {3600 / (duracao_video / total) / 60:.0f} min"
    )
    print(
        f"  veículos por frame: média {sum(deteccoes_por_frame) / n:.1f}, "
        f"máx {max(deteccoes_por_frame)}, mín {min(deteccoes_por_frame)}"
    )
    print(f"  deteções por classe: {dict(por_classe.most_common())}")
    if caminho_saida:
        print(f"  vídeo anotado: {caminho_saida.relative_to(RAIZ_PROJETO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

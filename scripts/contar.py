"""Etapa 2 — rastreamento e contagem de entradas/saídas.

Processa o vídeo do estacionamento ativo (ou um trecho dele), rastreia os
veículos com ByteTrack e conta entradas/saídas pelo método configurado em
``[estacionamentos.*].metodo``: ``linha`` (cruzamento de linha virtual) ou
``origem_destino`` (zona onde cada trajetória nasce e termina). Grava em
``output/contagem/``:

  * ``<video>_<inicio>s[_<metodo>]_contagem.mp4`` — vídeo anotado para conferência;
  * ``<video>_<inicio>s[_<metodo>]_eventos.csv`` — um evento por entrada/saída.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --inicio 600 --duracao 120
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --metodo linha --linha 400 700 1500 700
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --duracao 0 --sem-video    # vídeo inteiro
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from dataclasses import replace
from pathlib import Path

import cv2
import supervision as sv

from intelpark.config import (
    METODOS_CONTAGEM,
    RAIZ_PROJETO,
    ErroDeConfiguracao,
    Linha,
    carregar_config,
)
from intelpark.contagem import ContadorLinha, ContadorOrigemDestino, criar_contador
from intelpark.deteccao import DetectorVeiculos, info_video, ler_frames
from intelpark.ocupacao import Evento, Ocupacao, TipoEvento

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")


def _hms(segundos: float) -> str:
    m, s = divmod(int(segundos), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}"


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("--video", help="Sobrepõe o vídeo do estacionamento ativo.")
    analisador.add_argument("--inicio", type=float, default=0.0, help="Início do trecho (s).")
    analisador.add_argument(
        "--duracao", type=float, default=120.0, help="Duração do trecho (s); 0 = até ao fim."
    )
    analisador.add_argument(
        "--metodo", choices=sorted(METODOS_CONTAGEM), help="Sobrepõe o método da configuração."
    )
    analisador.add_argument(
        "--linha", type=int, nargs=4, metavar=("X1", "Y1", "X2", "Y2"),
        help="Sobrepõe a linha da configuração (método linha).",
    )
    analisador.add_argument("--invertido", action="store_true", help="Troca entradas e saídas (método linha).")
    analisador.add_argument("--ocupacao-inicial", type=int, help="Sobrepõe ocupacao_inicial.")
    analisador.add_argument("--amostragem", type=int, help="Sobrepõe [deteccao].amostragem_frames.")
    analisador.add_argument(
        "--resolucao", type=int, help="Sobrepõe [deteccao].resolucao_inferencia (ex.: 1280)."
    )
    analisador.add_argument("--sem-video", action="store_true", help="Não gravar vídeo anotado.")
    args = analisador.parse_args(argv)

    try:
        config = carregar_config()
        est = config.ativo
        if args.metodo:
            est = replace(est, metodo=args.metodo)
        linha = est.linha
        if args.linha:
            x1, y1, x2, y2 = args.linha
            linha = Linha(inicio=(x1, y1), fim=(x2, y2), sentido=linha.sentido)
        if args.invertido:
            linha = replace(linha, sentido="normal" if linha.invertida else "invertido")
        capacidade = est.exigir_capacidade()
        video = Path(args.video) if args.video else config.caminho_video()
        if not video.is_file():
            video = config.dir_video / video.name

        ocupacao_inicial = (
            args.ocupacao_inicial if args.ocupacao_inicial is not None else est.ocupacao_inicial
        )
        ocupacao = Ocupacao(capacidade=capacidade, ocupacao_inicial=ocupacao_inicial)
        contador = criar_contador(
            est, ocupacao, linha=linha, frames_expiracao=config.rastreamento.limiar_perda_track
        )
    except ErroDeConfiguracao as exc:
        print(f"Erro de configuração: {exc}")
        return 1

    cfg_det = config.deteccao
    if args.amostragem:
        cfg_det = replace(cfg_det, amostragem_frames=args.amostragem)
    if args.resolucao:
        cfg_det = replace(cfg_det, resolucao_inferencia=args.resolucao)
    detector = DetectorVeiculos(cfg_det, config.rastreamento)

    info = info_video(video)
    duracao = args.duracao or None
    if isinstance(contador, ContadorLinha):
        geometria = f"linha {linha.inicio}->{linha.fim} ({linha.sentido})"
    else:
        geometria = f"portão {list(est.portao)}"
    print(
        f"{est.nome} | {video.name} | trecho {_hms(args.inicio)} "
        f"+{_hms(duracao) if duracao else 'fim'} | método {est.metodo}, {geometria} | "
        f"capacidade {capacidade}, ocupação inicial {ocupacao_inicial} | "
        f"inferência {cfg_det.resolucao_inferencia}px"
    )

    dir_saida = RAIZ_PROJETO / "output" / "contagem"
    dir_saida.mkdir(parents=True, exist_ok=True)
    sufixo = "" if est.metodo == "linha" else f"_{est.metodo}"
    prefixo = dir_saida / f"{video.stem}_{int(args.inicio)}s{sufixo}"

    escritor = None
    if not args.sem_video:
        escritor = cv2.VideoWriter(
            str(prefixo) + "_contagem.mp4",
            cv2.VideoWriter_fourcc(*"mp4v"),
            info.fps / cfg_det.amostragem_frames,
            (info.largura, info.altura),
        )
        anot_caixa = sv.BoxAnnotator(thickness=2, color_lookup=sv.ColorLookup.TRACK)
        anot_rotulo = sv.LabelAnnotator(
            text_scale=0.6, text_thickness=1, color_lookup=sv.ColorLookup.TRACK
        )
        anot_trajeto = sv.TraceAnnotator(
            position=sv.Position.BOTTOM_CENTER, trace_length=40, thickness=2,
            color_lookup=sv.ColorLookup.TRACK,
        )
        anot_linha = sv.LineZoneAnnotator(
            thickness=3, text_scale=1.0, text_thickness=2,
            custom_in_text="entrada" if not linha.invertida else "saida",
            custom_out_text="saida" if not linha.invertida else "entrada",
        )

    caminho_csv = Path(str(prefixo) + "_eventos.csv")
    arquivo_csv = caminho_csv.open("w", newline="", encoding="utf-8")
    csv_eventos = csv.writer(arquivo_csv)
    csv_eventos.writerow(
        ["instante_s", "instante", "tipo", "tracker_id", "ocupadas", "livres", "saturado"]
    )

    def registar(eventos: list[Evento]) -> None:
        for ev in eventos:
            csv_eventos.writerow([
                f"{ev.instante_s:.1f}", _hms(ev.instante_s), ev.tipo.value,
                ev.tracker_id, ev.ocupadas, ev.livres, int(ev.saturado),
            ])
            marca = " (SATURADO)" if ev.saturado else ""
            seta = "->" if ev.tipo is TipoEvento.ENTRADA else "<-"
            print(
                f"  {_hms(ev.instante_s)}  {seta} {ev.tipo.value:<7} id={ev.tracker_id:<5} "
                f"ocupadas={ev.ocupadas:>3}  livres={ev.livres:>3}{marca}"
            )

    n_frames = 0
    ultimo_instante = args.inicio
    inicio = time.perf_counter()
    try:
        for frame in ler_frames(video, cfg_det.amostragem_frames, args.inicio, duracao):
            ultimo_instante = frame.instante_s
            det = detector.rastrear(frame.imagem)
            registar(contador.atualizar(det, frame.instante_s))

            if escritor is not None:
                img = frame.imagem.copy()
                if isinstance(contador, ContadorOrigemDestino):
                    cv2.polylines(img, [contador.portao.reshape(-1, 1, 2)], True, (0, 255, 255), 2)
                    cv2.putText(img, "portao", tuple(int(v) for v in contador.portao[0]),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
                if len(det):
                    img = anot_trajeto.annotate(img, det)
                    img = anot_caixa.annotate(img, det)
                    img = anot_rotulo.annotate(
                        img, det, labels=[f"#{t}" for t in det.tracker_id]
                    )
                if isinstance(contador, ContadorLinha):
                    img = anot_linha.annotate(img, contador.zona)
                cv2.rectangle(img, (0, 0), (1000, 60), (0, 0, 0), -1)
                cv2.putText(
                    img,
                    f"{_hms(frame.instante_s)}  ocupadas {ocupacao.ocupadas}/{capacidade}"
                    f"  livres {ocupacao.livres}  (E {ocupacao.entradas} / S {ocupacao.saidas})",
                    (12, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2,
                )
                escritor.write(img)

            n_frames += 1
            if n_frames % 300 == 0:
                decorrido = time.perf_counter() - inicio
                print(f"  ... {_hms(frame.instante_s)} ({n_frames} frames, {decorrido:.0f}s)")

        registar(contador.finalizar(ultimo_instante))
    finally:
        arquivo_csv.close()
        if escritor is not None:
            escritor.release()

    decorrido = time.perf_counter() - inicio
    seg_video = n_frames * cfg_det.amostragem_frames / info.fps
    print("\nResumo")
    print(f"  entradas: {ocupacao.entradas}   saídas: {ocupacao.saidas}")
    print(f"  ocupação final: {ocupacao.ocupadas}/{capacidade} ({ocupacao.taxa:.0%}), livres {ocupacao.livres}")
    saturados = sum(e.saturado for e in ocupacao.eventos)
    if saturados:
        print(
            f"  [aviso] {saturados} evento(s) bateram no limite 0/capacidade — "
            "ocupação inicial provavelmente errada."
        )
    print(f"  {seg_video:.0f}s de vídeo em {decorrido:.0f}s ({seg_video / max(decorrido, 1e-9):.2f}x tempo real)")
    print(f"  eventos: {caminho_csv.relative_to(RAIZ_PROJETO)}")
    if escritor is not None:
        print(f"  vídeo: {Path(str(prefixo) + '_contagem.mp4').relative_to(RAIZ_PROJETO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

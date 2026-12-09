"""Etapa 2 — rastreamento e contagem de entradas/saídas.

Processa o vídeo do estacionamento ativo (ou um trecho dele), rastreia os
veículos com ByteTrack e conta entradas/saídas pelo método configurado em
``[estacionamentos.*].metodo``: ``linha`` (cruzamento de linha virtual) ou
``origem_destino`` (zona onde cada trajetória nasce e termina). Grava em
``output/contagem/``:

  * ``<video>_<inicio>s[_<metodo>]_contagem.mp4`` — vídeo anotado para conferência;
  * ``<video>_<inicio>s[_<metodo>]_eventos.csv`` — um evento por entrada/saída.

Persiste os eventos em ``data/intelpark.db`` (SQLite) em tempo real.
Atualiza a tabela ``estado`` a cada evento — é daí que a API lê para o painel.

Com ``--salvar-frames``, salva o frame anotado em ``output/frames/<bloco>.jpg``
para o painel web. O frame do painel é "limpo": mostra apenas as caixas de
detecção e o overlay de vagas, SEM as linhas de calibração.

Com ``--detectar-estacionados``, conta os carros visíveis no primeiro frame
e ajusta a ocupação inicial automaticamente.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --inicio 600 --duracao 120
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --metodo linha --linha 400 700 1500 700
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --duracao 0 --sem-video
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --recorte 1000 0 1920 480
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --estacionamento bloco_h
    .\\.venv\\Scripts\\python.exe scripts\\contar.py --estacionamento bloco_c --sem-video --salvar-frames --detectar-estacionados
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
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
from intelpark.armazenamento import Repositorio

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")


def _hms(segundos: float) -> str:
    m, s = divmod(int(segundos), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}"


def _aplicar_recorte(det, x1: int, y1: int) -> None:
    """Soma o offset do recorte às caixas de detecção (modifica inplace)."""
    if len(det) == 0:
        return
    offset = np.array([x1, y1, x1, y1], dtype=det.xyxy.dtype)
    det.xyxy = det.xyxy + offset


def _desenhar_frame(
    img: np.ndarray,
    contador,
    det,
    ocupacao: Ocupacao,
    capacidade: int,
    instante_s: float,
    linha,
    anotadores: dict,
    mostrar_linhas: bool = True,
) -> np.ndarray:
    """Desenha o frame.

    ``mostrar_linhas=True``  -> vídeo de conferência: inclui polígono do portão,
                                  linha virtual e trajetórias (rastos).
    ``mostrar_linhas=False`` -> frame do painel: apenas caixas de detecção,
                                  rótulos e overlay de vagas (câmera "limpa").
    """
    # ---- linhas de verificação (só no modo completo) ----
    if mostrar_linhas:
        if isinstance(contador, ContadorOrigemDestino):
            cv2.polylines(img, [contador.portao.reshape(-1, 1, 2)], True, (0, 255, 255), 2)
            cv2.putText(img, "portao", tuple(int(v) for v in contador.portao[0]),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 255, 255), 2)
        if isinstance(contador, ContadorLinha) and anotadores.get("linha") is not None:
            img = anotadores["linha"].annotate(img, contador.zona)
        # trajetórias (rastos coloridos) — só no modo completo
        if anotadores.get("trajeto") is not None:
            img = anotadores["trajeto"].annotate(img, det)

    # ---- caixas de detecção + rótulos (sempre) ----
    if len(det):
        if anotadores.get("caixa") is not None:
            img = anotadores["caixa"].annotate(img, det)
        if anotadores.get("rotulo") is not None:
            img = anotadores["rotulo"].annotate(
                img, det, labels=[f"#{t}" for t in det.tracker_id]
            )

    # ---- overlay de vagas (sempre) ----
    cv2.rectangle(img, (0, 0), (1000, 60), (0, 0, 0), -1)
    cv2.putText(
        img,
        f"{_hms(instante_s)}  ocupadas {ocupacao.ocupadas}/{capacidade}"
        f"  livres {ocupacao.livres}  (E {ocupacao.entradas} / S {ocupacao.saidas})",
        (12, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2,
    )
    return img


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument("--video", help="Sobrepõe o vídeo do estacionamento ativo.")
    analisador.add_argument("--inicio", type=float, default=0.0, help="Início do trecho (s).")
    analisador.add_argument(
        "--duracao", type=float, default=120.0, help="Duração do trecho (s); 0 = até ao fim."
    )
    analisador.add_argument(
        "--estacionamento",
        help="Sobrepõe o estacionamento ativo do config (ex.: bloco_h, bloco_c).",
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
    analisador.add_argument(
        "--recorte", type=int, nargs=4, metavar=("X1", "Y1", "X2", "Y2"),
        help="Detectar apenas nesta região (x1 y1 x2 y2) à resolução nativa.",
    )
    analisador.add_argument("--sem-video", action="store_true", help="Não gravar vídeo anotado.")
    analisador.add_argument(
        "--salvar-frames", action="store_true",
        help="Salvar frames anotados (limpos) em output/frames/ para o painel web.",
    )
    analisador.add_argument(
        "--detectar-estacionados", action="store_true",
        help="Detectar carros já estacionados no início e ajustar a ocupação.",
    )
    args = analisador.parse_args(argv)

    try:
        config = carregar_config()

        if args.estacionamento:
            if args.estacionamento not in config.estacionamentos:
                disponiveis = ", ".join(sorted(config.estacionamentos))
                print(
                    f"Erro: estacionamento '{args.estacionamento}' não encontrado. "
                    f"Disponíveis: {disponiveis}"
                )
                return 1
            config = replace(config, estacionamento_ativo=args.estacionamento)

        est = config.ativo
        chave_est = args.estacionamento or config.estacionamento_ativo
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

    recorte = args.recorte
    if recorte:
        rx1, ry1, rx2, ry2 = recorte
        print(f"Recorte ativo: x={rx1}-{rx2}, y={ry1}-{ry2} ({rx2-rx1}x{ry2-ry1}px)")
    else:
        rx1 = ry1 = 0
        rx2 = info.largura
        ry2 = info.altura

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

    # ---- Inicializar SQLite ----
    dir_dados = RAIZ_PROJETO / "data"
    caminho_db = dir_dados / "intelpark.db"
    repo = Repositorio(caminho_db)
    execucao_id = repo.criar_execucao(
        estacionamento=chave_est,
        video=video.name,
        metodo=est.metodo,
        inicio_s=args.inicio,
        duracao_s=args.duracao or None,
        capacidade=capacidade,
        ocupacao_inicial=ocupacao_inicial,
    )
    print(f"  [db] execução #{execucao_id} registrada em {caminho_db.relative_to(RAIZ_PROJETO)}")

    # ---- Inicializar estado atual (lido pela API em tempo real) ----
    repo.inicializar_estado(chave_est, est.nome, ocupacao_inicial, capacidade)
    print(f"  [estado] {chave_est} inicializado com {ocupacao_inicial}/{capacidade}")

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

    # Anotadores: criados sempre que for gravar vídeo OU salvar frames
    anotadores: dict = {}
    if not args.sem_video or args.salvar_frames:
        anotadores = {
            "caixa": sv.BoxAnnotator(thickness=2, color_lookup=sv.ColorLookup.TRACK),
            "rotulo": sv.LabelAnnotator(
                text_scale=0.6, text_thickness=1, color_lookup=sv.ColorLookup.TRACK
            ),
            "trajeto": sv.TraceAnnotator(
                position=sv.Position.BOTTOM_CENTER, trace_length=40, thickness=2,
                color_lookup=sv.ColorLookup.TRACK,
            ),
            "linha": sv.LineZoneAnnotator(
                thickness=3, text_scale=1.0, text_thickness=2,
                custom_in_text="entrada" if not linha.invertida else "saida",
                custom_out_text="saida" if not linha.invertida else "entrada",
            ),
        }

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
            repo.gravar_evento(
                execucao_id=execucao_id,
                instante_s=ev.instante_s,
                tipo=ev.tipo.value,
                tracker_id=ev.tracker_id,
                ocupadas=ev.ocupadas,
                livres=ev.livres,
                saturado=ev.saturado,
            )
            # Atualiza o estado em tempo real (API lê daqui)
            repo.atualizar_estado(chave_est, est.nome, ev.ocupadas, capacidade)
            marca = " (SATURADO)" if ev.saturado else ""
            seta = "->" if ev.tipo is TipoEvento.ENTRADA else "<-"
            print(
                f"  {_hms(ev.instante_s)}  {seta} {ev.tipo.value:<7} id={ev.tracker_id:<5} "
                f"ocupadas={ev.ocupadas:>3}  livres={ev.livres:>3}{marca}"
            )

    dir_frames = RAIZ_PROJETO / "output" / "frames"
    if args.salvar_frames:
        dir_frames.mkdir(parents=True, exist_ok=True)

    n_frames = 0
    ultimo_instante = args.inicio
    inicio = time.perf_counter()
    try:
        for frame in ler_frames(video, cfg_det.amostragem_frames, args.inicio, duracao):
            ultimo_instante = frame.instante_s

            # 1. Recortar o frame
            if recorte:
                frame_recortado = frame.imagem[ry1:ry2, rx1:rx2]
            else:
                frame_recortado = frame.imagem

            # 2. Detectar e rastrear
            det = detector.rastrear(frame_recortado)

            # 3. Ajustar coordenadas de volta para o frame original
            if recorte and len(det) > 0:
                _aplicar_recorte(det, rx1, ry1)

            # 4. Detecção inicial de estacionados (apenas 1º frame)
            if args.detectar_estacionados and n_frames == 0:
                carros_iniciais = len(det)
                print(f"  🚗 Detectados {carros_iniciais} carros estacionados no início")
                ocupacao.ajustar_inicial(carros_iniciais)
                # Atualiza o banco com a nova ocupação inicial
                repo.fechar_execucao(
                    execucao_id=execucao_id,
                    total_entradas=0,
                    total_saidas=0,
                    ocupacao_final=carros_iniciais,
                    duracao_real_s=0.0,
                )
                # Reabre nova execução com a ocupação correta
                execucao_id = repo.criar_execucao(
                    estacionamento=chave_est,
                    video=video.name,
                    metodo=est.metodo,
                    inicio_s=args.inicio,
                    duracao_s=args.duracao or None,
                    capacidade=capacidade,
                    ocupacao_inicial=carros_iniciais,
                )
                # Atualiza o estado com a detecção real
                repo.inicializar_estado(chave_est, est.nome, carros_iniciais, capacidade)
                print(f"  [db] execução #{execucao_id} recriada com ocupação inicial = {carros_iniciais}")

            # 5. Registrar eventos de entrada/saída
            registar(contador.atualizar(det, frame.instante_s))

            # 6. Vídeo de conferência (COMPLETO, com linhas de calibração)
            if escritor is not None:
                img_completo = _desenhar_frame(
                    frame.imagem.copy(), contador, det, ocupacao, capacidade,
                    frame.instante_s, linha, anotadores, mostrar_linhas=True,
                )
                escritor.write(img_completo)

            # 7. Frame do painel (LIMPO, sem linhas de calibração)
            if args.salvar_frames and n_frames % 10 == 0:
                img_limpo = _desenhar_frame(
                    frame.imagem.copy(), contador, det, ocupacao, capacidade,
                    frame.instante_s, linha, anotadores, mostrar_linhas=False,
                )
                cv2.imwrite(str(dir_frames / f"{chave_est}.jpg"), img_limpo)

            n_frames += 1
            if n_frames % 300 == 0:
                decorrido = time.perf_counter() - inicio
                print(f"  ... {_hms(frame.instante_s)} ({n_frames} frames, {decorrido:.0f}s)")

        registar(contador.finalizar(ultimo_instante))
    finally:
        arquivo_csv.close()
        if escritor is not None:
            escritor.release()

    # ---- Finalizar execução no banco ----
    decorrido_final = time.perf_counter() - inicio
    repo.fechar_execucao(
        execucao_id=execucao_id,
        total_entradas=ocupacao.entradas,
        total_saidas=ocupacao.saidas,
        ocupacao_final=ocupacao.ocupadas,
        duracao_real_s=decorrido_final,
    )
    repo.fechar()
    print(f"  [db] execução #{execucao_id} finalizada")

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
"""Player ao vivo: reproduz o vídeo e mostra a contagem a acontecer.

Usa exatamente o mesmo pipeline do ``contar.py`` (``DetectorVeiculos`` +
contador do método configurado + ``Ocupacao``), mas mostra numa janela em vez
de gravar um ficheiro. Serve para conferir a contagem a olho: ver cada carro
com o seu ID e trajetória, a zona do portão (ou a linha) e os contadores a
mudar, com os últimos eventos listados no ecrã.

No método ``origem_destino`` a entrada aparece assim que o carro se afasta do
portão (ou para fora dele) e a saída quando o carro some no portão (o ID deixa
de ser visto ~3 s): ambas com alguns segundos de atraso em relação ao momento
em que o carro passa; o instante registado é o real.

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\assistir.py
    .\\.venv\\Scripts\\python.exe scripts\\assistir.py --inicio 20:00 --duracao 120
    .\\.venv\\Scripts\\python.exe scripts\\assistir.py --bloco bloco_ab --inicio 9:20
    .\\.venv\\Scripts\\python.exe scripts\\assistir.py --bloco bloco_c --inicio 4:15 --recorte 1240 80 1920 760

--recorte corre o detetor só nessa janela (como no contar.py) e mostra-a
ampliada, com o painel ao lado: no bloco C a faixa fica na borda da imagem.

Teclas: espaço = pausa/continua, q ou Esc = sair.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import deque
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import supervision as sv

from intelpark.config import METODOS_CONTAGEM, ErroDeConfiguracao, carregar_config
from intelpark.contagem import ContadorLinha, ContadorOrigemDestino, criar_contador
from intelpark.deteccao import DetectorVeiculos, info_video, ler_frames
from intelpark.ocupacao import Evento, Ocupacao, TipoEvento

for _fluxo in (sys.stdout, sys.stderr):
    if hasattr(_fluxo, "reconfigure"):
        _fluxo.reconfigure(encoding="utf-8", errors="replace")

JANELA = "IntelPark"
LARGURA_JANELA = 1280
VERDE = (0, 200, 0)
VERMELHO = (0, 0, 230)


def _hms(segundos: float) -> str:
    m, s = divmod(int(segundos), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}"


def _segundos(texto: str) -> float:
    """Aceita 'ss', 'mm:ss' ou 'hh:mm:ss'."""
    total = 0.0
    for parte in texto.split(":"):
        total = total * 60 + float(parte)
    return total


def _painel(img, linhas: list[tuple[str, tuple[int, int, int]]]) -> None:
    altura = 20 + 44 * len(linhas)
    fundo = img.copy()
    cv2.rectangle(fundo, (0, 0), (760, altura), (0, 0, 0), -1)
    cv2.addWeighted(fundo, 0.65, img, 0.35, 0, img)
    for i, (texto, cor) in enumerate(linhas):
        cv2.putText(img, texto, (14, 46 + i * 44), cv2.FONT_HERSHEY_SIMPLEX, 1.1, cor, 2)


def main(argv: list[str] | None = None) -> int:
    analisador = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    analisador.add_argument(
        "--bloco", help="Chave do estacionamento (ex.: bloco_ab); por omissão, estacionamento_ativo."
    )
    analisador.add_argument("--video", help="Sobrepõe o vídeo do estacionamento ativo.")
    analisador.add_argument("--inicio", default="0", help="Início (ss, mm:ss ou hh:mm:ss).")
    analisador.add_argument("--duracao", type=float, default=0, help="Duração (s); 0 = até ao fim.")
    analisador.add_argument(
        "--metodo", choices=sorted(METODOS_CONTAGEM), help="Sobrepõe o método da configuração."
    )
    analisador.add_argument(
        "--recorte", type=int, nargs=4, metavar=("X1", "Y1", "X2", "Y2"),
        help="Detetar só nesta região à resolução nativa e mostrá-la ampliada.",
    )
    args = analisador.parse_args(argv)

    try:
        config = carregar_config()
        if args.bloco and args.bloco not in config.estacionamentos:
            opcoes = ", ".join(config.estacionamentos)
            raise ErroDeConfiguracao(f"bloco '{args.bloco}' não existe (opções: {opcoes})")
        est = config.estacionamentos[args.bloco] if args.bloco else config.ativo
        if args.metodo:
            est = replace(est, metodo=args.metodo)
        video = Path(args.video) if args.video else config.caminho_video(est)
        if not video.is_absolute() and not video.is_file():
            video = config.dir_video / video.name
        ocupacao = Ocupacao(capacidade=est.exigir_capacidade(), ocupacao_inicial=est.ocupacao_inicial)
        contador = criar_contador(est, ocupacao, frames_expiracao=config.rastreamento.limiar_perda_track)
    except ErroDeConfiguracao as exc:
        print(f"Erro de configuração: {exc}")
        return 1
    if not video.is_file():
        print(f"Vídeo não encontrado: {video}")
        return 1

    info = info_video(video)
    inicio_s = _segundos(args.inicio)
    detector = DetectorVeiculos(config.deteccao, config.rastreamento)
    print(f"{est.nome} | {video.name} | método {est.metodo} | a partir de {_hms(inicio_s)}")
    print("Espaço = pausa, q/Esc = sair.\n")

    anot_caixa = sv.BoxAnnotator(thickness=2, color_lookup=sv.ColorLookup.TRACK)
    anot_rotulo = sv.LabelAnnotator(text_scale=0.6, text_thickness=1, color_lookup=sv.ColorLookup.TRACK)
    anot_trajeto = sv.TraceAnnotator(position=sv.Position.BOTTOM_CENTER, trace_length=40,
                                     thickness=2, color_lookup=sv.ColorLookup.TRACK)
    anot_linha = None
    if isinstance(contador, ContadorLinha):
        anot_linha = sv.LineZoneAnnotator(
            thickness=3, text_scale=1.0, text_thickness=2,
            custom_in_text="entrada" if not est.linha.invertida else "saida",
            custom_out_text="saida" if not est.linha.invertida else "entrada",
            # Na vista ampliada as etiquetas tapariam a faixa; o painel já tem a contagem.
            display_in_count=not args.recorte, display_out_count=not args.recorte,
        )

    recentes: deque[Evento] = deque(maxlen=4)

    def registar(eventos: list[Evento]) -> None:
        for ev in eventos:
            recentes.appendleft(ev)
            seta = "->" if ev.tipo is TipoEvento.ENTRADA else "<-"
            print(f"  {_hms(ev.instante_s)}  {seta} {ev.tipo.value:<7} id={ev.tracker_id:<5} "
                  f"ocupadas={ev.ocupadas:>3}  livres={ev.livres:>3}")

    escala = LARGURA_JANELA / info.largura if info.largura > LARGURA_JANELA else 1.0
    intervalo_s = config.deteccao.amostragem_frames / info.fps
    cv2.namedWindow(JANELA)
    pausado = False
    ultimo_instante = inicio_s
    try:
        for frame in ler_frames(video, config.deteccao.amostragem_frames, inicio_s, args.duracao or None):
            t0 = time.perf_counter()
            ultimo_instante = frame.instante_s
            if args.recorte:
                rx1, ry1, rx2, ry2 = args.recorte
                det = detector.rastrear(frame.imagem[ry1:ry2, rx1:rx2])
                if len(det):
                    det.xyxy = det.xyxy + np.array([rx1, ry1, rx1, ry1], dtype=det.xyxy.dtype)
            else:
                det = detector.rastrear(frame.imagem)
            registar(contador.atualizar(det, frame.instante_s))

            img = frame.imagem.copy()
            if isinstance(contador, ContadorOrigemDestino):
                cv2.polylines(img, [contador.portao.reshape(-1, 1, 2)], True, (0, 255, 255), 2)
                x, y = (int(v) for v in contador.portao[-1])
                cv2.putText(img, "zona do portao", (x, y + 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 255, 255), 2)
            if len(det):
                img = anot_trajeto.annotate(img, det)
                img = anot_caixa.annotate(img, det)
                img = anot_rotulo.annotate(img, det, labels=[f"#{t}" for t in det.tracker_id])
            if anot_linha is not None:
                img = anot_linha.annotate(img, contador.zona)

            linhas = [
                (f"{_hms(frame.instante_s)}   entradas {ocupacao.entradas}   saidas {ocupacao.saidas}", (255, 255, 255)),
                (f"ocupadas {ocupacao.ocupadas}/{ocupacao.capacidade}   livres {ocupacao.livres}", (255, 255, 255)),
            ]
            for ev in recentes:
                cor = VERDE if ev.tipo is TipoEvento.ENTRADA else VERMELHO
                linhas.append((f"  {_hms(ev.instante_s)} {ev.tipo.value} #{ev.tracker_id}", cor))
            if args.recorte:
                vista = img[ry1:ry2, rx1:rx2]
                fator = 720 / vista.shape[0]
                vista = cv2.resize(vista, None, fx=fator, fy=fator)
                lado = np.zeros((vista.shape[0], 700, 3), np.uint8)
                _painel(lado, linhas)
                img = np.hstack([vista, lado])
                if img.shape[1] > LARGURA_JANELA:
                    f = LARGURA_JANELA / img.shape[1]
                    img = cv2.resize(img, None, fx=f, fy=f)
            else:
                _painel(img, linhas)
                if escala != 1.0:
                    img = cv2.resize(img, None, fx=escala, fy=escala)
            cv2.imshow(JANELA, img)

            # Não andar mais depressa que o vídeo real.
            espera_ms = max(1, int((intervalo_s - (time.perf_counter() - t0)) * 1000))
            tecla = cv2.waitKey(espera_ms) & 0xFF
            while True:
                if tecla in (ord("q"), 27) or cv2.getWindowProperty(JANELA, cv2.WND_PROP_VISIBLE) < 1:
                    return 0
                if tecla == ord(" "):
                    pausado = not pausado
                if not pausado:
                    break
                tecla = cv2.waitKey(50) & 0xFF
        registar(contador.finalizar(ultimo_instante))
        print(f"\nFim. entradas {ocupacao.entradas}, saídas {ocupacao.saidas}, "
              f"ocupadas {ocupacao.ocupadas}/{ocupacao.capacidade}")
        cv2.waitKey(0)
    finally:
        cv2.destroyAllWindows()
    return 0


if __name__ == "__main__":
    sys.exit(main())

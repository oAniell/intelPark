"""Deteção de veículos com YOLOv8 (Etapa 1).

Encapsula o modelo ``ultralytics`` e a leitura de vídeo com amostragem de
frames, devolvendo deteções no formato ``supervision.Detections`` — o mesmo que
o ByteTrack e o ``LineZone`` consomem na Etapa 2.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import supervision as sv
from ultralytics import YOLO

from intelpark.config import RAIZ_PROJETO, Deteccao, Rastreamento

# Nomes das classes COCO de veículos usadas no projeto.
NOMES_CLASSES = {2: "carro", 3: "mota", 5: "autocarro", 7: "camiao"}


@dataclass(frozen=True)
class InfoVideo:
    largura: int
    altura: int
    fps: float
    total_frames: int

    @property
    def duracao_s(self) -> float:
        return self.total_frames / self.fps if self.fps else 0.0


@dataclass(frozen=True)
class Frame:
    """Um frame lido do vídeo, com a sua posição temporal."""

    indice: int
    instante_s: float
    imagem: np.ndarray


def info_video(caminho: Path) -> InfoVideo:
    captura = cv2.VideoCapture(str(caminho))
    if not captura.isOpened():
        raise FileNotFoundError(f"Não foi possível abrir o vídeo {caminho}")
    try:
        return InfoVideo(
            largura=int(captura.get(cv2.CAP_PROP_FRAME_WIDTH)),
            altura=int(captura.get(cv2.CAP_PROP_FRAME_HEIGHT)),
            fps=captura.get(cv2.CAP_PROP_FPS) or 0.0,
            total_frames=int(captura.get(cv2.CAP_PROP_FRAME_COUNT)),
        )
    finally:
        captura.release()


def ler_frames(
    caminho: Path,
    amostragem: int = 1,
    inicio_s: float = 0.0,
    duracao_s: float | None = None,
) -> Iterator[Frame]:
    """Lê 1 em cada ``amostragem`` frames, opcionalmente num intervalo.

    Os frames descartados usam ``grab()`` (sem descodificar para imagem), o que
    é bastante mais barato do que ``read()``.
    """
    if amostragem < 1:
        raise ValueError("amostragem deve ser >= 1")

    captura = cv2.VideoCapture(str(caminho))
    if not captura.isOpened():
        raise FileNotFoundError(f"Não foi possível abrir o vídeo {caminho}")

    try:
        fps = captura.get(cv2.CAP_PROP_FPS) or 30.0
        indice = int(inicio_s * fps)
        if indice:
            captura.set(cv2.CAP_PROP_POS_FRAMES, indice)
        fim = indice + int(duracao_s * fps) if duracao_s is not None else None

        while fim is None or indice < fim:
            if (indice % amostragem) == 0:
                ok, imagem = captura.read()
                if not ok:
                    break
                yield Frame(indice=indice, instante_s=indice / fps, imagem=imagem)
            elif not captura.grab():
                break
            indice += 1
    finally:
        captura.release()


def _yaml_bytetrack(rast: Rastreamento) -> Path:
    """Escreve a configuração do ByteTrack do ultralytics a partir de [rastreamento].

    O ``supervision`` deixou de incluir o ByteTrack (0.26+); o ``ultralytics``
    traz uma implementação própria que só aceita configuração via ficheiro YAML.
    ``track_buffer`` conta frames *processados*, portanto com amostragem 3 a 30
    fps, 30 frames equivalem a ~3 s de oclusão tolerada.
    """
    conteudo = (
        "tracker_type: bytetrack\n"
        f"track_high_thresh: {rast.limiar_ativacao}\n"
        "track_low_thresh: 0.1\n"
        f"new_track_thresh: {rast.limiar_ativacao}\n"
        f"track_buffer: {rast.limiar_perda_track}\n"
        f"match_thresh: {rast.limiar_correspondencia}\n"
        "fuse_score: True\n"
    )
    destino = Path(tempfile.gettempdir()) / "intelpark_bytetrack.yaml"
    destino.write_text(conteudo, encoding="utf-8")
    return destino


class DetectorVeiculos:
    """YOLOv8 restrito às classes de veículos configuradas."""

    def __init__(self, cfg: Deteccao, rastreamento: Rastreamento | None = None) -> None:
        self.cfg = cfg
        self._tracker_yaml = _yaml_bytetrack(rastreamento or Rastreamento())
        modelo = Path(cfg.modelo)
        # Pesos relativos ficam na raiz do projeto (ignorados pelo Git); o
        # ultralytics descarrega-os na primeira execução se não existirem.
        if not modelo.is_absolute() and modelo.parent == Path("."):
            modelo = RAIZ_PROJETO / modelo
        self.modelo = YOLO(str(modelo))

    def detectar(self, imagem: np.ndarray) -> sv.Detections:
        resultado = self.modelo.predict(
            imagem,
            conf=self.cfg.confianca_minima,
            imgsz=self.cfg.resolucao_inferencia,
            classes=list(self.cfg.classes),
            device=self.cfg.device,
            verbose=False,
        )[0]
        return sv.Detections.from_ultralytics(resultado)

    def rastrear(self, imagem: np.ndarray) -> sv.Detections:
        """Deteta e associa IDs entre chamadas sucessivas (ByteTrack).

        O estado do tracker persiste no modelo: usar uma instância por vídeo.
        Deteções ainda sem ID confirmado vêm sem ``tracker_id`` e são descartadas.
        """
        resultado = self.modelo.track(
            imagem,
            persist=True,
            tracker=str(self._tracker_yaml),
            conf=self.cfg.confianca_minima,
            imgsz=self.cfg.resolucao_inferencia,
            classes=list(self.cfg.classes),
            device=self.cfg.device,
            verbose=False,
        )[0]
        det = sv.Detections.from_ultralytics(resultado)
        if det.tracker_id is None:
            return sv.Detections.empty()
        return det

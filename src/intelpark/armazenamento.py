"""Armazenamento persistente dos eventos de contagem em SQLite.

Schema:
  - execucoes: uma linha por execução do contar.py (metadados + totais)
  - eventos:   um registro por entrada/saída detectada (dados em tempo real)
  - estado:    a ocupação ATUAL de cada estacionamento (lida pela API em tempo real)
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


SCHEMA = """
CREATE TABLE IF NOT EXISTS execucoes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    estacionamento  TEXT    NOT NULL,
    video           TEXT    NOT NULL,
    metodo          TEXT    NOT NULL,
    inicio_s        REAL    NOT NULL,
    duracao_s       REAL,
    capacidade      INTEGER NOT NULL,
    ocupacao_inicial INTEGER NOT NULL,
    total_entradas  INTEGER NOT NULL DEFAULT 0,
    total_saidas    INTEGER NOT NULL DEFAULT 0,
    ocupacao_final  INTEGER NOT NULL DEFAULT 0,
    duracao_real_s  REAL,
    criado_em       TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS eventos (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    execucao_id     INTEGER NOT NULL,
    instante_s      REAL    NOT NULL,
    tipo            TEXT    NOT NULL,
    tracker_id      INTEGER NOT NULL,
    ocupadas        INTEGER NOT NULL,
    livres          INTEGER NOT NULL,
    saturado        INTEGER NOT NULL DEFAULT 0,
    criado_em       TEXT    NOT NULL,
    FOREIGN KEY (execucao_id) REFERENCES execucoes(id)
);

CREATE TABLE IF NOT EXISTS estado (
    estacionamento  TEXT    PRIMARY KEY,
    nome            TEXT    NOT NULL,
    ocupadas        INTEGER NOT NULL,
    livres          INTEGER NOT NULL,
    capacidade      INTEGER NOT NULL,
    atualizado_em   TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_eventos_execucao ON eventos(execucao_id);
CREATE INDEX IF NOT EXISTS idx_eventos_tipo ON eventos(tipo);
"""


def _agora() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class Repositorio:
    """Fachada simples para gravar eventos e estado no SQLite."""

    caminho: Path

    def __post_init__(self) -> None:
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.caminho))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)

    # ---- execuções ----

    def criar_execucao(
        self, estacionamento: str, video: str, metodo: str,
        inicio_s: float, duracao_s: Optional[float],
        capacidade: int, ocupacao_inicial: int,
    ) -> int:
        cur = self._conn.execute(
            """INSERT INTO execucoes
               (estacionamento, video, metodo, inicio_s, duracao_s,
                capacidade, ocupacao_inicial, criado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (estacionamento, video, metodo, inicio_s, duracao_s,
             capacidade, ocupacao_inicial, _agora()),
        )
        self._conn.commit()
        return cur.lastrowid  # type: ignore[return-value]

    def fechar_execucao(
        self, execucao_id: int, total_entradas: int, total_saidas: int,
        ocupacao_final: int, duracao_real_s: float,
    ) -> None:
        self._conn.execute(
            """UPDATE execucoes
               SET total_entradas = ?, total_saidas = ?,
                   ocupacao_final = ?, duracao_real_s = ?
               WHERE id = ?""",
            (total_entradas, total_saidas, ocupacao_final, duracao_real_s, execucao_id),
        )
        self._conn.commit()

    # ---- eventos ----

    def gravar_evento(
        self, execucao_id: int, instante_s: float, tipo: str,
        tracker_id: int, ocupadas: int, livres: int, saturado: bool,
    ) -> None:
        self._conn.execute(
            """INSERT INTO eventos
               (execucao_id, instante_s, tipo, tracker_id, ocupadas, livres, saturado, criado_em)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (execucao_id, instante_s, tipo, tracker_id, ocupadas, livres, int(saturado), _agora()),
        )
        self._conn.commit()

    # ---- ESTADO ATUAL (lido pela API em tempo real) ----

    def inicializar_estado(
        self, estacionamento: str, nome: str, ocupadas: int, capacidade: int
    ) -> None:
        """Cria ou redefine o estado atual de um bloco."""
        self._conn.execute(
            """INSERT INTO estado (estacionamento, nome, ocupadas, livres, capacidade, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(estacionamento) DO UPDATE SET
                 nome = excluded.nome,
                 ocupadas = excluded.ocupadas,
                 livres = excluded.livres,
                 capacidade = excluded.capacidade,
                 atualizado_em = excluded.atualizado_em""",
            (estacionamento, nome, ocupadas, capacidade - ocupadas, capacidade, _agora()),
        )
        self._conn.commit()

    def atualizar_estado(
        self, estacionamento: str, nome: str, ocupadas: int, capacidade: int
    ) -> None:
        """Atualiza a ocupação corrente de um bloco (chamado a cada evento)."""
        self._conn.execute(
            """INSERT INTO estado (estacionamento, nome, ocupadas, livres, capacidade, atualizado_em)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(estacionamento) DO UPDATE SET
                 nome = excluded.nome,
                 ocupadas = excluded.ocupadas,
                 livres = excluded.livres,
                 capacidade = excluded.capacidade,
                 atualizado_em = excluded.atualizado_em""",
            (estacionamento, nome, ocupadas, capacidade - ocupadas, capacidade, _agora()),
        )
        self._conn.commit()

    def ler_estado(self, estacionamento: str) -> Optional[dict]:
        """Retorna o estado atual de um bloco (ou None se nunca processado)."""
        cur = self._conn.execute(
            """SELECT nome, ocupadas, livres, capacidade, atualizado_em
               FROM estado WHERE estacionamento = ?""",
            (estacionamento,),
        )
        row = cur.fetchone()
        return dict(row) if row else None

    def fechar(self) -> None:
        self._conn.close()
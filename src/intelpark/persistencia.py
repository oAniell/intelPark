"""Persistência em SQLite (Etapa 3).

Duas tabelas e uma vista:

``execucoes``
    Uma linha por processamento de vídeo: estacionamento, vídeo, método,
    parâmetros, capacidade e ocupação inicial usadas, estado (em curso,
    concluída, interrompida, falhou) e totais no fim.

``eventos``
    Uma linha por entrada/saída: hora real (via relógio calibrado), segundo do
    vídeo, tipo, ``tracker_id`` e o estado da ocupação depois do evento.

``v_ocupacao_atual``
    Estado atual de cada estacionamento, a partir da execução mais recente.
    É o que o dashboard (Etapa 4) e o assistente (Etapa 5) consultam.

Decisões:

* **Um evento = um commit.** O volume é baixo (dezenas por hora) e assim um
  processamento interrompido não perde o que já contou.
* **WAL** (``journal_mode=WAL``): o dashboard pode ler enquanto o ``contar.py``
  escreve.
* **Reinício:** cada processamento é uma execução nova. Por omissão começa da
  ``ocupacao_inicial`` da configuração; ``ultima_ocupacao`` permite continuar
  da última ocupação conhecida (``contar.py --continuar``).
* **Execuções que morrem a meio** ficam como ``em_curso``; ao abrir a base são
  marcadas como ``interrompida`` se o processo que as criou já não existir.
* **Esquema versionado** com ``PRAGMA user_version`` para permitir migrações.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from intelpark.ocupacao import Evento

VERSAO_ESQUEMA = 1

ESQUEMA = """
CREATE TABLE IF NOT EXISTS execucoes (
    id                  INTEGER PRIMARY KEY,
    estacionamento      TEXT    NOT NULL,
    nome_estacionamento TEXT    NOT NULL,
    video               TEXT    NOT NULL,
    metodo              TEXT    NOT NULL,
    capacidade          INTEGER NOT NULL CHECK (capacidade > 0),
    ocupacao_inicial    INTEGER NOT NULL CHECK (ocupacao_inicial >= 0),
    trecho_inicio_s     REAL    NOT NULL,
    trecho_duracao_s    REAL,
    parametros          TEXT    NOT NULL,
    iniciada_em         TEXT    NOT NULL,
    terminada_em        TEXT,
    estado              TEXT    NOT NULL
        CHECK (estado IN ('em_curso', 'concluida', 'interrompida', 'falhou')),
    pid                 INTEGER,
    entradas            INTEGER NOT NULL DEFAULT 0,
    saidas              INTEGER NOT NULL DEFAULT 0,
    ocupacao_final      INTEGER
);

CREATE TABLE IF NOT EXISTS eventos (
    id               INTEGER PRIMARY KEY,
    execucao_id      INTEGER NOT NULL REFERENCES execucoes (id) ON DELETE CASCADE,
    estacionamento   TEXT    NOT NULL,
    instante         TEXT,
    instante_video_s REAL    NOT NULL,
    tipo             TEXT    NOT NULL CHECK (tipo IN ('entrada', 'saida')),
    tracker_id       INTEGER,
    ocupadas         INTEGER NOT NULL,
    livres           INTEGER NOT NULL,
    capacidade       INTEGER NOT NULL,
    saturado         INTEGER NOT NULL DEFAULT 0 CHECK (saturado IN (0, 1))
);

CREATE INDEX IF NOT EXISTS ix_eventos_estacionamento_instante
    ON eventos (estacionamento, instante);
CREATE INDEX IF NOT EXISTS ix_eventos_execucao ON eventos (execucao_id, id);

CREATE VIEW IF NOT EXISTS v_ocupacao_atual AS
SELECT
    x.estacionamento,
    x.nome_estacionamento,
    x.id AS execucao_id,
    x.estado,
    x.capacidade,
    COALESCE(ult.ocupadas, x.ocupacao_inicial) AS ocupadas,
    x.capacidade - COALESCE(ult.ocupadas, x.ocupacao_inicial) AS livres,
    ROUND(1.0 * COALESCE(ult.ocupadas, x.ocupacao_inicial) / x.capacidade, 3) AS taxa,
    ult.instante AS ultimo_evento,
    x.entradas,
    x.saidas
FROM execucoes AS x
LEFT JOIN eventos AS ult
    ON ult.id = (SELECT MAX(e.id) FROM eventos AS e WHERE e.execucao_id = x.id)
WHERE x.id = (
    SELECT MAX(y.id) FROM execucoes AS y WHERE y.estacionamento = x.estacionamento
);
"""


def _agora() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _pid_vivo(pid: int | None) -> bool:
    """Indica se um processo ainda existe, sem lhe enviar sinal nenhum.

    Atenção: no Windows ``os.kill(pid, 0)`` NÃO testa o processo — termina-o
    (TerminateProcess com código 0). Daí a consulta via API do Windows.
    """
    if not pid:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.windll.kernel32
        processo_consulta_limitada = 0x1000
        ainda_ativo = 259
        handle = kernel32.OpenProcess(processo_consulta_limitada, False, pid)
        if not handle:
            return False
        try:
            codigo = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(codigo)):
                return False
            return codigo.value == ainda_ativo
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)  # em POSIX o sinal 0 só verifica a existência
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass(frozen=True)
class NovaExecucao:
    estacionamento: str
    nome_estacionamento: str
    video: str
    metodo: str
    capacidade: int
    ocupacao_inicial: int
    trecho_inicio_s: float = 0.0
    trecho_duracao_s: float | None = None
    parametros: dict[str, Any] | None = None


class BaseDados:
    def __init__(self, caminho: Path | str) -> None:
        self.caminho = Path(caminho)
        if str(caminho) != ":memory:":
            self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self.conexao = sqlite3.connect(str(caminho))
        self.conexao.row_factory = sqlite3.Row
        self.conexao.execute("PRAGMA foreign_keys = ON")
        try:
            if str(caminho) != ":memory:":
                self.conexao.execute("PRAGMA journal_mode = WAL")
            self._migrar()
            self._marcar_orfas()
        except BaseException:
            self.conexao.close()  # senão o ficheiro fica bloqueado no Windows
            raise

    # -- ciclo de vida -------------------------------------------------------

    def fechar(self) -> None:
        self.conexao.close()

    def __enter__(self) -> BaseDados:
        return self

    def __exit__(self, *_: object) -> None:
        self.fechar()

    @contextmanager
    def _transacao(self) -> Iterator[sqlite3.Connection]:
        with self.conexao:
            yield self.conexao

    def _migrar(self) -> None:
        versao = self.conexao.execute("PRAGMA user_version").fetchone()[0]
        if versao > VERSAO_ESQUEMA:
            raise RuntimeError(
                f"A base {self.caminho} tem o esquema v{versao}, mais recente do que "
                f"este código (v{VERSAO_ESQUEMA}). Atualize o projeto."
            )
        if versao < 1:
            with self._transacao() as c:
                c.executescript(ESQUEMA)
                c.execute(f"PRAGMA user_version = {VERSAO_ESQUEMA}")

    def _marcar_orfas(self) -> None:
        """Execuções 'em_curso' cujo processo já morreu passam a 'interrompida'."""
        orfas = [
            r["id"]
            for r in self.conexao.execute(
                "SELECT id, pid FROM execucoes WHERE estado = 'em_curso'"
            )
            if not _pid_vivo(r["pid"])
        ]
        for execucao_id in orfas:
            self.terminar_execucao(execucao_id, "interrompida")

    # -- escrita -------------------------------------------------------------

    def iniciar_execucao(self, nova: NovaExecucao) -> int:
        with self._transacao() as c:
            cursor = c.execute(
                """
                INSERT INTO execucoes (
                    estacionamento, nome_estacionamento, video, metodo, capacidade,
                    ocupacao_inicial, trecho_inicio_s, trecho_duracao_s, parametros,
                    iniciada_em, estado, pid
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'em_curso', ?)
                """,
                (
                    nova.estacionamento, nova.nome_estacionamento, nova.video,
                    nova.metodo, nova.capacidade, nova.ocupacao_inicial,
                    nova.trecho_inicio_s, nova.trecho_duracao_s,
                    json.dumps(nova.parametros or {}, ensure_ascii=False, sort_keys=True),
                    _agora(), os.getpid(),
                ),
            )
            return int(cursor.lastrowid)

    def registar_evento(
        self, execucao_id: int, estacionamento: str, evento: Evento,
        capacidade: int, instante_real: str | None,
    ) -> int:
        with self._transacao() as c:
            cursor = c.execute(
                """
                INSERT INTO eventos (
                    execucao_id, estacionamento, instante, instante_video_s, tipo,
                    tracker_id, ocupadas, livres, capacidade, saturado
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    execucao_id, estacionamento, instante_real, evento.instante_s,
                    evento.tipo.value, evento.tracker_id, evento.ocupadas,
                    evento.livres, capacidade, int(evento.saturado),
                ),
            )
            c.execute(
                f"UPDATE execucoes SET {evento.tipo.value}s = {evento.tipo.value}s + 1 "
                "WHERE id = ?",
                (execucao_id,),
            )
            return int(cursor.lastrowid)

    def terminar_execucao(self, execucao_id: int, estado: str) -> None:
        with self._transacao() as c:
            c.execute(
                """
                UPDATE execucoes SET
                    estado = ?,
                    terminada_em = ?,
                    ocupacao_final = COALESCE(
                        (SELECT ocupadas FROM eventos WHERE execucao_id = execucoes.id
                         ORDER BY id DESC LIMIT 1),
                        ocupacao_inicial
                    )
                WHERE id = ?
                """,
                (estado, _agora(), execucao_id),
            )

    # -- leitura -------------------------------------------------------------

    def ultima_ocupacao(self, estacionamento: str) -> int | None:
        """Ocupação no fim da execução mais recente do estacionamento."""
        linha = self.conexao.execute(
            "SELECT ocupadas FROM v_ocupacao_atual WHERE estacionamento = ?",
            (estacionamento,),
        ).fetchone()
        return None if linha is None else int(linha["ocupadas"])

    def ocupacao_atual(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conexao.execute(
            "SELECT * FROM v_ocupacao_atual ORDER BY estacionamento"
        )]

    def execucoes(self, limite: int = 20) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conexao.execute(
            "SELECT * FROM execucoes ORDER BY id DESC LIMIT ?", (limite,)
        )]

    def eventos(self, execucao_id: int) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conexao.execute(
            "SELECT * FROM eventos WHERE execucao_id = ? ORDER BY id", (execucao_id,)
        )]

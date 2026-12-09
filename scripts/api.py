"""API REST do IntelPark — expõe a ocupação dos estacionamentos.

Lê do SQLite (data/intelpark.db), que é a fonte de verdade do sistema.
O painel web (Vercel) consome estas rotas.

Uso:
    $env:PYTHONPATH="src"; .\\.venv\\Scripts\\python.exe scripts/api.py

Ou, alternativamente:
    $env:PYTHONPATH="src;."; .\\.venv\\Scripts\\python.exe -m uvicorn scripts.api:app --reload --port 8000
"""
from __future__ import annotations

import sys
from pathlib import Path

# Adiciona tanto o 'src' quanto o diretório raiz ao path.
# Isso garante que 'intelpark' e 'scripts.api' sejam importáveis,
# independentemente de como o uvicorn for invocado.
_RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_RAIZ / "src"))
sys.path.insert(0, str(_RAIZ))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from intelpark.config import RAIZ_PROJETO, carregar_config
from intelpark.armazenamento import Repositorio

app = FastAPI(title="IntelPark API", version="1.0.0")

# CORS: libera o painel Vercel (e qualquer origem em dev) a consumir a API.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _repo() -> Repositorio:
    """Abre uma conexão com o SQLite do projeto."""
    return Repositorio(RAIZ_PROJETO / "data" / "intelpark.db")


def _status_bloco(repo: Repositorio, chave: str, est) -> dict:
    """Monta o dicionário de status de um bloco a partir do banco."""
    dados = repo.ultima_ocupacao(chave)
    if dados is None:
        return {
            "chave": chave,
            "nome": est.nome,
            "ocupadas": None,
            "livres": None,
            "capacidade": est.capacidade_total,
            "taxa": None,
            "status": "sem dados",
        }
    ocupadas = dados["ocupadas"]
    capacidade = dados["capacidade"]
    livres = capacidade - ocupadas
    taxa = ocupadas / capacidade if capacidade else 0.0
    if taxa >= 0.9:
        status = "LOTADO"
    elif taxa >= 0.5:
        status = "ocupado"
    else:
        status = "livre"
    return {
        "chave": chave,
        "nome": est.nome,
        "ocupadas": ocupadas,
        "livres": livres,
        "capacidade": capacidade,
        "taxa": round(taxa, 2),
        "status": status,
    }


# ---------------------------------------------------------------------------
# Rotas
# ---------------------------------------------------------------------------

@app.get("/saude")
def saude():
    """Health check simples — útil para monitoramento e deploy."""
    return {"status": "ok", "projeto": "IntelPark"}


@app.get("/ocupacao")
def ocupacao():
    """Status consolidado de todos os estacionamentos configurados."""
    config = carregar_config()
    repo = _repo()
    try:
        blocos = [
            _status_bloco(repo, chave, est)
            for chave, est in config.estacionamentos.items()
        ]
    finally:
        repo.fechar()

    total_cap = sum(b["capacidade"] for b in blocos)
    total_ocup = sum(b["ocupadas"] or 0 for b in blocos)
    return {
        "blocos": blocos,
        "total_capacidade": total_cap,
        "total_ocupadas": total_ocup,
        "total_livres": total_cap - total_ocup,
    }


@app.get("/ocupacao/{chave}")
def ocupacao_bloco(chave: str):
    """Status de um estacionamento específico (ex.: /ocupacao/bloco_c)."""
    config = carregar_config()
    if chave not in config.estacionamentos:
        raise HTTPException(status_code=404, detail=f"'{chave}' não existe.")
    repo = _repo()
    try:
        return _status_bloco(repo, chave, config.estacionamentos[chave])
    finally:
        repo.fechar()


@app.get("/eventos/{chave}")
def eventos(chave: str, limite: int = 20):
    """Últimos eventos (entradas/saídas) de um bloco — para histórico do painel."""
    config = carregar_config()
    if chave not in config.estacionamentos:
        raise HTTPException(status_code=404, detail=f"'{chave}' não existe.")
    repo = _repo()
    try:
        cur = repo._conn.execute(
            """SELECT e.instante_s, e.tipo, e.tracker_id, e.ocupadas, e.livres
               FROM eventos e
               JOIN execucoes x ON x.id = e.execucao_id
               WHERE x.estacionamento = ?
               ORDER BY e.id DESC LIMIT ?""",
            (chave, limite),
        )
        return {"estacionamento": chave, "eventos": [dict(r) for r in cur.fetchall()]}
    finally:
        repo.fechar()


# ---------------------------------------------------------------------------
# Entrada direta (python scripts/api.py)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import uvicorn
    # Passa o objeto 'app' direto (não a string "scripts.api:app"),
    # evitando o ModuleNotFoundError quando o cwd não está no PYTHONPATH.
    uvicorn.run(app, host="0.0.0.0", port=8000)
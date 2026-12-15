"""Script de inicialização automática do IntelPark.

Inicia todos os componentes do sistema com um único comando:
  - API FastAPI (porta 8000)
  - Processamento dos 3 blocos (H, A/B, C) em paralelo com detecção de estacionados
  - Abre o painel no navegador automaticamente

Uso:
    .\\.venv\\Scripts\\python.exe scripts\\iniciar_sistema.py
"""
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from threading import Thread

# Configurações
RAIZ = Path(__file__).resolve().parent.parent
API_PORT = 8000
PAINEL_PORT = 3000
URL_PAINEL = f"http://localhost:{PAINEL_PORT}"

# Blocos a processar. A ocupação inicial vem do config (ocupacao_inicial).
# O bloco C só conta de dia (à noite os faróis ofuscam a câmara): começa às
# 12:25 do vídeo e corre o detetor só na faixa de entrada, como no player.
BLOCOS = {
    "bloco_h": {"inicio": 30, "duracao": 0},
    "bloco_ab": {"inicio": 30, "duracao": 0},
    "bloco_c": {"inicio": 745, "duracao": 0, "recorte": (1240, 80, 1920, 760)},
}


def rodar_api():
    """Inicia a API FastAPI."""
    print("🚀 Iniciando API FastAPI...")
    subprocess.run(
        [sys.executable, str(RAIZ / "scripts" / "api.py")],
        cwd=RAIZ,
        env={**__import__("os").environ, "PYTHONPATH": "src"},
    )


def rodar_bloco(chave: str, inicio: float, duracao: float, recorte=None):
    """Inicia o processamento de um bloco em loop (reinicia quando termina)."""
    print(f"📹 Iniciando {chave}...")
    while True:
        cmd = [
            sys.executable, str(RAIZ / "scripts" / "contar.py"),
            "--estacionamento", chave,
            "--inicio", str(inicio),
            "--duracao", str(duracao),
            "--sem-video",
            "--salvar-frames",
        ]
        if recorte:
            cmd += ["--recorte", *[str(v) for v in recorte]]
        subprocess.run(
            cmd,
            cwd=RAIZ,
            env={**__import__("os").environ, "PYTHONPATH": "src"},
        )
        print(f"🔄 {chave} reiniciado...")
        time.sleep(2)


def main():
    print("=" * 60)
    print("🅿️  IntelPark - Sistema de Inicialização Automática")
    print("=" * 60)
    print()

    # 1. Iniciar API em background
    api_thread = Thread(target=rodar_api, daemon=True)
    api_thread.start()
    print("⏳ Aguardando API iniciar...")
    time.sleep(3)

    # 2. Iniciar os 3 blocos em paralelo
    processos = []
    for chave, config in BLOCOS.items():
        t = Thread(
            target=rodar_bloco,
            args=(chave, config["inicio"], config["duracao"], config.get("recorte")),
            daemon=True,
        )
        t.start()
        processos.append(t)

    print("⏳ Aguardando detecção inicial de carros...")
    time.sleep(15)  # Mais tempo para a detecção inicial

    # 3. Abrir o painel no navegador
    print(f"🌐 Abrindo painel em {URL_PAINEL}...")
    webbrowser.open(URL_PAINEL)

    print()
    print("=" * 60)
    print("✅ Sistema iniciado com sucesso!")
    print("   - API: http://localhost:8000")
    print("   - Painel: http://localhost:3000")
    print("   - Swagger: http://localhost:8000/docs")
    print("=" * 60)
    print()
    print("⚠️  Mantenha este terminal aberto. Pressione Ctrl+C para parar.")
    print()

    # Mantém o script rodando
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n🛑 Sistema encerrado.")


if __name__ == "__main__":
    main()
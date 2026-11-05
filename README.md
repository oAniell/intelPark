# IntelPark

Gestão inteligente de vagas para os estacionamentos do SENAI. O IntelPark
observa as câmaras de segurança que já existem, conta os veículos que entram e
saem de cada pátio e mantém, em tempo quase real, quantas vagas estão livres.

> Trabalho académico da unidade curricular de Big Data, Analytics e IA do SENAI.
> O contexto completo e o plano por etapas estão em
> [CONTEXTO_E_PLANO.md](CONTEXTO_E_PLANO.md).

**Sumário**

1. [Visão de produto](#1-visão-de-produto)
2. [Estado atual](#2-estado-atual)
3. [Como executar](#3-como-executar)
4. [Como funciona — visão técnica](#4-como-funciona--visão-técnica)
5. [Validação e resultados](#5-validação-e-resultados)
6. [Limitações conhecidas](#6-limitações-conhecidas)
7. [Referência de scripts e configuração](#7-referência-de-scripts-e-configuração)
8. [Estrutura do repositório](#8-estrutura-do-repositório)

---

## 1. Visão de produto

### O problema

A portaria não sabe, em tempo real, quantas vagas restam em cada pátio. O
resultado é conhecido: filas na entrada, condutores a circular à procura de
vaga num pátio que já está cheio e stress operacional nas horas de ponta.

### A solução

Em vez de instalar sensores por vaga, o IntelPark reaproveita as câmaras de
CFTV existentes e responde a uma pergunta simples — **quantos carros entraram e
quantos saíram?** — a partir da qual se calcula a ocupação:

```text
vagas ocupadas = ocupação inicial + entradas − saídas
vagas livres   = capacidade total − vagas ocupadas
```

Porquê contar entradas/saídas e não olhar para as vagas? As câmaras têm ângulo
rasante: os carros da frente escondem as vagas do fundo. Detetar cada vaga
individualmente seria pouco fiável; contar quem passa no portão não depende
disso.

### Para quem

| Utilizador | O que ganha |
| --- | --- |
| **Portaria** | Vagas livres por pátio num ecrã, com sinalização visual (livre / quase cheio / cheio) |
| **Gestão do campus** | Histórico de ocupação e fluxo: picos de entrada, horas em que cada pátio enche |
| **Analistas** | Perguntas em linguagem natural sobre os dados ("a que horas o H chegou a 90%?") |

### Roadmap

| Etapa | Entrega | Estado |
| --- | --- | --- |
| 0 | Ambiente reproduzível | ✅ Concluída |
| 1 | Deteção de veículos (YOLOv8) | ✅ Concluída |
| 2 | Rastreamento e contagem de entradas/saídas | ✅ Bloco H validado (falta referência manual) |
| 3 | Persistência em SQLite | ✅ Concluída |
| 4 | Dashboard da portaria (Streamlit + Plotly) | ⬜ Por fazer |
| 5 | Assistente de consultas (Gemini + LangChain, Text-to-SQL) | ⬜ Por fazer |
| 6 | Integração e demonstração | ⬜ Por fazer |

**Fora do âmbito:** cancelas automáticas, leitura de matrículas, instalação de
hardware, mapeamento vaga a vaga.

---

## 2. Estado atual

O pipeline de visão e a persistência (Etapas 1 a 3) estão implementados e a
correr sobre as gravações reais do **bloco H**. Hoje o sistema recebe um vídeo e
produz:

- os **eventos** (entrada/saída, hora real, ocupação resultante) numa base
  **SQLite**, gravados à medida que acontecem, e também em CSV;
- um **vídeo anotado** com as caixas, IDs, trajetórias e o contador de vagas;
- **folhas de conferência** em imagem para validar cada evento manualmente.

### Gravações disponíveis

Sete cortes de 1 h, gravados ao início da noite (~18h–19h), horário de saída:

| Estacionamento | Câmaras | Câmara de entrada/saída | Estado |
| --- | --- | --- | --- |
| **H** | `ch96` (H 1), `ch97` (H 2), `ch98` (H 3) | **`ch96`** | calibrado |
| A/B | `ch87` (A/B 1), `ch88` (A/B 2) | a confirmar | por calibrar |
| C | `ch92` (C Esc.), `ch93` (C Rampa) | a confirmar | por calibrar |

Todas em 1920x1080 a 25–30 fps, exceto `ch93` (1280x960, 24 fps).

### O vídeo não corre em tempo real

O gravador do CFTV não grava a ritmo constante: os 60 min do `corte_ch96`
cobrem **~1h40 de relógio** (17:59:59 → 19:40:28). A hora real de cada evento
é obtida de uma tabela de calibração (segundo do vídeo → hora mostrada pela
câmara na imagem), lida a cada 5 min e interpolada — ver
`[estacionamentos.bloco_h.relogio]`. Precisão ~1 min.

### Valores provisórios

| Parâmetro | Valor atual | Pendência |
| --- | --- | --- |
| `capacidade_total` (todos os pátios) | 60 | Contar as vagas no local |
| `ocupacao_inicial` (bloco H) | 40 | Conferir no local ou com a portaria |

Os números absolutos de vagas livres só serão reais quando estes dois valores
forem confirmados. As **contagens de entradas e saídas** não dependem deles.

---

## 3. Como executar

### Requisitos

- Windows com PowerShell
- Python 3.12 (mínimo 3.11 — o projeto usa `tomllib` da biblioteca padrão)
- ~3 GB livres para as gravações; GPU **não** é necessária

### Instalação

```powershell
git clone https://github.com/oAniell/intelPark.git
cd intelPark

python -m venv .venv
.\.venv\Scripts\Activate.ps1

# PyTorch para CPU (índice próprio, evita descarregar pacotes CUDA)
python -m pip install -r requirements-torch.txt

# Restantes dependências e o próprio projeto (modo editável)
python -m pip install -r requirements.txt
python -m pip install -e .
```

> Em ligações lentas o wheel do PyTorch (~124 MB) pode cair a meio. O `pip`
> retoma downloads incompletos: basta repetir o comando.
>
> Se o PowerShell bloquear a ativação do venv:
> `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned`

### Configuração

```powershell
Copy-Item config\intelpark.example.toml config\intelpark.toml
Copy-Item .env.example .env
```

Copie as gravações para `videos\` (ex.: `videos\corte_ch96.mp4`). O exemplo já
vem com o bloco H calibrado; `config\intelpark.toml`, `.env`, `videos\`,
`data\` e `output\` não são versionados.

### Verificar o ambiente

```powershell
.\.venv\Scripts\python.exe scripts\check_env.py --etapa 2
```

Confirma interpretador, venv, dependências, diretórios, configuração e vídeos.
Termina com código 0 quando está tudo pronto para a etapa pedida; dependências
de etapas posteriores aparecem como pendências, não como falhas.

### Início rápido — contar o bloco H

```powershell
# Um trecho de 2 min a partir dos 15:40, com vídeo anotado (~1 min a processar)
.\.venv\Scripts\python.exe scripts\contar.py --inicio 940 --duracao 120

# A hora inteira, só eventos (~20–25 min em CPU)
.\.venv\Scripts\python.exe scripts\contar.py --duracao 0 --sem-video

# Folhas de imagem para conferir cada evento
.\.venv\Scripts\python.exe scripts\conferir_eventos.py output\contagem\corte_ch96_0s_origem_destino_eventos.csv

# Estado atual e histórico guardados na base SQLite
.\.venv\Scripts\python.exe scripts\consultar_base.py ocupacao
.\.venv\Scripts\python.exe scripts\consultar_base.py execucoes
.\.venv\Scripts\python.exe scripts\consultar_base.py eventos 1
```

Exemplo de saída do `contar.py`:

```text
Estacionamento H | corte_ch96.mp4 | trecho 0:20:05 +0:00:50 | método origem_destino, ...
Execução #2 registada em ...\data\intelpark.db
  0:20:27  [18:20:37]  <- saida   id=30    ocupadas= 43  livres= 17
  0:20:29  [18:20:40]  -> entrada id=76    ocupadas= 44  livres= 16

Resumo
  entradas: 1   saídas: 1
  ocupação final: 44/60 (73%), livres 16
  50s de vídeo em 16s (3.10x tempo real)
  base: execução #2 (concluida) em ...\data\intelpark.db
```

Cada evento mostra o tempo no vídeo e, entre parênteses retos, a hora real.

Para acompanhar uma execução longa a correr noutro terminal, redirecione a
saída para um ficheiro e siga-o:

```powershell
.\.venv\Scripts\python.exe scripts\contar.py --duracao 0 --sem-video > output\contagem.log
Get-Content output\contagem.log -Wait -Tail 20
```

### Testes

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

38 testes, sem dependência de vídeo nem do modelo: ocupação (limites,
saturação), os dois contadores com trajetórias sintéticas (sentido, manobras,
caixas a tremer, trajetórias simultâneas, carro que entra e estaciona à vista),
o relógio (interpolação, extrapolação) e a base (persistência após reabrir,
execuções órfãs, restrições do esquema, versões).

---

## 4. Como funciona — visão técnica

### Arquitetura

```mermaid
flowchart LR
    V[Gravação / câmara<br/>CFTV 1080p] --> L[Leitura com amostragem<br/>1 em cada 3 frames]
    L --> D[Deteção<br/>YOLOv8n · só carros]
    D --> T[Rastreamento<br/>ByteTrack · IDs persistentes]
    T --> C{Contador}
    C -->|origem_destino| OD[Zona onde a trajetória<br/>nasce e termina]
    C -->|linha| LZ[Cruzamento de linha<br/>supervision.LineZone]
    OD --> O[Ocupação<br/>0 ≤ ocupadas ≤ capacidade]
    LZ --> O
    R[Relógio calibrado<br/>vídeo → hora real] --> DB
    O --> DB[(SQLite<br/>execucoes · eventos<br/>v_ocupacao_atual)]
    DB -.-> DASH[Dashboard<br/>Etapa 4]
    DB -.-> IA[Assistente IA<br/>Etapa 5]
```

| Componente | Módulo | Tecnologia |
| --- | --- | --- |
| Configuração validada | `src/intelpark/config.py` | TOML (`tomllib`) + dataclasses |
| Leitura de vídeo e deteção | `src/intelpark/deteccao.py` | OpenCV, `ultralytics` YOLOv8n |
| Rastreamento | `src/intelpark/deteccao.py` | ByteTrack do `ultralytics` |
| Contagem | `src/intelpark/contagem.py` | `supervision` + lógica própria |
| Ocupação | `src/intelpark/ocupacao.py` | Python puro |
| Hora real | `src/intelpark/relogio.py` | interpolação linear por troços |
| Persistência | `src/intelpark/persistencia.py` | SQLite (`sqlite3`, modo WAL) |

### 1. Leitura e deteção

O vídeo é lido com OpenCV processando **1 em cada 3 frames** (~10 fps
efetivos); os frames descartados usam `grab()`, que não descodifica a imagem.
Cada frame passa pelo **YOLOv8n** (o modelo mais pequeno da família, adequado a
CPU) restrito à classe COCO **carro**: motas, autocarros e camiões ficam de
fora por decisão do projeto, já que não ocupam as vagas contabilizadas.

### 2. Rastreamento

O **ByteTrack** associa as deteções entre frames e dá a cada veículo um ID
estável. Usa-se a implementação embutida no `ultralytics` — o `supervision`
deixou de incluir o seu próprio ByteTrack a partir da 0.26. Os parâmetros vêm
de `[rastreamento]`; `limiar_perda_track = 30` frames processados significa que
um veículo pode desaparecer até ~3 s (oclusão, faróis) sem perder o ID.

### 3. Contagem — dois métodos

A posição de cada veículo é a **base da caixa** (centro inferior): numa câmara
rasante é o ponto que melhor representa onde o carro está no chão.

**`origem_destino` (usado no bloco H).** Cada trajetória é classificada pela
zona onde nasce e para onde vai:

| Trajetória | Resultado | Quando é registado |
| --- | --- | --- |
| nasce na zona do portão e vai para o pátio | **entrada** | assim que sai da zona |
| vem do pátio e desaparece na zona do portão | **saída** | quando o ID expira (~3 s) |
| portão → pátio → portão (entrou e desistiu) | entrada + saída | idem |
| começa e acaba do mesmo lado | nada | manobra ou carro parado |

A entrada não espera pelo fim da trajetória porque um carro que entra e
estaciona à vista da câmara continua a ser rastreado até ao fim do vídeo. A
saída tem de esperar: até o ID expirar, o veículo ainda pode reaparecer.

Filtros: deslocamento mínimo de 150 px entre origem e destino (caixas a tremer)
e pelo menos 3 observações (deteções espúrias). Trajetórias presentes logo no
primeiro frame não geram entrada: são carros que já estavam no pátio.

**`linha`.** `supervision.LineZone`: conta quando a base da caixa atravessa uma
linha virtual, exigindo 2 frames do outro lado para confirmar. Mais simples,
mas exige que o rastreamento *veja* o cruzamento.

#### Porque o bloco H usa origem/destino

No bloco H entrada e saída partilham o portão ao fundo do corredor da câmara
`ch96`: quem vem em direção à câmara está a entrar, quem se afasta está a sair.
A contagem tem de acontecer logo no portão — mais perto da câmara perder-se-iam
os carros que estacionam na fileira do fundo — e é precisamente aí que a deteção
é pior: veículos pequenos e faróis a ofuscar a câmara à noite.

Com uma linha no portão, os rastros começavam ou acabavam em cima da linha e o
cruzamento não era registado. O método origem/destino só precisa de saber onde
cada trajetória começa e acaba, o que tolera rastros que nascem tarde ou morrem
cedo (ver [resultados](#5-validação-e-resultados)).

### 4. Ocupação

`Ocupacao` aplica cada evento ao estado e mantém a ocupação entre 0 e a
capacidade. Quando um evento empurraria o valor para fora desse intervalo, é
registado na mesma mas marcado como **saturado** — o erro fica visível nos dados
em vez de ser escondido (normalmente indica uma ocupação inicial errada).

O sistema recusa-se a calcular vagas livres enquanto `capacidade_total = 0`, e a
contar enquanto a linha ou a zona do portão não estiverem calibradas: falha com
uma mensagem explícita em vez de produzir números silenciosamente errados.

### 5. Persistência (SQLite)

A base fica em `data\intelpark.db` (`[dados].sqlite`):

| Objeto | Conteúdo |
| --- | --- |
| `execucoes` | um processamento de vídeo: estacionamento, vídeo, método, parâmetros (JSON), capacidade e ocupação inicial usadas, estado, totais |
| `eventos` | uma entrada/saída: hora real, segundo do vídeo, tipo, `tracker_id`, ocupadas/livres depois do evento, `saturado` |
| `v_ocupacao_atual` | estado atual de cada estacionamento (execução mais recente) — o que o dashboard vai ler |

Comportamentos definidos:

- **Gravação contínua:** cada evento é gravado (commit) assim que acontece;
  um processamento interrompido não perde o que já contou.
- **Leitura concorrente:** modo WAL, para o dashboard ler enquanto o
  `contar.py` escreve.
- **Reinício:** cada processamento é uma execução nova. Começa da
  `ocupacao_inicial` da configuração, ou da última ocupação gravada com
  `contar.py --continuar`.
- **Interrupções:** `Ctrl+C` fecha a execução como `interrompida`; se o
  processo morrer sem a fechar, a execução é marcada `interrompida` na
  próxima abertura da base.
- **Limites:** eventos que empurrariam a ocupação abaixo de 0 ou acima da
  capacidade são gravados com `saturado = 1`.
- **Esquema versionado** (`PRAGMA user_version`), para migrações futuras.
- `consultar_base.py importar CSV` carrega um CSV antigo como execução,
  recalculando a ocupação pela ordem temporal.

### Desempenho (CPU, sem GPU)

A máquina de desenvolvimento tem uma Radeon 840M integrada, sem CUDA; o PyTorch
no Windows não suporta ROCm. Tudo corre em CPU:

| Operação | Velocidade | 1 h de vídeo |
| --- | --- | --- |
| Inferência YOLOv8n, 640 px | ~37 ms/frame | — |
| Contagem sem vídeo anotado | ~2,8–3x tempo real | ~20–25 min |
| Contagem com vídeo anotado | ~0,7–1x tempo real | ~60–80 min |
| Inferência a 1280 px | ~1x tempo real | ~60 min |

Folga suficiente para operação em tempo real por câmara. Se for preciso mais,
o plano B é exportar o modelo para ONNX e usar ONNX Runtime com DirectML (iGPU).

---

## 5. Validação e resultados

### Como se valida

1. **Mapa de movimento** (`mapa_movimento.py`) — onde e quando os veículos se
   movem ao longo da hora; dá a lista de trechos com atividade.
2. **Contagem** sobre o vídeo inteiro (`contar.py`).
3. **Folhas de conferência** (`conferir_eventos.py`) — 3 frames por evento;
   cada um é confirmado a olho como certo ou falso positivo.
4. **Passagens perdidas** — trechos com atividade e sem evento são rastreados
   e inspecionados para encontrar carros que passaram sem ser contados.

### Bloco H, trechos conhecidos (`ch96`)

| Trecho | O que aconteceu | Método `linha` | Método `origem_destino` |
| --- | --- | --- | --- |
| 3:45–3:55 | carro a manobrar junto ao portão | 4 eventos falsos | nenhum ✅ |
| 15:56 | saída | ✅ | ✅ |
| 16:10 | entrada (estaciona no fundo) | perdida | ✅ |
| 20:27 | saída | perdida | ✅ |
| 20:29 | entrada com faróis a ofuscar | perdida | ✅ |
| 35:45 | saída | perdida | ✅ |

### Bloco H, hora completa (`ch96`, só carros)

| | Método `linha` | Método `origem_destino` |
| --- | --- | --- |
| Entradas / saídas | 4 / 7 | **14 / 10** |
| Eventos conferidos como corretos | 5 | 17 |
| Manobras contadas como eventos | 1 (4 eventos) | 2 (2 pares saída+entrada, saldo 0) |
| Ambíguos | 2 | 3 — carros que entram e viram logo para a fileira do fundo |
| Passagens perdidas encontradas | ≥ 3 | nenhuma nos trechos verificados |
| Ocupação (início 40) | — | 40 → 44 (73 %) |

O saldo positivo entre ~18h e 19h40 é coerente com a chegada dos alunos dos
cursos noturnos — a confirmar com a contagem manual.

Para uma métrica de precisão rigorosa falta uma **contagem manual de
referência** da hora gravada (horário de cada entrada e saída).

---

## 6. Limitações conhecidas

- **Erros acumulam-se.** A ocupação é uma soma: cada evento perdido ou a mais
  fica até alguém corrigir a ocupação. Em produção será preciso um ponto de
  reacerto (ex.: ocupação conhecida a uma hora fixa).
- **Valores provisórios.** Capacidade (60) e ocupação inicial (40) ainda não
  foram confirmadas no local.
- **Atraso das saídas** no método `origem_destino`: uma saída só é emitida
  quando o ID expira (~3 s), embora leve o instante real. As entradas são
  imediatas.
- **Manobras junto ao portão** (marcha-atrás, carro a arrumar-se na fileira do
  fundo) podem gerar um par saída+entrada. O saldo fica certo, mas o histórico
  de eventos mostra fluxo a mais.
- **Hora real com ~1 min de precisão:** depende da tabela de calibração do
  relógio, lida a olho.
- **Carro parado dentro da zona do portão** no início da gravação e que depois
  sai não é contado (nasce e termina na zona).
- **Noite e faróis** são o pior caso da deteção; ainda não há gravações diurnas
  para comparar.
- **Só um pátio calibrado.** A/B e C ainda precisam de confirmar a câmara de
  entrada e definir a zona do portão.

---

## 7. Referência de scripts e configuração

### Scripts

Todos correm com `.\.venv\Scripts\python.exe scripts\<script>.py`; `--help`
mostra as opções.

| Script | Para quê | Saída |
| --- | --- | --- |
| `check_env.py [--etapa N]` | Diagnóstico do ambiente | consola |
| `inspecionar_videos.py [--frames N]` | Metadados e frames de amostra | `output\frames\` |
| `detectar.py VIDEO [--inicio --duracao]` | Deteção (Etapa 1) num trecho | `output\deteccao\*.mp4` |
| `mapa_movimento.py [VIDEOS] [--passo S]` | Mapa de calor e atividade por instante | `output\movimento\` |
| `calibrar_linha.py [--instante S]` | Posicionar a linha (janela interativa) | bloco TOML na consola |
| `contar.py [--inicio --duracao --metodo ...]` | Rastreamento e contagem (Etapa 2) | `output\contagem\` |
| `conferir_eventos.py CSV` | Folhas de imagem por evento | `output\contagem\*_conferencia\` |
| `consultar_base.py SUBCOMANDO` | Consultar a base (`ocupacao`, `execucoes`, `eventos ID`) ou importar um CSV (`importar CSV`) | consola, `data\intelpark.db` |

Opções úteis do `contar.py`: `--duracao 0` (vídeo inteiro), `--sem-video`
(mais rápido), `--metodo linha|origem_destino`, `--linha X1 Y1 X2 Y2` (testar
uma linha sem editar a configuração), `--ocupacao-inicial N`, `--continuar`
(parte da última ocupação gravada), `--sem-base` (não grava na base),
`--resolucao 1280`.

### Configuração (`config\intelpark.toml`)

```toml
[app]
estacionamento_ativo = "bloco_h"

[estacionamentos.bloco_h]
nome = "Estacionamento H"
capacidade_total = 60          # provisório
ocupacao_inicial = 40          # provisório
video = "corte_ch96.mp4"       # câmara que vê a entrada/saída
metodo = "origem_destino"      # ou "linha"

[estacionamentos.bloco_h.portao]          # usado por origem_destino
poligono = [[870, 0], [1060, 0], [1190, 230], [830, 230]]

[estacionamentos.bloco_h.relogio]         # tempo do vídeo -> hora real
pontos = [[0, "2026-08-27 17:59:59"], [300, "2026-08-27 18:04:59"], ...]

[estacionamentos.bloco_h.linha]           # usado por linha
inicio = [1150, 100]
fim = [860, 100]
sentido = "normal"             # "invertido" troca entradas e saídas

[deteccao]
modelo = "yolov8n.pt"
confianca_minima = 0.30
resolucao_inferencia = 640
amostragem_frames = 3

[rastreamento]
limiar_perda_track = 30        # frames processados (~3 s) até o ID expirar
```

O ficheiro completo e comentado está em `config\intelpark.example.toml`.

### Calibrar um novo estacionamento

1. Identificar a câmara que vê a entrada/saída e indicá-la em `video`.
2. Correr `mapa_movimento.py` para ver por onde os veículos circulam.
3. Definir a zona do portão (`[portao].poligono`) — os carros estacionados
   têm de ficar **fora** dela — ou a linha, com `calibrar_linha.py`.
4. Correr `contar.py` em trechos com atividade e conferir com
   `conferir_eventos.py`; ajustar e repetir.

---

## 8. Estrutura do repositório

```text
intelPark/
├── config/
│   ├── intelpark.example.toml   # modelo versionado (bloco H já calibrado)
│   └── intelpark.toml           # configuração local (ignorada)
├── data/                        # base SQLite intelpark.db (conteúdo ignorado)
├── output/                      # vídeos anotados, CSV, folhas (ignorados)
├── scripts/
│   ├── check_env.py             # diagnóstico do ambiente
│   ├── inspecionar_videos.py    # metadados e frames de amostra
│   ├── detectar.py              # Etapa 1: deteção num trecho de vídeo
│   ├── mapa_movimento.py        # onde e quando os veículos circulam
│   ├── calibrar_linha.py        # posicionar a linha virtual (interativo)
│   ├── contar.py                # Etapa 2: rastreamento e contagem
│   ├── conferir_eventos.py      # folhas de imagens para validar eventos
│   └── consultar_base.py        # Etapa 3: consultar a base / importar CSV
├── src/intelpark/
│   ├── config.py                # carregamento e validação da configuração
│   ├── deteccao.py              # leitura com amostragem, YOLOv8, ByteTrack
│   ├── contagem.py              # contadores: linha e origem/destino
│   ├── ocupacao.py              # estado de ocupação (limites 0..capacidade)
│   ├── relogio.py               # tempo do vídeo -> hora real
│   └── persistencia.py          # Etapa 3: base SQLite
├── tests/                       # unittest: ocupação, contadores, relógio, base
├── videos/                      # gravações (conteúdo ignorado)
├── CONTEXTO_E_PLANO.md          # contexto, plano por etapas e decisões
├── pyproject.toml
├── requirements-torch.txt       # PyTorch CPU (índice próprio)
└── requirements.txt             # restantes dependências
```

As pastas `data/`, `output/` e `videos/` são versionadas vazias (`.gitkeep`).
Os pesos do modelo (`*.pt`) são descarregados pelo `ultralytics` na primeira
execução e não são versionados.

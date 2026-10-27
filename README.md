# IntelPark

Sistema de gestão inteligente de vagas para o estacionamento do SENAI. Estima a
lotação do pátio em tempo quase real contando veículos que cruzam uma linha
virtual, e apresenta o resultado num dashboard para a portaria.

O contexto completo, as decisões de arquitetura e o plano por etapas estão em
[CONTEXTO_E_PLANO.md](CONTEXTO_E_PLANO.md). Este ficheiro cobre apenas como
instalar e executar.

## Estado atual

Etapa 0 (preparação do ambiente) concluída. A deteção de veículos (Etapa 1)
ainda não está implementada.

Pendências conhecidas, registadas na configuração como valores a zero:

| Pendência | Onde | Como resolver |
| --- | --- | --- |
| Capacidade total do pátio | `capacidade_total` | Contar as vagas no local |
| Ocupação no instante inicial | `ocupacao_inicial` | Conferir manualmente um frame do vídeo |
| Coordenadas da linha virtual | `[...linha]` | Calibrar sobre um frame real (Etapa 2) |
| Gravações de vídeo | `videos/` | Copiar da pasta partilhada do professor |
| Chave da Gemini API | `.env` | Só necessária na Etapa 5 |

O sistema recusa-se a calcular vagas livres enquanto a capacidade for zero, em
vez de produzir números silenciosamente errados.

## Requisitos

- Windows com PowerShell
- Python 3.12 (3.11 é o mínimo; o projeto usa `tomllib` da biblioteca padrão)

### Nota sobre hardware

A máquina de desenvolvimento usada neste projeto tem uma Radeon 840M integrada,
que não suporta CUDA, e o PyTorch no Windows não suporta ROCm. A inferência corre
portanto em **CPU**, o que motiva duas escolhas registadas em
`config/intelpark.example.toml`:

- modelo `yolov8n` (o mais pequeno da família YOLOv8);
- `amostragem_frames = 3`, processando 1 em cada 3 frames. Num vídeo a 30 fps
  isso dá ~10 fps efetivos, que deve bastar para veículos lentos num corredor.
  **Esta premissa ainda não foi validada** com vídeo real: é preciso confirmar
  que o ByteTrack não perde IDs a essa taxa.

Se o tempo de processamento se tornar impraticável, o plano B é exportar o modelo
para ONNX e usar ONNX Runtime com DirectML, que aproveita a iGPU.

## Instalação

```powershell
git clone https://github.com/oAniell/intelPark.git
cd intelPark

# Ambiente virtual
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# PyTorch para CPU (índice próprio, evita arrastar pacotes CUDA)
python -m pip install -r requirements-torch.txt

# Restantes dependências e o próprio projeto
python -m pip install -r requirements.txt
python -m pip install -e .
```

> Em ligações lentas o wheel do PyTorch (~124 MB) pode cair a meio. O `pip`
> retoma downloads incompletos, por isso basta repetir o comando até concluir.

Se o PowerShell bloquear a ativação do venv, autorize scripts para o utilizador
atual:

```powershell
Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
```

## Configuração

```powershell
Copy-Item config\intelpark.example.toml config\intelpark.toml
Copy-Item .env.example .env
```

Ambos os ficheiros resultantes são ignorados pelo Git, para que cada pessoa
tenha os seus caminhos, calibrações e chaves. Edite `config\intelpark.toml` e
preencha as pendências da tabela acima.

Coloque as gravações em `videos\` e indique o nome do ficheiro no campo `video`
do estacionamento correspondente. O conteúdo de `videos\`, `data\` e `output\`
não é versionado.

## Verificar o ambiente

```powershell
.\.venv\Scripts\python.exe scripts\check_env.py
```

O script confirma o interpretador, o venv, as dependências, os diretórios, a
configuração e os vídeos disponíveis. Termina com código 0 quando o ambiente
está pronto para a etapa pedida.

Para validar o ambiente de uma etapa posterior antes de a começar:

```powershell
.\.venv\Scripts\python.exe scripts\check_env.py --etapa 1
```

Dependências de etapas mais avançadas que a pedida aparecem como pendências em
vez de falhas, o que permite avançar por etapas sem instalar tudo de uma vez.

## Estrutura

```text
intelPark/
├── config/
│   ├── intelpark.example.toml   # modelo versionado
│   └── intelpark.toml           # configuração local (ignorada)
├── data/                        # base SQLite (conteúdo ignorado)
├── output/                      # vídeos anotados e relatórios (ignorados)
├── scripts/
│   └── check_env.py             # diagnóstico do ambiente
├── src/intelpark/
│   ├── __init__.py
│   └── config.py                # carregamento e validação da configuração
├── videos/                      # gravações (conteúdo ignorado)
├── .env.example                 # modelo para as chaves de API
├── CONTEXTO_E_PLANO.md          # contexto e plano por etapas
├── pyproject.toml               # metadados e instalação do pacote
├── requirements-torch.txt       # PyTorch CPU (índice próprio)
└── requirements.txt             # restantes dependências
```

As pastas `data/`, `output/` e `videos/` são versionadas vazias (via `.gitkeep`)
para que um clone novo tenha a estrutura que o `check_env.py` espera. Os pesos do
modelo (`*.pt`) são descarregados automaticamente pelo `ultralytics` na primeira
execução e não são versionados.

## Como funciona a contagem

As câmaras têm ângulo rasante, pelo que veículos à frente ocultam vagas ao fundo.
Mapear cada vaga com polígonos é inviável neste cenário. Em vez disso conta-se
cruzamentos de uma linha virtual no corredor principal:

```text
vagas ocupadas = ocupação inicial + entradas - saídas
vagas livres   = capacidade total - vagas ocupadas
```

A ocupação é limitada ao intervalo entre 0 e a capacidade total. Como o valor é
acumulado, erros de contagem acumulam-se também: daí a importância de calibrar a
linha e de validar o resultado contra uma conferência manual do vídeo.

## Licença

Trabalho académico desenvolvido na unidade curricular de Big Data, Analytics e IA
do SENAI.

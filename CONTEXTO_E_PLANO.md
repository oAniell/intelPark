# IntelPark — Contexto e plano de execução

## Contexto do projeto

O IntelPark é um sistema inteligente de gestão de vagas para o estacionamento do SENAI, desenvolvido no contexto da unidade curricular de Big Data, Analytics e IA. O problema central é a falta de visibilidade, em tempo real, da lotação do pátio para a portaria, o que pode causar filas na entrada, circulação desnecessária de veículos e estresse operacional.

### Limitação técnica e decisão arquitetural

Os testes utilizam gravações de aproximadamente uma hora por câmara. Como as câmaras têm um ângulo rasante (horizontal), veículos mais próximos podem ocultar vagas ao fundo. Por isso, mapear cada vaga individualmente com polígonos não é adequado ao cenário.

A abordagem escolhida é contar veículos que cruzam uma linha virtual no corredor principal, usando deteção e rastreio de objetos com YOLOv8, ByteTrack e `supervision.LineZone`.

**Estimativa de vagas ocupadas:**

```text
Vagas ocupadas = entradas - saídas
Vagas livres = capacidade total - vagas ocupadas
```

O sistema deve tratar a capacidade total como uma configuração conhecida e evitar que a ocupação calculada fique abaixo de zero ou acima da capacidade. A confiabilidade da contagem depende da calibração da linha, da direção de cruzamento e da qualidade do rastreamento.

## Arquitetura prevista

1. **Visão computacional — coleta**
   - Tecnologias: Python, OpenCV, `ultralytics` (YOLOv8), ByteTrack e `supervision`.
   - Responsabilidade: detetar e rastrear veículos no vídeo e contabilizar entradas e saídas ao cruzarem uma linha virtual.
2. **Dados — persistência**
   - Tecnologia inicial: SQLite; PostgreSQL poderá ser considerado se houver necessidade de operação multiutilizador ou maior escala.
   - Responsabilidade: guardar eventos temporais e estado de ocupação, com timestamp, entradas, saídas, vagas ocupadas e vagas livres.
3. **Analytics — dashboard da portaria**
   - Tecnologias: Streamlit e Plotly.
   - Responsabilidade: apresentar vagas livres com sinalização visual e gráficos do histórico de ocupação.
4. **IA generativa — consultas analíticas**
   - Tecnologias previstas: Gemini API e LangChain, com agente Text-to-SQL.
   - Responsabilidade: responder a perguntas em linguagem natural sobre os dados, por exemplo, o minuto de maior fluxo de entrada ou quando o estacionamento atingiu 90% da capacidade.

## Escopo

### Incluído

- Processamento de vídeo gravado.
- Deteção e rastreamento de veículos.
- Contagem de entradas e saídas por linha virtual.
- Registo de eventos e ocupação numa base de dados.
- Dashboard operacional e histórico.
- Assistente conversacional para consultas aos dados.

### Fora do escopo

- Automação de cancelas físicas.
- Leitura automática de matrículas (ALPR).
- Alteração ou instalação de hardware.
- Mapeamento individual de cada vaga por polígonos.

## Planeamento de execução

O trabalho será feito incrementalmente. Cada etapa deve ser validada antes de avançar, mantendo o sistema executável e deixando as decisões de implementação registadas.

### Etapa 0 — Preparar o projeto

- Confirmar estrutura, ambiente Python e versões suportadas.
- Criar `venv` e registar dependências do projeto.
- Definir onde ficam vídeos, código, configuração e dados locais; não versionar vídeos grandes, bases de dados locais nem chaves de API.
- **Concluída quando:** o ambiente é reproduzível e um script Python mínimo executa no VS Code.

### Etapa 1 — Deteção de veículos

- Selecionar um vídeo de teste representativo.
- Executar YOLOv8 para detetar veículos e visualizar as caixas de deteção.
- Verificar classes, desempenho e limitações nas cenas com oclusão.
- **Concluída quando:** o vídeo pode ser processado e as deteções são visualmente verificáveis.

### Etapa 2 — Rastreamento e contagem por linha

- Integrar ByteTrack para associar deteções entre frames.
- Definir e calibrar a linha virtual e a direção de entrada/saída.
- Contabilizar cruzamentos uma única vez por veículo e validar em trechos conhecidos.
- **Concluída quando:** entradas e saídas são contabilizadas com resultados comparados a uma conferência manual do vídeo.

### Etapa 3 — Persistência com SQLite

- Definir o esquema para eventos e ocupação, incluindo timestamps e contagens.
- Implementar criação da base, escrita dos eventos e consulta dos registos.
- Definir comportamento para limites de capacidade, reinício do processamento e timestamps.
- **Concluída quando:** uma execução de teste grava dados consistentes que podem ser consultados após reiniciar o programa.

### Etapa 4 — Dashboard operacional

- Criar a aplicação Streamlit com vagas livres, ocupação e estado visual.
- Apresentar histórico e fluxo de entradas/saídas com Plotly.
- Definir atualização dos dados e comportamento quando não houver dados ou a fonte estiver parada.
- **Concluída quando:** a interface mostra o estado atual e gráficos gerados a partir da base de dados.

### Etapa 5 — Assistente de consultas

- Preparar consultas e esquema de dados acessíveis ao agente.
- Integrar Gemini e LangChain com gestão segura da chave por variável de ambiente.
- Limitar o acesso do agente a consultas apropriadas e validar respostas com perguntas de teste.
- **Concluída quando:** perguntas analíticas de referência recebem respostas fundamentadas nos dados e falhas de configuração são apresentadas claramente.

### Etapa 6 — Integração e demonstração

- Ligar processamento, persistência, dashboard e assistente num fluxo demonstrável.
- Testar um vídeo completo, cenários de oclusão, cruzamentos nos dois sentidos, limites de capacidade e indisponibilidade da API.
- Documentar como instalar, configurar e executar o sistema, bem como as limitações conhecidas.
- **Concluída quando:** outra pessoa consegue reproduzir uma demonstração seguindo as instruções do projeto.

## Riscos e decisões a validar

- **Oclusão e rastreamento:** IDs de rastreamento podem mudar ou perder-se, causando contagens incorretas; a linha e a configuração do tracker devem ser validadas com vídeos reais.
  - *Decisão (Etapa 2, bloco H):* a validação com a câmara `ch96` mostrou que a linha virtual, por ter de ficar no portão, cai onde a deteção é pior (veículos distantes, faróis a ofuscar): perderam-se 3 passagens numa hora e uma manobra gerou 4 eventos. Adotou-se a contagem por **origem/destino da trajetória** (zona do portão vs. pátio), que tolera rastros que começam ou acabam tarde. O `LineZone` continua disponível (`metodo = "linha"`) para comparação e para pátios onde a linha fique numa zona de boa deteção.
- **Contagem acumulada:** erros de entradas/saídas acumulam-se. Deve ser documentado como a ocupação inicial é definida e como se recupera de interrupções.
  - *Decisão (Etapa 3):* cada processamento é uma execução na base SQLite, com os eventos gravados um a um. A ocupação inicial vem da configuração ou, com `--continuar`, da última ocupação gravada. Execuções interrompidas ficam marcadas como tais e mantêm os eventos já contados.
- **Hora real dos eventos:** *(constatado na Etapa 3)* as gravações não correm em tempo real — os 60 min do `corte_ch96` cobrem ~1h40 de relógio. A hora real vem de uma tabela de calibração do relógio mostrado pela câmara, interpolada (precisão ~1 min).
- **Capacidade:** confirmar a capacidade total e o tratamento quando a contagem ultrapassar os limites esperados.
- **Processamento de vídeos:** decidir se o primeiro protótipo processa vídeos offline ou tenta simular operação em tempo real.
- **Assistente Text-to-SQL:** validar consultas e restringir operações à leitura dos dados.
- **Privacidade e armazenamento:** definir retenção e localização dos vídeos e evitar incluir dados sensíveis no repositório.

## Próximo passo

Começar pela Etapa 0: inspecionar os vídeos e recursos disponíveis, confirmar a versão do Python e preparar o ambiente virtual e as dependências mínimas para a deteção. Antes de instalar bibliotecas de visão computacional, verificar o ambiente e os requisitos da máquina.

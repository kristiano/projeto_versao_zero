# Sistema de Personalização de Materiais Didáticos

Sistema acadêmico desenvolvido no âmbito do **Mestrado em Ciência da Computação — UFMA**, cujo objetivo é adaptar automaticamente materiais didáticos em PDF ao perfil cognitivo de cada estudante, com base no modelo de estilos de aprendizagem de **Felder-Silverman (ILS)** integrado à **API Gemini (Google AI)**.

---

## 📂 Arquitetura do Projeto

```text
Mestrado-projeto/
├── main.py                          # Orquestrador do pipeline completo
├── limpar_latex.py                  # Pós-processamento de segurança (LaTeX -> Unicode)
├── requirements.txt                 # Dependências Python (sem bibliotecas de sistema)
├── README.md                        # Este arquivo
├── CHANGELOG.md                     # Histórico de correções e decisões de design
├── .env                             # API key do Gemini — NÃO versionar
├── disciplina.pdf                   # Material base em PDF — fornecido pelo professor
├── materiais_gerados/               # Saída: material_<timestamp>.html e .md
├── testes/
│   └── verificar_par_minimo.py      # Compara dois materiais que diferem só no Ativo/Reflexivo
└── modulos/
    ├── aluno/
    │   └── questionario.py          # Questionário ILS e mapeamento de dimensões
    ├── llm/
    │   ├── gemini_config.py         # Conexão com o Gemini, fallback entre modelos e tratamento de erros
    │   ├── rewrite.py               # Adapta o conteúdo ao perfil do aluno (recorte, chunking + validações)
    │   ├── image_generator.py       # Sugestões de imagem: formata no Visual, remove no Verbal
    │   ├── blocos_atividade.py      # Blocos "Tente agora" (Ativo) / "Pare e reflita" (Reflexivo)
    │   └── assuntos_llm.py          # Reservado para a v2 (escolha de assunto) — não usado hoje
    ├── pdf/
    │   ├── leitor_pdf.py            # Converte PDF → Markdown (pymupdf4llm) + reparo de espaços nas tabelas
    │   ├── gerador_html.py          # Renderiza Markdown → HTML com capa, pronto para impressão
    │   └── assets/
    │       └── ufma_logo.png        # Logo usada na capa (embutida como data URI)
    └── utils/
        └── progresso.py             # Heartbeat de progresso para chamadas bloqueantes (LLM)
```

---

## ⚙️ Como Funciona

Ao executar `python main.py`, o pipeline percorre as seguintes etapas:

### 1. Questionário ILS (`modulos/aluno/questionario.py`)
O aluno responde ao questionário **ILS**, que mapeia as quatro dimensões de Felder-Silverman. A escolha do modelo de IA é **automática** — não há nada a configurar durante a execução:

| Dimensão | Opção A | Opção B |
|---|---|---|
| Compreensão | Sequencial | Global |
| Percepção | Sensorial | Intuitivo |
| Entrada | Visual | Verbal |
| Processamento | Ativo | Reflexivo |

### 2. Conversão PDF para Markdown (`modulos/pdf/leitor_pdf.py`)
O PDF do material é processado via `pymupdf4llm` (versão 1.27). O conteúdo é extraído de forma estruturada para Markdown, garantindo que tabelas e hierarquias sejam preservadas para melhor compreensão da IA.

**Reparo de espaços nas tabelas.** A extração às vezes cola palavras dentro das células de tabela (ex.: `x < yse e somente sey > x`). A IA, ao receber o texto colado, pode "consertar" a frase do jeito errado. Por isso, logo após a conversão, `reparar_espacos_nas_tabelas()` compara cada trecho de célula com a **camada de texto do próprio PDF** e restaura o espaçamento original. O reparo é determinístico e seguro: só altera **espaços** (os demais caracteres precisam coincidir exatamente), só age quando o trecho aparece **uma única vez** no PDF, e não depende de disciplina nem de vocabulário. Cada reparo é listado no terminal (antes → depois).

O sistema prioriza o nome `disciplina.pdf`, mas aceita **qualquer PDF único** na pasta do projeto (com qualquer nome). Se o PDF não render texto suficiente — por ser apenas digitalizações sem OCR possível, estar protegido ou corrompido — o programa aborta com um diagnóstico claro, em vez de gerar um material vazio.

### 3. Adaptação Pedagógica com Chunking (`modulos/llm/rewrite.py`)
Antes da adaptação, o material passa por um **recorte** (`LIMITE_DO_RECORTE`, hoje 14.000 caracteres), sempre cortado em fim de seção, para que o documento final caiba numa sessão de avaliação com alunos (`0` = adaptar o material completo).

O texto é processado em blocos de até **8.000 caracteres**, divididos respeitando fronteiras de parágrafo (para não cortar frases, listas ou tabelas no meio). Cada bloco recebe o **Sumário Global** como contexto para evitar perda de coesão. A IA adapta o **tom, exemplos e estrutura** conforme o perfil ILS — mas nunca a substância do conteúdo original (ver [Regras de Fidelidade e Validação](#-regras-de-fidelidade-e-validação) abaixo).

O prompt é **independente de disciplina**: funciona igualmente para Lógica, História, Química, Direito etc., sem conteúdo específico de uma área embutido.

### 4. Limpeza de LaTeX (`limpar_latex.py`)
Um passo de segurança que varre o material adaptado em busca de sintaxe LaTeX residual (`$...$`, `$$...$$`, comandos como `\land`, `\Rightarrow`, `\sum`), convertendo-a para caracteres **Unicode** (¬, ∧, ∨, →, ⇒, ∑ etc.). Isso garante que o material final seja legível em qualquer dispositivo sem bibliotecas matemáticas. Valores monetários como `R$ 10` não são confundidos com fórmulas.

### 5. Sugestões de Imagem e Blocos de Atividade
- **Entrada — Visual/Verbal (`modulos/llm/image_generator.py`).** Para o perfil **Visual**, a IA insere tags `[SUGESTAO_IMAGEM: ...]`, que viram blocos de citação com um prompt detalhado. **O sistema não gera imagens:** o aluno usa esse prompt para gerar a figura manualmente em outra IA. Para o perfil **Verbal**, qualquer sugestão que tenha escapado é removida (o terminal informa quantas), para que o material Verbal não contenha nenhum elemento visual.
- **Processamento — Ativo/Reflexivo (`modulos/llm/blocos_atividade.py`).** A IA marca atividades com `[TENTE_AGORA: ...]` (Ativo) ou `[PARE_E_REFLITA: ...]` (Reflexivo). Elas viram blocos com classe CSS própria (`.bloco-tente-agora` / `.bloco-pare-e-reflita`), o que permite **contá-las** no HTML final. Blocos do polo oposto são removidos, e se a IA gerar menos de 3 blocos do perfil o programa avisa que o material deve ser gerado de novo.

### 6. Geração da Página HTML Final (`modulos/pdf/gerador_html.py`)
O material é renderizado em uma **página HTML autocontida** (CSS, SVG e logo embutidos; nenhuma dependência externa ou de rede), com identidade visual institucional. A página abre automaticamente no navegador ao final da execução. Para gerar o PDF, o aluno usa a impressão nativa do navegador (`Ctrl+P` / `⌘+P` → *“Salvar como PDF”*) — a página não adiciona botões para isso, já que o navegador resolve nativamente.

**Capa A4** com logo da UFMA, identificação do CCIA e ilustração em SVG (formas geométricas, perfil com trilhas de circuito e rede de nós). O título e o subtítulo são extraídos automaticamente do próprio material — o primeiro `#` vira título e o primeiro parágrafo de texto corrido vira subtítulo —, com o corpo do título ajustado ao comprimento para caber na coluna. O perfil ILS do aluno e a data de geração ficam no rodapé da capa.

**Paleta institucional:** vinho `#6B1230` (títulos e bordas), dourado `#E8B22E` (filetes e barras laterais), turquesa `#1E8F8A` (marcadores e blocos de código), creme `#F5F1EA` (fundos). Títulos de seção com barra dourada à esquerda, texto justificado com hifenização, tabelas com cabeçalho creme que se repete quando a tabela quebra entre páginas.

**Regras `@media print`:** cores de fundo preservadas (`print-color-adjust: exact`), A4 com margens de 25 × 22 mm, controle de órfãs/viúvas, e tabelas, blocos de código e citações que não quebram no meio. A capa usa uma **`@page` nomeada com margem zero**, o que faz o fundo e a ilustração sangrarem até a borda do papel.

> **Crédito:** a identidade visual (capa, paleta e estilo do conteúdo) foi portada do trabalho de [Juliana Costa](https://github.com/JulianaCosta01/api-personalizacao-inteligente), onde foi originalmente escrita para o WeasyPrint. A adaptação para impressão pelo navegador está descrita no [CHANGELOG.md](CHANGELOG.md).

> **Por que HTML em vez de gerar o PDF direto?** A geração de PDF no servidor dependia do WeasyPrint, que por sua vez exige as bibliotecas de sistema Pango e Cairo (instalação via Homebrew no macOS, `apt-get` no Linux) — a maior fonte de atrito de instalação do projeto. Imprimindo pelo navegador, o projeto passa a depender apenas de bibliotecas Python puras.

---

## 🛡️ Regras de Fidelidade e Validação

Ao testar o pipeline com material real, identificamos e corrigimos classes de problema que podem surgir na resposta do modelo de IA. As regras abaixo estão implementadas no prompt de sistema e na validação automática de `modulos/llm/rewrite.py`, e valem para **qualquer disciplina**:

- **Fidelidade ao conteúdo original:** a IA adapta apenas a forma (tom, exemplos de apoio, estrutura) — nunca corrige, questiona ou substitui dados/exemplos/afirmações do material do professor, mesmo que perceba uma possível inconsistência. Isso preserva a rastreabilidade: um erro no material final deve ser atribuível à fonte, não a uma "correção" silenciosa da IA.
- **Proibição de ressalvas e meta-comentários:** não basta não corrigir. A IA também não pode acrescentar notas, ressalvas ou alertas sugerindo que algo no material parece inconsistente — e nunca deve se referir à fonte como uma terceira entidade ("o texto original diz...", "a tabela original indica..."). Para o aluno, o material adaptado é a única fonte; ele não deve sequer perceber que houve um processo de adaptação.
- **Proibição de vazamento de raciocínio interno:** a resposta final deve conter apenas o texto já polido, nunca rascunhos, dúvidas ou autocorreções expostas (ex.: "Self-correction", "Wait,", "Okay, so") nem mistura de inglês em meio ao texto em português.
- **Nenhum conteúdo externo ao material:** a IA não pode citar leis, teoremas, princípios, métodos, autores, normas ou classificações que não estejam no material do professor — mesmo que corretos na literatura da área. Isso mantém o material alinhado ao recorte exato da ementa.
- **Profundidade proporcional ao bloco:** a extensão da resposta acompanha o que está realmente no trecho original. É proibido gerar conteúdo de "preenchimento" sobre tópicos ausentes — o que antes inflava o material e desperdiçava tokens.
- **Uso adequado de tabelas:** tabelas servem para comparar dados curtos lado a lado. Parágrafos longos de análise dentro de células são proibidos (geram linhas altíssimas com colunas vazias, ilegíveis na impressão) — a explicação deve vir em parágrafos abaixo da tabela.

### Validação automática

A função `detectar_vazamento_raciocinio()` varre cada bloco gerado em busca de marcadores que indicam violação dessas regras — tanto raciocínio bruto exposto quanto meta-comentário sobre a fonte. Ao detectar um caso, o sistema reescreve **apenas o trecho afetado** com uma chamada pequena à IA, em vez de regenerar o bloco inteiro.

Os padrões detectam a **forma** do comentário, nunca o assunto, para funcionar em qualquer disciplina sem bloquear conteúdo legítimo. Por exemplo: "a **tabela original** indica..." é sinalizado, enquanto "o **documento original** do Tratado de Tordesilhas" (História), "a **reação original** de Fischer" (Química) e "Tautologia/**Contradição**" (Lógica) passam sem alarme falso.

Além disso, cada bloco adaptado é comparado com o original (`verificar_fidelidade_do_bloco()`, que confere, entre outros pontos, as linhas de tabela). O programa **não interrompe** a geração nesses casos, mas exibe um aviso destacado no terminal e na mensagem final:

| Aviso no terminal | Significado |
|---|---|
| `ADAPTAÇÃO FICOU INCOMPLETA` | Um bloco voltou vazio da IA; ele entra no material com a marca `[ERRO NA ADAPTAÇÃO: ...]` seguida do texto original |
| `POSSÍVEL PERDA DE FIDELIDADE` | O bloco adaptado perdeu conteúdo do professor (ex.: linhas de tabela) |
| `ABAIXO DO MÍNIMO` | Menos blocos "Tente agora" / "Pare e reflita" do que o perfil exige |

Em qualquer desses casos, o material **não deve ser usado com alunos** antes de ser gerado de novo.

Detalhes de quando e por que cada regra foi criada estão no [CHANGELOG.md](CHANGELOG.md).

---

## 🔄 Fluxograma

```mermaid
graph TD
    A[main.py] --> B(questionario.py\nQuestionário ILS)
    B -->|Perfil ILS| H

    A --> C(gemini_config.py\nFallback automático entre modelos)
    C -->|Modelo Ativo| H

    A --> D(leitor_pdf.py\npymupdf4llm + reparo de tabelas)
    D -->|conteudo.md| H

    H(rewrite.py\nAdaptação com Chunking)
    H -->|Markdown Adaptado| L

    L(limpar_latex.py\nLimpeza Unicode)
    L --> I

    I(image_generator.py\nSugestões de imagem)
    I --> N(blocos_atividade.py\nTente agora / Pare e reflita)
    N -->|Markdown Final| J

    J(gerador_html.py\nHTML + CSS de impressão)
    J --> K[(material_final.html)]
    K --> M[Aluno imprime\nCtrl+P → Salvar como PDF]
```

---

## 🚀 Como Executar

### Pré-requisitos

- Python 3.10+
- Um navegador (para visualizar o material e salvar em PDF)

Não há dependências de sistema a instalar: o projeto usa apenas bibliotecas Python puras.

### Instalação

```bash
# Clone o repositório
git clone <url-do-repositorio>
cd Mestrado-projeto

# Crie e ative o ambiente virtual
python -m venv .venv
source .venv/bin/activate

# Instale as dependências
python -m pip install -r requirements.txt
```

### Configuração

Crie um arquivo `.env` na raiz do projeto com sua chave da API Gemini:

```env
GEMINI_API_KEY=sua_chave_aqui
```

> Obtenha sua chave em: [https://aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)

O sistema usa exclusivamente o Gemini, pelo SDK oficial **`google-genai`** (`genai.Client`). O comportamento das chamadas (`modulos/llm/gemini_config.py`) é:

- **Fallback entre modelos:** `gemini-2.5-flash` → `gemini-3.8-flash` → `gemini-3.1-flash-lite`.
- **Erros temporários** (cota 429, 500, 503, 504, falha de rede ou timeout): o mesmo modelo é tentado mais 2 vezes, com espera de 10 s e depois 20 s; persistindo, passa para o próximo modelo.
- **Erros permanentes** (modelo inexistente, requisição inválida): passa direto para o próximo modelo.
- **Chave inválida ou ausente:** o programa para na hora com uma mensagem clara, sem tentar os outros modelos.
- **Timeout de 90 s** por chamada — o sistema não fica travado esperando.
- **Modelo efetivo:** se o Google atender a chamada com um modelo diferente do pedido, o terminal avisa (ex.: `'gemini-2.5-flash' foi atendido pelo modelo 'gemini-3.5-flash-lite'`). Registre o modelo efetivo ao relatar resultados.

### Uso

1. Coloque o material da disciplina em PDF na raiz do projeto (de preferência como `disciplina.pdf` — mas qualquer PDF único na pasta é aceito, com qualquer nome)
2. Execute o programa:

```bash
python main.py
```

3. Responda o questionário ILS no terminal e aguarde a adaptação.
4. Ao final, a página HTML abre automaticamente no navegador. Para guardar uma cópia em PDF, use a impressão do próprio navegador (`Ctrl+P` / `⌘+P`) e escolha *“Salvar como PDF”*.

Os arquivos gerados ficam em `materiais_gerados/`: a página `.html` e a versão em `.md` do conteúdo adaptado.

> **Imagens (perfil Visual):** o material traz blocos "🎨 Sugestão de Imagem" com um prompt pronto. O aluno (ou o professor) cola esse prompt numa IA externa para gerar a figura. Antes de usar a figura, **confira-a com o material do professor** — a descrição da IA pode divergir do desenho original (ex.: um diagrama de conjuntos com a quantidade errada de círculos).

> **Gerar vários materiais sem abrir o navegador:** defina `BROWSER=true` ao executar (`BROWSER=true python main.py`); o HTML é salvo normalmente, mas não é aberto.

---

## 📚 Referências

- Felder, R. M., & Silverman, L. K. (1988). *Learning and Teaching Styles in Engineering Education*.
- Troussas, C. et al. (2020). *Adaptive Learning Rate Based on Entropy*. Entropy, MDPI.
- Vaccaro, M. et al. (2025). *LLM-based Adaptive Content Generation*.
- [pymupdf4llm](https://github.com/pymupdf/RAG) — Extração de PDF otimizada para LLMs
- [Python-Markdown](https://python-markdown.github.io/) — Conversão de Markdown para HTML

---

## ⚠️ Observações e Envio ao GitHub

- O arquivo `.env` **não deve ser versionado**. Para evitar vazamento de chaves de API, certifique-se de ter um arquivo `.gitignore` no projeto. O projeto foi atualizado com um arquivo pronto.
- Os arquivos `.pdf` de origem e os conteúdos em `materiais_gerados/` e os arquivos temporários `.md` também são bloqueados pelo `.gitignore` para não lotar seu repositório.
- Deve subir no GitHub apenas: `main.py`, `limpar_latex.py`, `requirements.txt`, `.gitignore`, a documentação (`README.md`, `CHANGELOG.md`, `Pre-Readme.md`) e a pasta `modulos/` (somente os `.py`, sem `__pycache__`).
- O modelo Gemini é escolhido **automaticamente**, sem interação (ver [Configuração](#configuração)).
- O título da capa vem de `NOME_DA_DISCIPLINA` em `main.py` (hoje `"Lógica de Programação"`). Para outro material, altere esse valor ou deixe-o vazio (`""`) para que o título seja deduzido do próprio PDF.
- Existe um módulo legado `modulos/llm/assuntos_llm.py` (escolha de assunto pelo aluno) reservado para uma segunda versão do projeto — hoje o pipeline adapta o material integral da disciplina, sem essa escolha.
- Para o histórico de correções de bugs e decisões de design, consulte o [CHANGELOG.md](CHANGELOG.md).

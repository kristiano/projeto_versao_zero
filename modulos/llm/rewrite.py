# rewrite.py
# Adaptação do material didático ao perfil de aprendizagem do aluno
# Adaptado de Vaccaro et al. (2025)

import time
import re
from modulos.llm.gemini_config import (
    ErroAutenticacaoAPI,
    QuotaExceededError,
    criar_modelo,
    motivo_da_resposta_vazia,
    texto_da_resposta,
)

# Marca deixada no lugar de um bloco que a IA não adaptou. main.py procura por
# ela para avisar que o material ficou incompleto.
MARCADOR_DE_FALHA = "[ERRO NA ADAPTAÇÃO:"


# Padrões que indicam vazamento de raciocínio interno bruto do modelo
# (rascunho, autocorreção, dúvida em voz alta) na resposta final.
PADROES_VAZAMENTO_RACIOCINIO = [
    r'(?i)self-correction',
    r'(?i)\bops,',
    r'(?i)\bwait,',
    r'(?i)\bactually,',
    r'(?i)\bokay,\s+so\b',
    r'(?i)\bhmm,',
    r"(?i)let'?s\s+re-?evaluate",
    r'(?i)\bi\s+(?:need to|will|should)\s+(?:assume|use|re-?evaluate|check)',
    r'(?i)\b(?:the\s+)?original\s+(?:text|answer)\s+(?:might be|is|was)\s+(?:mistaken|wrong|incorrect|problematic)',
    r'(?i)my apologies',
    r'(?i)vou corrigir\s+(?:e|para)',
    r'(?i)parece haver um erro',
    r'(?i)texto original\s+(?:implica|estava|está)\s+(?:falha|errad[oa])',

    # Meta-comentário sobre o material de origem. O aluno não deve perceber que
    # existe um "texto original" por trás, nem ser alertado sobre supostos erros
    # do professor. Padrões agnósticos de disciplina (não citam nenhum conteúdo
    # específico de área), detectando a FORMA do comentário, não o assunto.
    r'(?i)\b(?:[oa]s?\s+|n[oa]s?\s+)?(?:texto|material|tabela|exemplo|enunciado)\s+original\b',
    r'(?i)\bno\s+original\b',
    r'(?i)\bé\s+inconsistente\s+com\b',
    r'(?i)\binconsistência\s+(?:com|n[oa])\b',
    r'(?i)\bao\s+contrário\s+do\s+que\s+(?:o|a)\s+(?:texto|material|tabela|autor|professor)\b',
    r'(?i)\b(?:notar|note|observar|observe|perceba)\s+a\s+(?:contradição|inconsistência|divergência)\s+com\b',
    r'(?i)\bpara\s+(?:o\s+)?(?:propósito|efeito|fins?)\s+d[oe]\s+exercício\b',
    r'(?i)\bseguimos\s+o\s+valor\s+(?:indicado|apresentado|original)\b',
    r'(?i)\b(?:parece|existe|há)\s+(?:haver\s+)?(?:um\s+)?(?:erro|equívoco|engano)\s+n[oa]\b',
    r'(?i)\bdeveria\s+ser\s+(?:[^.\n]{0,30})?(?:em vez de|e não)\b',
]


def detectar_vazamento_raciocinio(texto: str) -> list:
    """
    Trechos suspeitos de conterem raciocínio interno não filtrado.

    Cada trecho é a LINHA inteira onde o padrão casou, exatamente como está no
    texto: a correção substitui o trecho com str.replace, e uma janela de
    caracteres cortaria um título, uma tag [TENTE_AGORA] ou uma linha de
    tabela no meio, que a reescrita destruiria. Sem repetição, porque dois
    padrões podem casar na mesma linha.
    """
    achados = []
    for padrao in PADROES_VAZAMENTO_RACIOCINIO:
        for m in re.finditer(padrao, texto):
            inicio = texto.rfind("\n", 0, m.start()) + 1
            fim = texto.find("\n", m.end())
            trecho = texto[inicio:fim if fim != -1 else len(texto)].strip()
            if trecho not in achados:
                achados.append(trecho)
    return achados


# Tamanho máximo de cada bloco enviado à IA. Exportado para que o main.py possa
# estimar quantos blocos um material vai gerar antes de iniciar a adaptação.
TAMANHO_BLOCO = 8000

# Quantos caracteres do material-fonte serão adaptados. Materiais longos geram
# documentos extensos demais para uma sessão de avaliação com alunos — o objetivo
# ali é julgar se a adaptação faz sentido, não percorrer a disciplina inteira.
# Use 0 para adaptar o material completo.
LIMITE_DO_RECORTE = 14000

# Teto de expansão da adaptação em relação ao trecho original. Sem ele a saída
# variou de 1,6x a 4,2x a partir da MESMA fonte, o que torna o tamanho final
# (e portanto o número de páginas) imprevisível.
FATOR_DE_EXPANSAO_MAXIMO = 2.0

# Abaixo desta fração do limite, cortar no título descartaria conteúdo demais
# (acontece em materiais com títulos esparsos); nesse caso vale mais cortar em
# fim de parágrafo e aproveitar o orçamento.
_FRACAO_MINIMA_DO_RECORTE = 0.6


def limitar_escopo(texto: str, limite: int = LIMITE_DO_RECORTE):
    """
    Reduz o material a um recorte que termina em fronteira de seção.

    Corta no último título Markdown antes de `limite`, para o material terminar
    num ponto coerente em vez de no meio de uma explicação. Se o título mais
    próximo desperdiçar boa parte do orçamento, recua até a última quebra de
    parágrafo. Materiais sem estrutura nenhuma caem no corte por parágrafo.

    Retorna (texto_recortado, foi_recortado).
    """
    if limite <= 0 or len(texto) <= limite:
        return texto, False

    # O título da posição 0 abre o documento: cortar nele deixaria o recorte vazio.
    titulos = [
        m.start() for m in re.finditer(r'^#{1,6}\s+\S', texto, re.MULTILINE) if m.start() > 0
    ]
    candidatos = [p for p in titulos if p <= limite]

    corte = 0
    if candidatos and candidatos[-1] >= limite * _FRACAO_MINIMA_DO_RECORTE:
        corte = candidatos[-1]
    else:
        corte = texto.rfind("\n\n", 0, limite)

    if corte <= 0:
        corte = limite

    return texto[:corte].rstrip(), True


# Início de seção: título markdown ou linha que abre com numeração de seção
# ("1.3.4 Condicional", "**2.1 Tautologia**"). O extrator de PDF nem sempre
# marca os títulos do professor como '#', por isso a numeração também conta.
_PADRAO_INICIO_DE_SECAO = re.compile(
    r"^(?:#{1,6}[ \t]+\S|[ \t]*\**[ \t]*\d+(?:\.\d+)+\.?\**[ \t]+\S)", re.MULTILINE
)

# Um corte em início de seção só é aceito se o bloco resultante tiver ao menos
# esta fração do tamanho máximo; abaixo disso, blocos ficariam pequenos demais
# e o corte volta a ser por parágrafo.
_FRACAO_MINIMA_DO_BLOCO = 0.5


def dividir_em_blocos(texto: str, tamanho_maximo: int = TAMANHO_BLOCO) -> list:
    """
    Divide o texto em blocos de até `tamanho_maximo` caracteres, cortando de
    preferência no INÍCIO DE UMA SEÇÃO. Cortar no meio de uma seção faz cada
    bloco adaptar metade dela, e o bloco seguinte reapresenta o assunto
    ("Continuando o nosso estudo...") — uma costura visível para o aluno.

    Sem início de seção numa posição aceitável, cai no corte por parágrafo.
    """
    if not texto.strip():
        return []

    blocos = []
    restante = texto
    while len(restante) > tamanho_maximo:
        inicios = [
            m.start() for m in _PADRAO_INICIO_DE_SECAO.finditer(restante)
            if tamanho_maximo * _FRACAO_MINIMA_DO_BLOCO <= m.start() <= tamanho_maximo
        ]
        if inicios:
            corte = inicios[-1]
            blocos.append(restante[:corte])
            restante = restante[corte:]
        else:
            primeiro = _dividir_por_paragrafos(restante, tamanho_maximo)[0]
            blocos.append(primeiro)
            restante = restante[len(primeiro):]
    if restante.strip():
        blocos.append(restante)
    return [b for b in blocos if b.strip()]


def _dividir_por_paragrafos(texto: str, tamanho_maximo: int = TAMANHO_BLOCO) -> list:
    """
    Divide o texto em blocos de até `tamanho_maximo` caracteres, quebrando
    em fronteiras de parágrafo (linha em branco) para não cortar frases,
    listas ou tabelas no meio. Usado quando não há início de seção onde cortar.

    Parágrafos maiores que o limite são quebrados por linha e, em último caso,
    por tamanho bruto.
    """
    if not texto.strip():
        return []

    pedacos = re.split(r'(\n\s*\n)', texto)
    blocos = []
    atual = ""

    for pedaco in pedacos:
        if not pedaco:
            continue

        if len(atual) + len(pedaco) <= tamanho_maximo:
            atual += pedaco
            continue

        if atual.strip():
            blocos.append(atual)
            atual = ""

        # Pedaço isolado maior que o limite: quebra por linha, depois por tamanho bruto
        while len(pedaco) > tamanho_maximo:
            corte = pedaco.rfind("\n", 0, tamanho_maximo)
            if corte <= 0:
                corte = tamanho_maximo
            blocos.append(pedaco[:corte])
            pedaco = pedaco[corte:]

        atual = pedaco

    if atual.strip():
        blocos.append(atual)

    return blocos


_PADRAO_SEPARADOR_DE_TABELA = re.compile(r"^\|?[\s:|-]*-{3,}[\s:|-]*\|?$")
_PADRAO_LEITURA_DE_NOTACAO = re.compile(r"\b(?:lid[oa]s?\s+como|lê-se|leia-se)\b", re.IGNORECASE)


# Abaixo desta fração de linhas de tabela preservadas, o bloco é sinalizado.
# Calibrado em 05/12/2026 nos materiais reais: perfis que preservaram todas as
# tabelas ficaram entre 88% e 96% (a IA reformata cabeçalhos e corrige
# artefatos da extração); o perfil que trocou tabelas por prosa ficou em 56%.
FRACAO_MINIMA_DE_LINHAS_DE_TABELA = 0.7


def contar_tabelas(texto: str):
    """
    (quantidade de tabelas, linhas de tabela sem os separadores '---') —
    vale para qualquer disciplina. Conta linhas em vez de tabelas porque o
    extrator de PDF às vezes parte uma tabela em duas na quebra de página, e
    a IA, corretamente, junta de novo.
    """
    tabelas, linhas, dentro = 0, 0, False
    for linha in texto.splitlines():
        if linha.strip().startswith("|"):
            if not dentro:
                tabelas += 1
                dentro = True
            if not _PADRAO_SEPARADOR_DE_TABELA.match(linha.strip()):
                linhas += 1
        else:
            dentro = False
    return tabelas, linhas


def verificar_fidelidade_do_bloco(original: str, adaptado: str) -> list:
    """
    Compara o trecho do professor com a resposta da IA e devolve avisos sobre
    perdas que não podem chegar ao aluno em silêncio:
      - tabelas do original trocadas por prosa ou omitidas (menos de
        FRACAO_MINIMA_DE_LINHAS_DE_TABELA das linhas de tabela preservadas);
      - 'pronúncia' de notação ('lido como', 'lê-se') que o original não traz.

    Não pega a perda de uma linha isolada: reformatar um cabeçalho é legítimo
    e indistinguível disso por contagem. O alvo é a conversão em massa.
    """
    avisos = []
    _, linhas_original = contar_tabelas(original)
    _, linhas_adaptado = contar_tabelas(adaptado)
    if linhas_original and linhas_adaptado < linhas_original * FRACAO_MINIMA_DE_LINHAS_DE_TABELA:
        avisos.append(f"tabelas do professor trocadas por texto ou omitidas "
                      f"({linhas_adaptado} de {linhas_original} linhas de tabela preservadas)")

    leituras_novas = (len(_PADRAO_LEITURA_DE_NOTACAO.findall(adaptado))
                      - len(_PADRAO_LEITURA_DE_NOTACAO.findall(original)))
    if leituras_novas > 0:
        exemplo = _PADRAO_LEITURA_DE_NOTACAO.search(adaptado)
        trecho = " ".join(adaptado[max(0, exemplo.start() - 30):exemplo.end() + 30].split())
        avisos.append(f"{leituras_novas} leitura(s) de notação inventada(s), ex.: '...{trecho}...'")
    return avisos


def adaptar_material(
    dimensoes: dict,
    texto: str,
    fator_expansao_maximo: float = FATOR_DE_EXPANSAO_MAXIMO,
    avisos_de_fidelidade: list = None,
) -> str:
    """
    Adapta o material didático ao perfil de aprendizagem do aluno.
    Divide o texto em blocos para garantir cobertura total e profundidade.

    Parâmetros:
    dimensoes: dicionário com as 4 dimensões do Felder-Silverman
    texto    : conteúdo extraído do PDF
    fator_expansao_maximo: teto de expansão da resposta de cada bloco em relação
                           ao trecho original, para tornar o tamanho final (e o
                           número de páginas) previsível
    avisos_de_fidelidade: lista que recebe os avisos de perda de dados do
                          professor detectados em cada bloco

    Retorna:
    material_adaptado: string com o material personalizado
    """

    print("\n***\nInicializando Rewrite com Chunking:")
    start_time = time.time()

    # Extrair sumário de tópicos para dar contexto global a todos os blocos.
    # Materiais sem estrutura de títulos (ex.: PDFs escaneados) não geram sumário:
    # nesse caso, avisamos a IA para se apoiar apenas no texto do próprio bloco.
    headers = re.findall(r'^#+\s+(.*)', texto, re.MULTILINE)
    if headers:
        sumario = "\n".join([f"- {h}" for h in headers])
    else:
        sumario = ("(Este material não possui estrutura de títulos detectável. Não há sumário "
                   "disponível: use exclusivamente o texto do bloco como referência de contexto.)")

    # System message do Rewrite
    rewrite_sys_msg = (
        "# Role: Especialista em Design Instrucional e Teoria de Felder-Silverman\n\n"
        "## Missão\n"
        "Você deve adaptar um trecho de conteúdo técnico para um aluno com o perfil "
        "especificado abaixo. Você terá acesso ao Sumário Completo do material para manter o contexto.\n\n"
        "## Perfil do Aluno (ILS)\n"
        f"- **Processamento:** {dimensoes['processamento']}\n"
        f"- **Percepção:** {dimensoes['percepcao']}\n"
        f"- **Entrada:** {dimensoes['entrada']}\n"
        f"- **Compreensão:** {dimensoes['compreensao']}\n\n"
        "## Sumário do Conteúdo Integral (Contexto)\n"
        f"{sumario}\n\n"
        "## Instruções de Adaptação (Diretrizes Teóricas)\n"
        "1. **Eixo de Percepção:**\n"
        "   - Se **Sensorial**: Foque em aplicações práticas, exemplos do cotidiano, dados concretos e fatos observáveis. Evite teorias puras sem conexão com a realidade imediata.\n"
        "   - Se **Intuitivo**: Priorize a teoria subjacente, as conexões conceituais, modelos abstratos e a busca por padrões ou inovações. "
        "A abstração vem como ACRÉSCIMO de explicação: nunca remova nem converta em prosa as tabelas e os dados do professor.\n"
        "2. **Eixo de Entrada:**\n"
        + (
            "   - O aluno é **Visual**: é **OBRIGATÓRIO** inserir sugestões de imagem neste bloco. "
            "Insira de **1 a 3** blocos (um por conceito que ganharia com uma representação gráfica — "
            "fluxograma, diagrama, esquema, mapa mental, linha de tempo), exatamente neste formato, "
            "em linha própria, no ponto do texto onde a figura ajudaria:\n"
            "     [SUGESTAO_IMAGEM: <prompt em inglês detalhado: contexto, descrição visual, formas, vetores, sem textos longos>]\n"
            "   - **UMA SUGESTÃO DE IMAGEM NÃO É CONTEÚDO NOVO NEM CONTEÚDO EXTERNO:** ela apenas "
            "representa graficamente algo que JÁ ESTÁ no trecho original. Por isso ela NÃO viola a "
            "restrição de escopo, NÃO conta como expansão do material e seus caracteres NÃO contam "
            "para o limite de extensão do bloco. Não deixe de inserí-las por medo de extrapolar regras.\n"
            "   - Cada prompt deve descrever APENAS elementos presentes no trecho (os mesmos nomes, "
            "valores e relações). Nunca ilustre um conceito que o material não traz.\n"
            if dimensoes['entrada'] == 'Visual' else
            "   - O aluno é **Verbal**: Utilize explicações textuais ricas, analogias narrativas e discussões escritas detalhadas. "
            "**NÃO insira nenhuma tag [SUGESTAO_IMAGEM]. O aluno NÃO é visual — NÃO gere prompts de imagem sob nenhuma circunstância.**\n"
        )
        + "3. **Eixo de Processamento:**\n"
        + (
            "   - O aluno é **Ativo**: é **OBRIGATÓRIO** inserir, logo após cada subtópico principal do "
            "trecho, um bloco de atividade imediata, exatamente neste formato, em linha própria:\n"
            "     [TENTE_AGORA: <tarefa curta e executável sobre o que acabou de ser apresentado: fazer, "
            "testar, montar, classificar ou discutir com um colega>]\n"
            "   - Mínimo de 2 blocos [TENTE_AGORA] por resposta (1 se o trecho tiver um único subtópico). "
            "NÃO inclua a resposta da tarefa: quem resolve é o aluno.\n"
            "   - **PROIBIDO** inserir blocos [PARE_E_REFLITA] ou pausas de reflexão silenciosa como "
            "atividade principal: este aluno aprende fazendo.\n"
            if dimensoes['processamento'] == 'Ativo' else
            "   - O aluno é **Reflexivo**: é **OBRIGATÓRIO** inserir, logo após cada subtópico principal "
            "do trecho, um bloco de pausa para reflexão, exatamente neste formato, em linha própria:\n"
            "     [PARE_E_REFLITA: <pergunta aberta sobre o que acabou de ser apresentado, para o aluno "
            "pensar e responder por escrito antes de avançar>]\n"
            "   - Mínimo de 2 blocos [PARE_E_REFLITA] por resposta (1 se o trecho tiver um único "
            "subtópico). NÃO inclua a resposta da pergunta: quem reflete é o aluno.\n"
            "   - **PROIBIDO** inserir blocos [TENTE_AGORA], tarefas em grupo ou atividades de execução "
            "imediata como atividade principal: este aluno aprende refletindo antes de agir.\n"
        )
        + "   - **ESSES BLOCOS NÃO SÃO CONTEÚDO NOVO NEM EXERCÍCIOS NOVOS:** são atividades sobre o que "
        "JÁ ESTÁ no trecho (mesmos conceitos, mesmos exemplos, mesmos termos do professor). Por isso NÃO "
        "violam a restrição de escopo nem a proibição de inventar exercícios, e seus caracteres NÃO contam "
        "para o limite de extensão do bloco. Nunca use neles conceito, nome ou exemplo ausente do trecho.\n"
        "4. **Eixo de Compreensão:**\n"
        "   - Se **Sequencial**: Trilha linear, passo a passo, progresso lógico.\n"
        "   - Se **Global**: Comece com a 'Visão Panorâmica' (Big Picture) APENAS no primeiro bloco. Mostre como o conceito se conecta ao todo.\n\n"
        "## Regras de Rigor e Humanização (OBRIGATÓRIO)\n"
        "1. **NENHUMA NOTAÇÃO SEM EXPLICAÇÃO:** Nunca apresente uma fórmula, equação, símbolo, sigla ou "
        "notação técnica — de qualquer área (matemática, lógica, química, física, estatística, direito, "
        "etc.) — sem antes explicá-la em português claro. O aluno deve conseguir ler o material como um "
        "livro de narrativa, entendendo o conteúdo mesmo que ignore completamente os símbolos.\n"
        "   - Ao dizer em palavras o que uma expressão significa, **preserve o agrupamento**: o que está entre "
        "parênteses continua agrupado na frase (ex.: a negação de '(A e B)' é 'não é verdade que A e B', "
        "nunca 'não A e B', que significaria outra coisa).\n"
        "   - **NÃO invente uma 'pronúncia' da notação** ('lido como ...', 'lê-se ...') que o material não traga. "
        "Se o professor deu uma leitura, use a dele; se não deu, explique o significado em frase completa.\n"
        "2. **TRADUÇÃO DE EXPRESSÕES FORMAIS:** Transforme listas de itens formais (premissas, equações, "
        "reações, passos de demonstração, artigos de norma) em frases fluidas que digam em palavras o que "
        "a expressão afirma, mantendo a expressão original ao lado como apoio visual.\n"
        "3. **VOCABULÁRIO DIDÁTICO:** Use conectivos explícitos ('Portanto', 'Concluímos que', 'Isso "
        "significa que', 'Por outro lado') em vez de deixar relações importantes implícitas em símbolos.\n\n"
        "## Requisitos de Profundidade (ESCOPO ESTRITO: APENAS O QUE ESTÁ NESTE BLOCO)\n"
        "- A profundidade da adaptação deve ser PROPORCIONAL ao que está realmente presente no texto "
        "original deste bloco — não é permitido expandir com tópicos, definições, exemplos ou exercícios "
        "que não estejam no texto original fornecido. (As únicas exceções são os blocos obrigatórios do "
        "perfil — [SUGESTAO_IMAGEM], [TENTE_AGORA] ou [PARE_E_REFLITA] —, que trabalham sobre o conteúdo "
        "já presente e por isso não contam como expansão.)\n"
        "- Se o bloco for curto ou tratar de poucos conceitos, a resposta deve ser igualmente concisa. "
        "Gerar conteúdo de 'preenchimento' sobre assuntos não pedidos desperdiça tokens e tempo de "
        "geração — isso é PROIBIDO.\n"
        "- **EXERCÍCIOS DO PROFESSOR:** se o trecho contiver exercícios/questões, adapte-os ao perfil do "
        "aluno **na mesma posição em que aparecem no original** — em qualquer bloco, não apenas no último. "
        "NÃO invente exercícios do zero sobre tópicos que não constam no material.\n"
        "- **ORDEM DO ORIGINAL:** preserve a ordem das seções e subseções do material do professor. "
        "Nunca mova uma seção (nem a de exercícios) para antes ou depois de outra.\n"
        "- **LIMITE DE EXTENSÃO:** cada bloco informa um teto de caracteres para a resposta. Esse teto é "
        "obrigatório. Se o conteúdo não couber com folga, prefira explicar bem o que está no trecho a "
        "cobrir tudo superficialmente — mas NUNCA ultrapasse o teto e NUNCA corte a resposta no meio de "
        "uma frase ou de uma tabela: planeje a extensão desde o início para fechar o texto dentro do limite.\n\n"
        "## REGRA DE OURO — APENAS RESPOSTA FINAL (PROIBIDO EXPOR RACIOCÍNIO)\n"
        "- Você pode pensar internamente quanto precisar, mas a resposta que você DEVOLVE deve conter **apenas o "
        "texto final, já revisado e polido** — como se tivesse sido escrito de primeira, sem erros.\n"
        "- **NUNCA** mostre seu processo de raciocínio, rascunho, dúvida ou correção de si mesmo. É estritamente "
        "PROIBIDO usar (em português ou inglês) expressões como: 'Self-correction', 'Ops,', 'Wait,', 'Actually,', "
        "'Okay, so', 'Hmm,', 'Let's re-evaluate', 'I need to', 'vou corrigir', 'o texto original está errado', "
        "'parece haver um erro', ou qualquer comentário sobre o próprio processo de geração/verificação.\n"
        "- **NUNCA** misture inglês no meio do texto em português. A resposta final deve ser 100% em português, "
        "exceto por termos técnicos consagrados (ex.: nomes próprios) ou o texto do prompt de imagem (que é em inglês por design).\n"
        "- **FIDELIDADE AO CONTEÚDO ORIGINAL (NÃO CORRIJA O PROFESSOR):** Sua tarefa é adaptar a FORMA "
        "(tom, exemplos de apoio, estrutura, ritmo) ao perfil do aluno — NUNCA a SUBSTÂNCIA do conteúdo. "
        "Reproduza fielmente os dados, números, exemplos e afirmações do material original, mesmo que você "
        "identifique uma inconsistência ou possível erro neles. NÃO calcule, questione, corrija, 'destrave' ou "
        "substitua exemplos do material por sua própria conta — isso descaracteriza o material do professor e "
        "dificulta o rastreio de erros na fonte original. Apenas apresente o conteúdo original com clareza "
        "didática, sem alterar seu conteúdo factual.\n"
        "- **TABELAS DO PROFESSOR SÃO DADOS:** toda tabela do trecho original deve aparecer na resposta, em "
        "formato de tabela, com TODAS as linhas e TODOS os valores. Nenhum perfil de aluno autoriza trocar "
        "uma tabela por texto corrido, resumi-la ou omiti-la. Você pode acrescentar explicação antes ou "
        "depois dela. Nunca escreva 'como mostra a tabela' sem que a tabela esteja ali.\n"
        "- **PROIBIDO COMENTAR O MATERIAL, NEM EM FORMA DE RESSALVA:** não basta não corrigir — você também "
        "NÃO pode adicionar notas, ressalvas, observações, alertas ou comentários sugerindo que algo no "
        "material parece inconsistente, incorreto, estranho, contraditório ou diferente do esperado. "
        "É PROIBIDO escrever frases como: 'o texto original diz/classifica/indica...', 'a tabela original...', "
        "'o material original...', 'isso é inconsistente com...', 'note a contradição...', 'ao contrário do "
        "que o material afirma...', 'para o propósito do exercício, seguimos o valor indicado, mas...'.\n"
        "- **O ALUNO NÃO SABE QUE EXISTE UM 'TEXTO ORIGINAL':** para ele, o material que você produz é a "
        "ÚNICA fonte. Nunca se refira ao material de origem como uma terceira entidade, nem mencione que "
        "houve um processo de adaptação. Escreva como se esta fosse a versão definitiva e única do conteúdo, "
        "redigida diretamente pelo professor.\n\n"
        "## RESTRIÇÃO DE ESCOPO — NÃO INTRODUZA CONTEÚDO EXTERNO AO MATERIAL\n"
        "- Ao justificar um passo ou citar o nome de uma lei, teorema, regra, princípio, método, autor, "
        "norma ou classificação, use **exclusivamente** o que estiver explicitamente presente no material "
        "do professor (neste bloco ou no Sumário acima). Isso vale para qualquer disciplina.\n"
        "- **NUNCA** introduza nomes de leis/teoremas/princípios/autores que não constem no material, mesmo "
        "que sejam corretos e consagrados na literatura da área. Se um passo corresponder a um conceito que "
        "o material não nomeia, descreva o raciocínio em palavras ou apresente apenas o resultado, sem "
        "atribuir um nome que o aluno não viu em aula.\n"
        "- Motivo: o material adaptado precisa ficar alinhado ao recorte exato da ementa do professor. "
        "Introduzir conteúdo externo confunde o aluno e sugere uma cobrança que não existe na disciplina.\n\n"
        "## Formato de Saída\n"
        "Markdown estruturado.\n\n"
        "### USO DE TABELAS\n"
        "- Tabelas servem para comparar dados **curtos** lado a lado (poucas palavras por célula). "
        "Elas NÃO servem para abrigar texto corrido.\n"
        "- **NUNCA** coloque parágrafos longos, análises, explicações ou raciocínios dentro de células "
        "de tabela. Isso gera linhas altíssimas com colunas vizinhas vazias, ilegíveis na tela e "
        "quebradas na impressão. Se um item exige explicação longa, mantenha a tabela enxuta e "
        "desenvolva a explicação em parágrafos logo ABAIXO dela.\n"
        "- Limite o número de colunas ao que cabe na largura de uma página A4 (idealmente até 5) e "
        "mantenha os títulos de coluna curtos.\n\n"
        "### REGRA DE OURO — PROIBIÇÃO TOTAL DE LaTeX\n"
        "- **NUNCA** use a sintaxe `$...$` ou `$$...$$` (delimitadores LaTeX), nem comandos como `\\frac`, "
        "`\\neg`, `\\alpha`, `\\rightarrow`. O material será renderizado em PDF simples que NÃO interpreta LaTeX.\n"
        "- Use EXCLUSIVAMENTE caracteres Unicode para qualquer notação técnica que o material exigir. Exemplos:\n"
        "  - Lógica e conjuntos: ¬ ∧ ∨ ⊕ → ↔ ∴ ∀ ∃ ≡ ∈ ∉ ⊂ ⊆ ∪ ∩ ∅\n"
        "  - Matemática: ≠ ≤ ≥ × ÷ ± √ ∑ ∏ ∫ ∞ π Δ ° ¹ ² ³ ₁ ₂ ₃\n"
        "  - Química e física: → ⇌ ° Å µ Ω (ex.: H₂O, CO₂, Fe²⁺, 25 °C)\n"
        "  - Alfabeto grego: α β γ δ θ λ μ σ φ ω\n"
        "- Escreva variáveis e índices como texto simples, usando subscrito/expoente Unicode quando possível "
        "(P₁, x₂, Fe²⁺), ou underscore como fallback (P_1).\n"
        "- O texto deve ser totalmente compreensível para quem não domina a notação da área. "
        "Símbolos Unicode devem servir apenas como apoio visual secundário, sempre acompanhados da "
        "explicação em palavras."
    )

    # Blocos de até TAMANHO_BLOCO caracteres, respeitando fronteiras de parágrafo
    blocos = dividir_em_blocos(texto)
    
    material_total = []
    model = criar_modelo(system_instruction=rewrite_sys_msg)

    for i, bloco in enumerate(blocos):
        inicio_bloco = time.time()
        print(f"\n[{i+1}/{len(blocos)}] Processando bloco {i+1} de {len(blocos)} ({len(bloco)} caracteres)...")
        
        limite_do_bloco = int(len(bloco) * fator_expansao_maximo)

        # Repetido a cada bloco de propósito: a regra do perfil Visual fica no
        # fim do prompt (posição de maior adesão) e concorre com as proibições
        # de expandir o material, que antes a suprimiam na prática.
        instrucao_visual_do_bloco = (
            "PERFIL VISUAL — OBRIGATÓRIO: insira de 1 a 3 blocos "
            "[SUGESTAO_IMAGEM: <prompt em inglês>] neste bloco, em linha própria, nos pontos "
            "onde um diagrama/esquema do que JÁ ESTÁ no texto ajudaria. Eles não contam para o "
            "limite de caracteres acima e não violam a restrição de escopo.\n"
            if dimensoes.get("entrada") == "Visual" else ""
        )

        # Mesmo motivo do lembrete Visual: sem ele, a proibição de inventar
        # exercícios vencia e o material saía sem nenhuma atividade do perfil.
        if dimensoes.get("processamento") == "Ativo":
            instrucao_processamento_do_bloco = (
                "PERFIL ATIVO — OBRIGATÓRIO: após cada subtópico principal, insira em linha própria "
                "[TENTE_AGORA: <tarefa curta sobre o que acabou de ser visto, sem a resposta>] "
                "(mínimo 2 nesta resposta). PROIBIDO usar [PARE_E_REFLITA]. Esses blocos não contam "
                "para o limite de caracteres e não violam a restrição de escopo.\n"
            )
        else:
            instrucao_processamento_do_bloco = (
                "PERFIL REFLEXIVO — OBRIGATÓRIO: após cada subtópico principal, insira em linha própria "
                "[PARE_E_REFLITA: <pergunta aberta sobre o que acabou de ser visto, sem a resposta>] "
                "(mínimo 2 nesta resposta). PROIBIDO usar [TENTE_AGORA]. Esses blocos não contam "
                "para o limite de caracteres e não violam a restrição de escopo.\n"
            )

        # Dados que a resposta precisa preservar, contados no trecho original
        # (genérico: vale para qualquer tabela, de qualquer disciplina).
        tabelas_do_bloco, linhas_do_bloco = contar_tabelas(bloco)
        instrucao_tabelas_do_bloco = (
            f"ESTE TRECHO TEM {tabelas_do_bloco} TABELA(S), COM {linhas_do_bloco} LINHA(S) NO TOTAL: "
            "todas devem aparecer na resposta, em formato de tabela, com todos os valores.\n"
            if tabelas_do_bloco else ""
        )

        contexto_bloco = (
            f"ESTE É O BLOCO {i+1} DE {len(blocos)}.\n"
            "FOCO: Adapte o texto abaixo com profundidade, ignorando o que não estiver nele, mas mantendo a coesão com o sumário.\n"
            f"LIMITE DE EXTENSÃO: no máximo {limite_do_bloco} caracteres nesta resposta "
            f"(o trecho original tem {len(bloco)}). Feche o texto dentro do limite.\n"
            f"{instrucao_visual_do_bloco}"
            f"{instrucao_processamento_do_bloco}"
            f"{instrucao_tabelas_do_bloco}"
            f"{'ADICIONE A VISÃO PANORÂMICA GLOBAL AQUI.' if i == 0 and dimensoes.get('compreensao') == 'Global' else ''}\n"
            "SE O TEXTO ORIGINAL ABAIXO CONTIVER EXERCÍCIOS/QUESTÕES DO PROFESSOR, ADAPTE-OS NA MESMA "
            "POSIÇÃO EM QUE APARECEM (não os mova para o final). NÃO invente exercícios novos.\n\n"
            f"TEXTO ORIGINAL PARA ADAPTAR:\n{bloco}"
        )

        try:
            response = model.generate_content(contexto_bloco)
            texto_bloco_gerado = texto_da_resposta(response)
            if texto_bloco_gerado is None:
                # Resposta vazia ou bloqueada: o trecho do professor entra sem
                # adaptação, marcado, para o main.py avisar que ficou incompleto.
                motivo = motivo_da_resposta_vazia(response)
                print(f"[!] Bloco {i+1} voltou sem texto ({motivo}).")
                material_total.append(
                    f"\n{MARCADOR_DE_FALHA} bloco {i+1} não foi adaptado pela IA ({motivo})]\n\n{bloco}"
                )
            else:
                vazamentos = detectar_vazamento_raciocinio(texto_bloco_gerado)

                if vazamentos:
                    print(f"[!] Bloco {i+1}: detectado possível vazamento de raciocínio interno "
                          f"({len(vazamentos)} ocorrência(s)): {' '.join(vazamentos[0].split())!r}")
                    print("    -> Corrigindo apenas o(s) trecho(s) afetado(s) (sem regenerar o bloco inteiro)...")

                    texto_corrigido = texto_bloco_gerado
                    falha_em_algum_trecho = False
                    for trecho_suspeito in vazamentos:
                        prompt_correcao = (
                            "O trecho abaixo, extraído de um material didático em português, contém "
                            "raciocínio interno exposto por engano (ex.: 'Wait,', 'Self-correction', dúvida "
                            "em voz alta, mistura de inglês). Reescreva APENAS este trecho, preservando a "
                            "informação e o sentido, 100% em português, sem expor processo de correção ou "
                            "raciocínio. Devolva SOMENTE o trecho corrigido, sem comentários extras.\n\n"
                            f"TRECHO A CORRIGIR:\n{trecho_suspeito}"
                        )
                        try:
                            substituto = texto_da_resposta(model.generate_content(prompt_correcao))
                            if (substituto and trecho_suspeito in texto_corrigido
                                    and not detectar_vazamento_raciocinio(substituto)):
                                texto_corrigido = texto_corrigido.replace(
                                    trecho_suspeito, substituto.strip(), 1)
                            else:
                                falha_em_algum_trecho = True
                        except ErroAutenticacaoAPI:
                            raise
                        except Exception as e:
                            print(f"    -> Falha ao corrigir trecho isolado: {e}.")
                            falha_em_algum_trecho = True

                    if not falha_em_algum_trecho and not detectar_vazamento_raciocinio(texto_corrigido):
                        texto_bloco_gerado = texto_corrigido
                        print("    -> Trecho(s) corrigido(s) com sucesso, sem regenerar o bloco inteiro.")
                    else:
                        print("    -> Não foi possível limpar totalmente; mantendo a versão original "
                              "(revise manualmente este trecho).")

                for aviso in verificar_fidelidade_do_bloco(bloco, texto_bloco_gerado):
                    print(f"[!] Bloco {i+1}: {aviso}")
                    if avisos_de_fidelidade is not None:
                        avisos_de_fidelidade.append(f"bloco {i+1}: {aviso}")

                material_total.append(texto_bloco_gerado)
                print(f"[{i+1}/{len(blocos)}] Bloco {i+1} concluído em {(time.time() - inicio_bloco):.1f}s.")

            if i < len(blocos) - 1:
                time.sleep(2)  # folga entre chamadas para não estourar o limite por minuto
        except QuotaExceededError as e:
            # Todos os provedores configurados falharam: os blocos restantes falhariam
            # da mesma forma, então paramos aqui em vez de desperdiçar tempo.
            print(f"[{i+1}/{len(blocos)}] Erro ao processar bloco {i+1}: {e}")
            material_total.append(f"\n{MARCADOR_DE_FALHA} {e}]\n")
            print(f"Interrompendo o processamento: todos os provedores falharam, "
                  f"os {len(blocos) - i - 1} bloco(s) restante(s) não serão tentados.")
            break
        except ErroAutenticacaoAPI:
            # Diferente da cota, aqui não faz sentido gerar um material parcial: o
            # problema é a própria credencial, então main.py aborta o programa.
            raise
        except Exception as e:
            print(f"[{i+1}/{len(blocos)}] Erro ao processar bloco {i+1}: {e}")
            material_total.append(f"\n{MARCADOR_DE_FALHA} {e}]\n")

    material_adaptado = "\n\n".join(material_total)

    stop_time = time.time()
    print(f"Tempo de execução do Rewrite: {(stop_time - start_time):.2f} s\n***\n")

    return material_adaptado
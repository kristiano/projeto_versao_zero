import os
import re

import pymupdf
import pymupdf4llm

# Nomes de arquivo genéricos: não dizem nada sobre a disciplina, então não
# servem como título de capa.
NOMES_DE_ARQUIVO_GENERICOS = {
    "disciplina", "material", "conteudo", "conteúdo", "documento", "doc",
    "aula", "apostila", "texto", "arquivo", "pdf", "scan", "digitalizado",
}

# Extensões que delatam um metadado de título que é, na verdade, nome de arquivo
# (ex.: title = "Material MDL_ABI.docx").
PADRAO_EXTENSAO_EM_TITULO = re.compile(
    r"\.(?:docx?|pdf|odt|rtf|pptx?|txt|pages|tex)\s*$", re.IGNORECASE
)

# Numeração de seção no início de um título: '1', '1.2', 'Cap. 3', 'IV -'.
PADRAO_NUMERACAO_INICIAL = re.compile(
    r"^\s*(?:cap[íi]tulo|cap\.?|unidade|m[óo]dulo|parte|se[çc][ãa]o)?\s*"
    r"(?:\d+(?:\.\d+)*|[IVXLC]+)\s*[-–—.:)]?\s+", re.IGNORECASE
)

# Reparo de espaços nas tabelas: só trechos com pelo menos este número de
# caracteres (sem contar espaços) são procurados no PDF. Trechos curtos ('V',
# 'ou') aparecem em muitos lugares e não identificam a origem com segurança.
TAMANHO_MINIMO_DO_TRECHO_REPARAVEL = 6

# Marcações que o pymupdf4llm põe dentro das células; o texto entre elas é
# reparado em separado, e as marcações ficam onde estão.
_PADRAO_MARCACAO_NA_CELULA = re.compile(r"(<br>|\*\*|__|(?<![\w])_|_(?![\w]))")

TAMANHO_MINIMO_DO_NOME = 3
TAMANHO_MAXIMO_DO_NOME = 120
TITULO_GENERICO = "Material Didático"

def converter_pdf_para_md(caminho_pdf: str) -> str:
    """
    Lê o PDF usando pymupdf4llm, converte para Markdown e salva 
    todo o conteúdo em 'conteudo.md'. 
    Retorna o caminho do arquivo Markdown gerado.
    """
    print(f"\nLendo PDF e convertendo para Markdown com pymupdf4llm: {caminho_pdf}")
    
    # Extrair todo o PDF como Markdown — imagens NÃO são embutidas
    # (embed_images=False evita dados base64 no markdown que poluem o contexto da LLM)
    md_text = pymupdf4llm.to_markdown(caminho_pdf, embed_images=False)

    md_text, reparos = reparar_espacos_nas_tabelas(md_text, caminho_pdf)
    if reparos:
        print(f"Reparo de espaços nas tabelas: {len(reparos)} trecho(s) corrigido(s) "
              "pela camada de texto do PDF:")
        for antes, depois in reparos:
            print(f"   {antes!r} -> {depois!r}")

    # Definir o caminho para o arquivo conteudo.md
    base_dir = os.path.dirname(os.path.abspath(caminho_pdf))
    caminho_md = os.path.join(base_dir, "conteudo.md")
    
    # Salvar em conteudo.md
    print(f"Salvando o conteúdo completo convertido em: {caminho_md}")
    with open(caminho_md, "w", encoding="utf-8") as f:
        f.write(md_text)
        
    return caminho_md

def _camada_de_texto(caminho_pdf: str):
    """
    Texto do PDF com os espaços originais (uma linha por documento) e o mesmo
    texto sem espaços, mais o mapa de posições de um para o outro.
    """
    try:
        with pymupdf.open(caminho_pdf) as documento:
            texto = " ".join(" ".join(pagina.get_text().split()) for pagina in documento)
    except Exception:
        return "", "", []
    posicoes = [i for i, c in enumerate(texto) if not c.isspace()]
    return texto, "".join(texto[i] for i in posicoes), posicoes


def _versao_do_pdf(trecho: str, texto, sem_espacos, posicoes):
    """
    O trecho como está escrito no PDF, ou None se ele não aparece lá ou se
    aparece com espaçamentos diferentes (ambíguo).
    """
    alvo = "".join(trecho.split())
    versoes, inicio = set(), sem_espacos.find(alvo)
    while inicio >= 0:
        versoes.add(texto[posicoes[inicio]:posicoes[inicio + len(alvo) - 1] + 1])
        inicio = sem_espacos.find(alvo, inicio + 1)
    return versoes.pop() if len(versoes) == 1 else None


def reparar_espacos_nas_tabelas(md_text: str, caminho_pdf: str):
    """
    Devolve os espaços que a conversão perde dentro das tabelas.

    O pymupdf4llm remonta as tabelas pela posição do texto na página e às
    vezes cola palavras ('x <yse e somente sey> x', 'maioresque'); a IA então
    reconstrói a frase e às vezes erra ('x < y e somente se y > x'). A camada
    de texto do próprio PDF guarda os espaços certos.

    Seguro por construção: um trecho só é trocado pela versão do PDF quando as
    duas têm EXATAMENTE os mesmos caracteres, na mesma ordem — só o espaçamento
    muda, nunca o conteúdo do professor. Trechos que o PDF não contém, ou
    contém com espaçamentos diferentes, ficam como estão. PDF sem camada de
    texto (só imagem) não é alterado.

    Devolve (texto, lista de (antes, depois)).
    """
    texto, sem_espacos, posicoes = _camada_de_texto(caminho_pdf)
    if not sem_espacos:
        return md_text, []

    reparos = []

    def reparar_trecho(trecho: str) -> str:
        nucleo = trecho.strip()
        if (len("".join(nucleo.split())) < TAMANHO_MINIMO_DO_TRECHO_REPARAVEL
                or not re.search(r"[^\W\d_]", nucleo)):
            return trecho
        versao = _versao_do_pdf(nucleo, texto, sem_espacos, posicoes)
        if not versao or versao == " ".join(nucleo.split()):
            return trecho
        reparos.append((nucleo, versao))
        inicio = trecho[: len(trecho) - len(trecho.lstrip())]
        fim = trecho[len(trecho.rstrip()):]
        return inicio + versao + fim

    linhas = []
    for linha in md_text.split("\n"):
        if linha.lstrip().startswith("|"):
            celulas = linha.split("|")
            for i in range(1, len(celulas) - 1):
                partes = _PADRAO_MARCACAO_NA_CELULA.split(celulas[i])
                celulas[i] = "".join(
                    p if _PADRAO_MARCACAO_NA_CELULA.fullmatch(p) else reparar_trecho(p)
                    for p in partes
                )
            linha = "|".join(celulas)
        linhas.append(linha)
    return "\n".join(linhas), reparos


def _limpar(texto: str) -> str:
    """Remove ênfase markdown, espaços duplicados e pontuação solta das pontas."""
    texto = re.sub(r"[*_`#]+", " ", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    return texto.strip(" -–—.:;,")


def _nome_aceitavel(nome: str) -> bool:
    if not nome or len(nome) < TAMANHO_MINIMO_DO_NOME:
        return False
    if nome.casefold() in NOMES_DE_ARQUIVO_GENERICOS:
        return False
    # Só dígitos/pontuação (ex.: "1.2") não identifica disciplina nenhuma.
    return bool(re.search(r"[A-Za-zÀ-ÿ]{3}", nome))


def _titulo_dos_metadados(caminho_pdf: str) -> str:
    """Metadado 'title' do PDF, se não for um nome de arquivo disfarçado."""
    try:
        import pymupdf
        with pymupdf.open(caminho_pdf) as documento:
            bruto = (documento.metadata or {}).get("title") or ""
    except Exception:
        return ""
    bruto = _limpar(bruto)
    if PADRAO_EXTENSAO_EM_TITULO.search(bruto):
        return ""
    return bruto if _nome_aceitavel(bruto) else ""


def _primeiro_titulo_do_texto(texto_fonte: str) -> str:
    """
    Primeiro título markdown do material, sem a numeração de seção.
    Ex.: '## **1 Fundamentos da Lógica**' -> 'Fundamentos da Lógica'.
    """
    for linha in texto_fonte.splitlines():
        if not linha.lstrip().startswith("#"):
            continue
        candidato = _limpar(PADRAO_NUMERACAO_INICIAL.sub("", _limpar(linha)))
        if _nome_aceitavel(candidato):
            return candidato
    return ""


def _nome_do_arquivo(caminho_pdf: str) -> str:
    """Nome do arquivo como título, quando não for genérico."""
    base = os.path.splitext(os.path.basename(caminho_pdf))[0]
    base = _limpar(base.replace("_", " ").replace("-", " "))
    return base if _nome_aceitavel(base) else ""


def identificar_disciplina(caminho_pdf: str, texto_fonte: str = "") -> str:
    """
    Tenta deduzir um título para a capa a partir do próprio material, em cascata:
    metadado 'title' do PDF -> primeiro título do markdown (sem numeração) ->
    nome do arquivo -> 'Material Didático'.

    ATENÇÃO: o nome da disciplina frequentemente NÃO está no PDF (um material de
    'Lógica de Programação' pode começar em 'Fundamentos da Lógica'). Nenhuma
    heurística resolve isso — por isso NOME_DA_DISCIPLINA em main.py tem
    prioridade sobre esta função, que serve apenas de fallback.

    Devolve sempre uma string não vazia.
    """
    for candidato in (
        _titulo_dos_metadados(caminho_pdf),
        _primeiro_titulo_do_texto(texto_fonte),
        _nome_do_arquivo(caminho_pdf),
    ):
        if candidato:
            return candidato[:TAMANHO_MAXIMO_DO_NOME].strip()
    return TITULO_GENERICO

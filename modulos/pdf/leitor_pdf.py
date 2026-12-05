import os
import re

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
    
    # Definir o caminho para o arquivo conteudo.md
    base_dir = os.path.dirname(os.path.abspath(caminho_pdf))
    caminho_md = os.path.join(base_dir, "conteudo.md")
    
    # Salvar em conteudo.md
    print(f"Salvando o conteúdo completo convertido em: {caminho_md}")
    with open(caminho_md, "w", encoding="utf-8") as f:
        f.write(md_text)
        
    return caminho_md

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

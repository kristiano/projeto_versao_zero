"""
Blocos de atividade da dimensão Processamento (Felder-Silverman).

A IA marca as atividades com tags em linha própria:
    [TENTE_AGORA: ...]      -> perfil Ativo
    [PARE_E_REFLITA: ...]   -> perfil Reflexivo

Este módulo converte essas tags em blocos HTML com classe CSS própria
(.bloco-tente-agora / .bloco-pare-e-reflita). A classe é o que torna a
adaptação verificável: dá para contar os blocos no HTML final e comparar
perfis (ver verificar_par_minimo.py).

Mesmo padrão do [SUGESTAO_IMAGEM] em image_generator.py.
"""

import html
import re

import markdown

# Quantidade mínima de blocos do perfil no material inteiro. Abaixo disso o
# material é entregue, mas com aviso explícito — nunca em silêncio.
MINIMO_DE_BLOCOS_DO_PERFIL = 3

TIPOS = {
    "tente_agora": {
        "perfil": "Ativo",
        "classe": "bloco-tente-agora",
        "rotulo": "Tente agora",
        # TENTE_AGORA, TENTE AGORA, Tente agora, com negrito ou espaços em volta
        "padrao": r"TENTE[_ ]?AGORA",
    },
    "pare_e_reflita": {
        "perfil": "Reflexivo",
        "classe": "bloco-pare-e-reflita",
        "rotulo": "Pare e reflita",
        "padrao": r"PARE[_ ]?E[_ ]?REFLITA",
    },
}


def _regex(tipo: str) -> re.Pattern:
    """
    Tag em linha própria. O conteúdo vai até um ']' seguido de fim de linha,
    para não cortar a tarefa se ela contiver colchetes no meio.
    """
    rotulo = TIPOS[tipo]["padrao"]
    return re.compile(
        r"^[ \t>]*\*{0,2}\[\s*\*{0,2}" + rotulo + r"\s*\*{0,2}\s*:\s*(.*?)\s*\]\*{0,2}[ \t]*$",
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )


def _regex_no_meio_da_linha(tipo: str) -> re.Pattern:
    """
    Fallback para a tag que a IA deixou no meio de um parágrafo, apesar da
    instrução de linha própria. Sem isso ela chegaria ao aluno como texto cru
    entre colchetes. Aqui o conteúdo termina no primeiro ']'.
    """
    rotulo = TIPOS[tipo]["padrao"]
    return re.compile(
        r"\*{0,2}\[\s*\*{0,2}" + rotulo + r"\s*\*{0,2}\s*:\s*([^\]]*?)\s*\]\*{0,2}",
        re.IGNORECASE,
    )


def contar_tags(texto_markdown: str) -> dict:
    """Quantas tags de cada tipo a IA produziu (antes da conversão)."""
    contagem = {}
    for tipo in TIPOS:
        restante = _regex(tipo).sub("", texto_markdown)
        contagem[tipo] = (
            len(_regex(tipo).findall(texto_markdown))
            + len(_regex_no_meio_da_linha(tipo).findall(restante))
        )
    return contagem


def _renderizar(tipo: str, conteudo: str) -> str:
    info = TIPOS[tipo]
    # Markdown inline (negrito, itálico) dentro do bloco; o <p> externo sai.
    corpo = markdown.markdown(conteudo.strip())
    corpo = re.sub(r"^<p>(.*)</p>$", r"\1", corpo, flags=re.DOTALL)
    # Linhas em branco em volta: o python-markdown só preserva HTML de bloco
    # quando ele está isolado por linhas vazias.
    return (
        f'\n\n<div class="bloco-atividade {info["classe"]}">'
        f'<p class="bloco-atividade-rotulo">{html.escape(info["rotulo"])}</p>'
        f'<p class="bloco-atividade-texto">{corpo}</p>'
        f"</div>\n\n"
    )


def processar_blocos_de_atividade(texto_markdown: str, processamento: str):
    """
    Converte as tags do perfil do aluno em blocos HTML e REMOVE as do polo
    oposto: um bloco 'Pare e reflita' no material do aluno Ativo (ou o
    inverso) contaminaria a comparação entre perfis.

    Devolve (texto_processado, relatorio), onde relatorio traz as contagens
    para a pós-verificação em main.py.
    """
    contagem = contar_tags(texto_markdown)
    tipo_do_perfil = "tente_agora" if processamento == "Ativo" else "pare_e_reflita"
    tipo_oposto = "pare_e_reflita" if tipo_do_perfil == "tente_agora" else "tente_agora"

    texto = _regex(tipo_oposto).sub("", texto_markdown)
    texto = _regex_no_meio_da_linha(tipo_oposto).sub("", texto)
    texto = _regex(tipo_do_perfil).sub(
        lambda m: _renderizar(tipo_do_perfil, m.group(1)), texto
    )
    texto = _regex_no_meio_da_linha(tipo_do_perfil).sub(
        lambda m: _renderizar(tipo_do_perfil, m.group(1)), texto
    )
    texto = re.sub(r"\n{3,}", "\n\n", texto)

    relatorio = {
        "perfil": processamento,
        "rotulo": TIPOS[tipo_do_perfil]["rotulo"],
        "classe": TIPOS[tipo_do_perfil]["classe"],
        "gerados": contagem[tipo_do_perfil],
        "removidos_do_polo_oposto": contagem[tipo_oposto],
        "minimo": MINIMO_DE_BLOCOS_DO_PERFIL,
    }
    relatorio["ok"] = relatorio["gerados"] >= MINIMO_DE_BLOCOS_DO_PERFIL
    return texto, relatorio

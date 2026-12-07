"""
Sugestões de imagem do perfil Visual (Felder-Silverman, dimensão Entrada).

O sistema NÃO gera imagens: a IA marca, com [SUGESTAO_IMAGEM: <prompt>], o
ponto onde uma figura ajudaria, e este módulo transforma a marca num bloco
com o prompt para o aluno gerar a figura manualmente em outra IA.
"""

import re

# Tolerante às variações que o modelo produz na prática: acento (SUGESTÃO),
# espaço em vez de underscore, caixa baixa, negrito em volta do rótulo e
# espaços extras. Sem isso, uma variação chegaria ao aluno como texto cru.
_PADRAO_SUGESTAO = re.compile(
    r"\*{0,2}\[\s*\*{0,2}SUGEST[ÃA]O[_ ]?(?:DE[_ ])?IMAGEM\s*\*{0,2}\s*:\s*(.*?)\s*\]\*{0,2}",
    re.IGNORECASE | re.DOTALL,
)


def _formatar_sugestao(match: re.Match) -> str:
    # Em uma linha só: uma quebra de linha no prompt romperia a citação, e uma
    # crase fecharia o trecho de código antes da hora.
    prompt = " ".join(match.group(1).split()).replace("`", "'")
    return f"\n> 🎨 **Sugestão de Imagem (Gere manualmente em outra IA):**\n> `{prompt}`\n"


def processar_imagens(texto_markdown: str) -> str:
    """Perfil Visual: converte cada [SUGESTAO_IMAGEM: ...] no bloco de sugestão."""
    return _PADRAO_SUGESTAO.sub(_formatar_sugestao, texto_markdown)


def remover_sugestoes_de_imagem(texto_markdown: str):
    """
    Perfil Verbal: remove as sugestões que a IA tenha inserido apesar da
    proibição. A ausência de elemento visual é justamente o que distingue o
    material Verbal no experimento. Devolve (texto, quantidade_removida).
    """
    return _PADRAO_SUGESTAO.subn("", texto_markdown)

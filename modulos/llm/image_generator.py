import re

def processar_imagens(texto_markdown: str) -> str:
    """
    Varre o texto em busca de tags [SUGESTAO_IMAGEM: descrição] e as formata 
    apenas como um bloco de texto para que o usuário possa gerar manualmente em outra IA.
    """
    # Tolerante a variações que o modelo produz na prática: acento
    # (SUGESTÃO), espaço em vez de underscore, caixa baixa, negrito em volta
    # do rótulo e espaços extras. Sem isso, uma variação faz a sugestão ser
    # entregue ao aluno como texto cru entre colchetes.
    padrao = r'\*{0,2}\[\s*\*{0,2}SUGEST[ÃA]O[_ ]?(?:DE[_ ])?IMAGEM\s*\*{0,2}\s*:\s*(.*?)\s*\]\*{0,2}'
    
    if not re.search(padrao, texto_markdown, re.IGNORECASE | re.DOTALL):
        return texto_markdown

    def formatar_sugestao(match):
        prompt = match.group(1).strip()
        return f"\n> 🎨 **Sugestão de Imagem (Gere manualmente em outra IA):**\n> `{prompt}`\n"

    texto_processado = re.sub(padrao, formatar_sugestao, texto_markdown,
                              flags=re.IGNORECASE | re.DOTALL)
    return texto_processado


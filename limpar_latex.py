"""
limpar_latex.py
Converte notação LaTeX inline ($...$) em texto Unicode legível para humanos.
Uso: python limpar_latex.py material.md [material_limpo.md]
"""

import re
import sys

# Mapa de símbolos LaTeX → Unicode/texto legível
SIMBOLOS = {
    r'\to': '→',
    r'\rightarrow': '→',
    r'\implies': '→',
    r'\gets': '←',
    r'\leftarrow': '←',
    r'\leftrightarrow': '↔',
    r'\Leftrightarrow': '⇔',
    r'\Rightarrow': '⇒',
    r'\Leftarrow': '⇐',
    r'\top': '⊤',
    r'\bot': '⊥',
    r'\int': '∫',
    r'\sum': '∑',
    r'\prod': '∏',
    r'\pm': '±',
    r'\div': '÷',
    r'\approx': '≈',
    r'\iff': '↔',
    r'\neg': '¬',
    r'\lnot': '¬',
    r'\land': '∧',
    r'\wedge': '∧',
    r'\lor': '∨',
    r'\vee': '∨',
    r'\oplus': '⊕',
    r'\therefore': '∴',
    r'\forall': '∀',
    r'\exists': '∃',
    r'\nexists': '∄',
    r'\in': '∈',
    r'\notin': '∉',
    r'\subset': '⊂',
    r'\subseteq': '⊆',
    r'\supset': '⊃',
    r'\supseteq': '⊇',
    r'\cup': '∪',
    r'\cap': '∩',
    r'\emptyset': '∅',
    r'\infty': '∞',
    r'\equiv': '≡',
    r'\neq': '≠',
    r'\leq': '≤',
    r'\geq': '≥',
    r'\times': '×',
    r'\cdot': '·',
    r'\cdots': '⋯',
    r'\dots': '…',
    r'\ldots': '…',
    r'\quad': '  ',
    r'\qquad': '    ',
    r'\,': ' ',
    r'\;': ' ',
    r'\!': '',
    r'\ ': ' ',
}

# Um comando LaTeX termina onde acabam as letras: '\in' não pode casar dentro
# de '\int', nem '\to' dentro de '\top'. Comandos fora do mapa ficam intactos.
_PADRAO_COMANDO = re.compile(r'\\(?:[A-Za-z]+|[,;! ])')

# Delimitadores de fórmula pela regra do Pandoc: o '$' de abertura não pode ser
# seguido de espaço, o de fechamento não pode vir depois de espaço nem antes de
# um dígito. É o que impede 'R$ 10,00 e R$ 5,00' de ser lido como fórmula.
_PADRAO_FORMULA_EM_BLOCO = re.compile(r'\$\$([^$]+?)\$\$')
_PADRAO_FORMULA_EM_LINHA = re.compile(r'(?<![\\$])\$(?![\s$])([^$\n]*?[^\s$\\])\$(?![\d$])')


def converter_expressao_latex(expr: str) -> str:
    """Converte uma expressão LaTeX individual em texto Unicode."""
    resultado = _PADRAO_COMANDO.sub(lambda m: SIMBOLOS.get(m.group(0), m.group(0)), expr)

    # Remover comandos \text{...} mantendo conteúdo
    resultado = re.sub(r'\\text\{([^}]*)\}', r'\1', resultado)
    resultado = re.sub(r'\\textbf\{([^}]*)\}', r'\1', resultado)
    resultado = re.sub(r'\\textit\{([^}]*)\}', r'\1', resultado)
    resultado = re.sub(r'\\mathbf\{([^}]*)\}', r'\1', resultado)

    # Remover \overline{X} → X̅ (com combining overline) ou simplificar para ¬X
    resultado = re.sub(r'\\overline\{([^}]*)\}', r'¬\1', resultado)
    resultado = re.sub(r'\\bar\{([^}]*)\}', r'¬\1', resultado)

    # Limpar espaços duplos residuais
    resultado = re.sub(r'  +', ' ', resultado)

    return resultado.strip()


def processar_markdown(texto: str) -> str:
    """Processa todo o texto Markdown, convertendo expressões LaTeX inline."""

    def substituir_expressao(match):
        expr = match.group(1)
        return converter_expressao_latex(expr)

    # $$...$$ PRIMEIRO: se a busca por $...$ rodasse antes, casaria dentro dos
    # "$$" e deixaria um "$" solto de cada lado.
    resultado = _PADRAO_FORMULA_EM_BLOCO.sub(substituir_expressao, texto)
    resultado = _PADRAO_FORMULA_EM_LINHA.sub(substituir_expressao, resultado)

    return resultado


def main():
    if len(sys.argv) < 2:
        print("Uso: python limpar_latex.py <arquivo.md> [saida.md]")
        sys.exit(1)

    entrada = sys.argv[1]
    saida = sys.argv[2] if len(sys.argv) > 2 else entrada.replace('.md', '_limpo.md')

    with open(entrada, 'r', encoding='utf-8') as f:
        conteudo = f.read()

    # Contar ocorrências antes
    ocorrencias_antes = len(_PADRAO_FORMULA_EM_LINHA.findall(conteudo))

    conteudo_limpo = processar_markdown(conteudo)

    # Contar ocorrências depois
    ocorrencias_depois = len(_PADRAO_FORMULA_EM_LINHA.findall(conteudo_limpo))

    with open(saida, 'w', encoding='utf-8') as f:
        f.write(conteudo_limpo)

    print(f"Expressões LaTeX encontradas: {ocorrencias_antes}")
    print(f"Expressões LaTeX restantes:   {ocorrencias_depois}")
    print(f"Arquivo salvo em: {saida}")


if __name__ == '__main__':
    main()
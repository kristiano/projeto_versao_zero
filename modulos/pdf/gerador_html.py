# gerador_html.py
# Renderiza o material adaptado (Markdown) em uma página HTML autocontida e
# otimizada para impressão: o aluno abre o arquivo no navegador e usa
# Ctrl+P / ⌘+P para salvar em PDF, sem o projeto depender do WeasyPrint
# (e, por consequência, sem depender de Pango/Cairo instalados no sistema).
#
# Identidade visual (capa, paleta e estilo do conteúdo) portada do trabalho de
# Juliana Costa (api-personalizacao-inteligente), originalmente escrita para
# WeasyPrint. As adaptações necessárias para a impressão pelo navegador estão
# comentadas ao longo do arquivo.

import base64
import html
import os
import re
import webbrowser
from datetime import datetime
from pathlib import Path
from string import Template

import markdown

# ---------------------------------------------------------------------------
# Paleta institucional
# ---------------------------------------------------------------------------
# Dourado e turquesa não têm contraste suficiente para texto em fundo claro,
# então aparecem apenas em filetes, bordas e formas.
COR_VINHO = "#6B1230"
COR_DOURADO = "#E8B22E"
COR_TURQUESA = "#1E8F8A"
COR_TURQUESA_TEXTO = "#17706C"
COR_CREME = "#F5F1EA"
COR_GRAFITE = "#2D3036"
COR_LINHA = "#E3DCCD"

# A fonte DejaVu vem primeiro para manter a métrica do projeto de origem onde
# ela existir; nas demais máquinas cai no sistema, sem baixar nada da rede.
PILHA_DE_FONTES = (
    '"DejaVu Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, '
    'Helvetica, Arial, sans-serif'
)
PILHA_DE_FONTES_MONO = '"DejaVu Sans Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'

CAMINHO_DA_LOGO_UFMA = Path(__file__).parent / "assets" / "ufma_logo.png"
ASSINATURA_PNG = b"\x89PNG\r\n\x1a\n"
TAMANHO_MAXIMO_DA_LOGO_EM_BYTES = 2 * 1024 * 1024

# ---------------------------------------------------------------------------
# Extração de título e subtítulo para a capa
# ---------------------------------------------------------------------------
TITULO_PADRAO = "Material Didático"
TAMANHO_MAXIMO_DO_TITULO = 120
TAMANHO_MINIMO_DO_SUBTITULO = 40
TAMANHO_MAXIMO_DO_SUBTITULO = 200
BLOCOS_EXAMINADOS_PARA_SUBTITULO = 10
LIMITE_TITULO_CURTO = 24
LIMITE_TITULO_MEDIO = 48
LIMITE_TITULO_LONGO = 80
LARGURA_DA_COLUNA_DO_TITULO_EM_PT = 400.0
TAMANHO_MINIMO_DO_TITULO_EM_PT = 12.0

_PADRAO_QUEBRA_DE_PALAVRA = re.compile(r"[\s\-–—/]+")
_PADRAO_TITULO_H1 = re.compile(r"^ {0,3}#[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_PADRAO_IMAGEM_MARKDOWN = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_PADRAO_LINK_MARKDOWN = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_PADRAO_TAG_HTML = re.compile(r"<[^>]*>")
_PADRAO_ENFASE = re.compile(r"[*_`]")
# Blocos que não são texto corrido: títulos, citações, tabelas, listas, imagens,
# HTML, código, fórmulas em bloco, réguas e marcações de sugestão.
_PADRAO_BLOCO_ESPECIAL = re.compile(r"^(#{1,6}[ \t]|>|\||[-*+][ \t]|\d+[.)][ \t]|!\[|<|`|~|\$\$|\[)")
_PADRAO_SUBLINHADO_SETEXT = re.compile(r"^\s*(=+|-{3,})\s*$")


def _texto_simples(texto: str) -> str:
    """Remove marcação Markdown/HTML e caracteres de controle de um trecho vindo do modelo."""
    texto = _PADRAO_IMAGEM_MARKDOWN.sub("", texto)
    texto = _PADRAO_LINK_MARKDOWN.sub(r"\1", texto)
    texto = _PADRAO_TAG_HTML.sub("", texto)
    texto = _PADRAO_ENFASE.sub("", texto)
    texto = "".join(c for c in texto if c.isprintable() or c.isspace())
    return " ".join(texto.split())


def _truncar(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    corte = texto[:limite]
    if " " in corte:
        corte = corte.rsplit(" ", 1)[0]
    return corte.rstrip(" ,;:.-–—") + "…"


def _linhas_fora_de_codigo(linhas, inicio: int = 0):
    """Ignora blocos de código cercados (``` ou ~~~): o que está lá dentro não é título."""
    dentro_de_codigo = False
    for indice in range(inicio, len(linhas)):
        linha = linhas[indice]
        if linha.lstrip().startswith(("```", "~~~")):
            dentro_de_codigo = not dentro_de_codigo
            continue
        if not dentro_de_codigo:
            yield indice, linha


def _extrair_titulo(linhas):
    """Primeiro título de nível 1 (ATX). Devolve (título limpo, índice) ou (None, -1)."""
    for indice, linha in _linhas_fora_de_codigo(linhas):
        encontrado = _PADRAO_TITULO_H1.match(linha)
        if encontrado is None:
            continue
        titulo = _texto_simples(encontrado.group(1))
        if titulo:
            return _truncar(titulo, TAMANHO_MAXIMO_DO_TITULO), indice
    return None, -1


def _candidato_a_subtitulo(bloco):
    if _PADRAO_BLOCO_ESPECIAL.match(bloco[0].lstrip()):
        return None
    if any("|" in linha or _PADRAO_SUBLINHADO_SETEXT.match(linha) for linha in bloco):
        return None
    texto = _texto_simples(" ".join(bloco))
    if len(texto) < TAMANHO_MINIMO_DO_SUBTITULO:
        return None
    return _truncar(texto, TAMANHO_MAXIMO_DO_SUBTITULO)


def _extrair_subtitulo(linhas, inicio: int):
    """Primeiro parágrafo de texto corrido (longo o bastante) depois do título."""
    bloco = []
    examinados = 0

    def avaliar():
        nonlocal examinados, bloco
        if not bloco:
            return None
        examinados += 1
        candidato = _candidato_a_subtitulo(bloco)
        bloco = []
        return candidato

    for _indice, linha in _linhas_fora_de_codigo(linhas, inicio):
        if linha.strip():
            bloco.append(linha)
            continue
        candidato = avaliar()
        if candidato is not None:
            return candidato
        if examinados >= BLOCOS_EXAMINADOS_PARA_SUBTITULO:
            return None
    return avaliar() if examinados < BLOCOS_EXAMINADOS_PARA_SUBTITULO else None


def _tamanho_do_titulo(titulo: str) -> float:
    """Corpo do título em pt, limitado pelo comprimento e pela maior palavra."""
    total = len(titulo)
    if total <= LIMITE_TITULO_CURTO:
        por_comprimento = 40.0
    elif total <= LIMITE_TITULO_MEDIO:
        por_comprimento = 32.0
    elif total <= LIMITE_TITULO_LONGO:
        por_comprimento = 25.0
    else:
        por_comprimento = 20.0
    maior_palavra = max((len(p) for p in _PADRAO_QUEBRA_DE_PALAVRA.split(titulo)), default=1)
    por_palavra = LARGURA_DA_COLUNA_DO_TITULO_EM_PT / max(maior_palavra, 1)
    return round(max(min(por_comprimento, por_palavra), TAMANHO_MINIMO_DO_TITULO_EM_PT), 1)


def _dados_da_capa(conteudo_markdown: str, assunto: str):
    """
    Título e subtítulo da capa.

    O 'assunto' (nome da disciplina, vindo do main.py) tem PRIORIDADE sobre o
    primeiro título do material adaptado: o H1 do texto gerado é o nome da
    primeira seção, não o da disciplina — e muitos materiais nem têm H1, o que
    antes fazia a capa cair no rótulo genérico. O primeiro título do material
    continua servindo de fallback e de âncora para localizar o subtítulo.
    """
    linhas = conteudo_markdown.splitlines()
    titulo, posicao = _extrair_titulo(linhas)
    subtitulo = _extrair_subtitulo(linhas, posicao + 1)
    nome_da_disciplina = _truncar(_texto_simples(assunto or ""), TAMANHO_MAXIMO_DO_TITULO)
    return nome_da_disciplina or titulo or TITULO_PADRAO, subtitulo


def _logo_ufma_data_uri():
    """Embute a logo como data URI. Sem o arquivo, a capa sai só com texto."""
    try:
        conteudo = CAMINHO_DA_LOGO_UFMA.read_bytes()
    except OSError as exc:
        print(f"   (Aviso: logo da UFMA indisponível, capa sem logo — {type(exc).__name__})")
        return None
    if not conteudo.startswith(ASSINATURA_PNG) or len(conteudo) > TAMANHO_MAXIMO_DA_LOGO_EM_BYTES:
        print("   (Aviso: arquivo da logo da UFMA inválido, capa sem logo.)")
        return None
    return "data:image/png;base64," + base64.b64encode(conteudo).decode("ascii")


# ---------------------------------------------------------------------------
# Ilustração da capa
# ---------------------------------------------------------------------------
# Geometria em milímetros (viewBox = página A4): faixa diagonal, cunhas, perfil
# com trilhas de circuito e uma rede discreta de nós ligados.
SVG_CAPA = Template(
    """<svg class="capa-fundo" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 210 297"
     preserveAspectRatio="none" aria-hidden="true">
  <polygon points="188,0 210,0 210,22 180,22" fill="$turquesa"/>
  <polygon points="164,50 184,22 196,22 176,50" fill="$dourado"/>
  <polygon points="192,22 210,22 210,186 162,212 134,131 192,70" fill="$vinho"/>
  <polyline points="148,106 210,44" fill="none" stroke="$dourado" stroke-width="0.45"/>
  <polyline points="166,224 210,194" fill="none" stroke="$dourado" stroke-width="0.45"/>
  <g fill="none" stroke="$dourado" stroke-linecap="round" stroke-linejoin="round">
    <path stroke-width="0.9" d="M178,98 C166,104 158,114 157,126 L156,131 L147,143 L153,146
      L152,150 L149,153 L153,156 L152,162 C152,168 155,171 160,172 L168,174
      C170,180 170,190 170,206"/>
    <path stroke-width="0.9" d="M178,98 C190,94 206,98 210,108"/>
    <g stroke-width="0.5" opacity="0.9">
      <path d="M176,112 L188,112 L192,118 L192,128"/>
      <path d="M172,126 L182,126 L186,132 L200,132"/>
      <path d="M166,140 L178,140 L182,146 L196,146 L200,152"/>
      <path d="M164,156 L174,156 L178,162 L190,162"/>
      <path d="M180,172 L190,172 L194,178 L206,178"/>
    </g>
  </g>
  <g>
    <circle cx="192" cy="128" r="2.2" fill="$turquesa"/>
    <circle cx="200" cy="132" r="2.2" fill="$dourado"/>
    <circle cx="200" cy="152" r="2.2" fill="$dourado"/>
    <circle cx="190" cy="162" r="2.2" fill="$turquesa"/>
    <circle cx="206" cy="178" r="2.2" fill="$dourado"/>
    <circle cx="176" cy="112" r="1.6" fill="$dourado"/>
  </g>
  <polygon points="140,262 160,236 170,236 150,262" fill="$dourado"/>
  <polygon points="152,282 176,252 184,252 160,282" fill="$turquesa"/>
  <g fill="none" stroke="$vinho" stroke-width="0.35" opacity="0.28">
    <polyline points="12,262 32,246 50,252 68,230 92,236 114,212"/>
    <polyline points="32,246 38,230 56,222"/>
    <polyline points="68,230 76,214"/>
  </g>
  <g fill="$vinho" opacity="0.32">
    <circle cx="12" cy="262" r="1.5"/><circle cx="32" cy="246" r="1.5"/>
    <circle cx="50" cy="252" r="1.5"/><circle cx="68" cy="230" r="1.5"/>
    <circle cx="92" cy="236" r="1.5"/><circle cx="114" cy="212" r="1.5"/>
    <circle cx="56" cy="222" r="1.5"/><circle cx="76" cy="214" r="1.5"/>
  </g>
  <g opacity="0.55">
    <circle cx="38" cy="230" r="1.6" fill="$turquesa"/>
    <circle cx="114" cy="212" r="1.6" fill="$dourado"/>
  </g>
</svg>"""
).substitute(vinho=COR_VINHO, dourado=COR_DOURADO, turquesa=COR_TURQUESA)


# ---------------------------------------------------------------------------
# Folha de estilo
# ---------------------------------------------------------------------------
ESTILO_CSS = Template(
    """
/* ===== Página (usada pelo navegador ao imprimir) =====
   Nota: o projeto de origem usava @bottom-center com counter(page) para numerar
   as páginas. Isso é recurso de Paged Media do WeasyPrint e nenhum navegador
   suporta — na impressão pelo navegador, o próprio diálogo de impressão oferece
   cabeçalho/rodapé com número de página. */
@page {
  size: A4;
  margin: 25mm 22mm;
}

/* Página nomeada só para a capa, sem margem, para que o fundo e a ilustração
   sangrem até a borda do papel. Margens negativas não funcionam aqui: o Chrome
   mantém o bloco dentro da área de conteúdo da @page e a capa sai emoldurada
   de branco. Páginas nomeadas são suportadas no Chrome a partir da versão 110. */
@page capa {
  size: A4;
  margin: 0;
}

* { box-sizing: border-box; }

html {
  font-family: $fontes;
  font-size: 10.5pt;
  line-height: 1.55;
  color: $grafite;
}

body { margin: 0; overflow-wrap: break-word; background: #fff; }

.pagina { max-width: 190mm; margin: 0 auto; padding: 16mm 0 24mm; }

/* ===== Capa ===== */
/* No WeasyPrint a capa usava uma @page nomeada com margem zero e fundo creme.
   Navegadores não pintam fundo de @page nem lidam bem com páginas nomeadas, então
   a capa virou um bloco de tamanho A4 que carrega o próprio fundo e sangra até a
   borda na impressão. */
.capa {
  position: relative;
  width: 210mm;
  height: 296mm;
  margin: 0 auto 10mm;
  overflow: hidden;
  background: $creme;
  color: $grafite;
  break-after: page;
  page-break-after: always;
}

.capa p { margin: 0; orphans: 1; widows: 1; text-align: left; hyphens: manual; }

.capa-fundo { position: absolute; left: 0; top: 0; width: 210mm; height: 297mm; }

/* O prefixo ".capa " é necessário: sem ele, ".capa p { margin: 0 }" tem
   especificidade maior e zera as margens do título e do subtítulo. */
.capa .capa-logo {
  position: absolute; left: 22mm; top: 16mm; width: 32mm; height: 32mm;
  margin: 0; max-width: none; max-height: none;
}

.capa-id-ufma {
  position: absolute; left: 60mm; top: 27mm; width: 38mm;
  font-size: 8.5pt; font-weight: bold; line-height: 1.35; letter-spacing: 1.2pt;
  color: $vinho;
}

.capa-id-ccia {
  position: absolute; left: 102mm; top: 25mm; width: 60mm;
  padding-left: 5mm; border-left: 0.4mm solid $vinho;
}
.capa-id-ccia .sigla { font-size: 21pt; font-weight: bold; line-height: 1.1; color: $vinho; }
.capa-id-ccia .nome { font-size: 8pt; line-height: 1.35; color: $vinho; }

.capa-texto { position: absolute; left: 22mm; top: 76mm; width: 106mm; }
.capa .capa-rotulo { font-size: 8.5pt; letter-spacing: 2.2pt; color: $vinho; }
.capa-filete { width: 14mm; height: 0.9mm; margin-top: 4mm; background: $dourado; }
.capa .capa-titulo {
  margin-top: 9mm; font-weight: bold; color: $vinho; line-height: 1.12;
  overflow-wrap: anywhere;
}
.capa .capa-subtitulo {
  margin-top: 8mm; font-size: 11pt; line-height: 1.5; overflow-wrap: anywhere;
}

/* ===== Conteúdo ===== */
h1, h2, h3, h4 {
  color: $vinho;
  line-height: 1.25;
  break-after: avoid;
  break-inside: avoid;
}
h1 { font-size: 20pt; margin: 0 0 12pt; padding-bottom: 6pt; border-bottom: 2pt solid $dourado; }
h2 { font-size: 15pt; margin: 20pt 0 8pt; padding-left: 8pt; border-left: 3.5pt solid $dourado; }
h3 { font-size: 12.5pt; margin: 16pt 0 6pt; }
h4 { font-size: 11pt; margin: 12pt 0 4pt; color: $turquesa_texto; }

p { margin: 0 0 8pt; orphans: 3; widows: 3; text-align: justify; hyphens: auto; }
a { color: $vinho; }

ul, ol { margin: 0 0 8pt; padding-left: 20pt; }
li { margin-bottom: 3pt; text-align: justify; hyphens: auto; }
li::marker { color: $turquesa; }

blockquote {
  margin: 10pt 0;
  padding: 8pt 14pt;
  border-left: 3pt solid $dourado;
  background: $creme;
  color: $grafite;
  break-inside: avoid;
}
blockquote p:last-child { margin-bottom: 0; }

/* Blocos de atividade da dimensão Processamento (Felder-Silverman).
   A classe é o que permite contar os blocos e comparar perfis no HTML. */
.bloco-atividade {
  margin: 12pt 0;
  padding: 8pt 14pt 9pt;
  border: 0.75pt solid $linha;
  border-left-width: 4pt;
  border-radius: 2pt;
  background: #fff;
  break-inside: avoid;
}
.bloco-atividade p { margin: 0; }
.bloco-atividade-rotulo {
  font-size: 8pt;
  font-weight: 700;
  letter-spacing: 1.2pt;
  text-transform: uppercase;
  margin-bottom: 3pt !important;
}
.bloco-tente-agora { border-left-color: $turquesa; }
.bloco-tente-agora .bloco-atividade-rotulo { color: $turquesa_texto; }
.bloco-pare-e-reflita { border-left-color: $vinho; background: $creme; }
.bloco-pare-e-reflita .bloco-atividade-rotulo { color: $vinho; }

table { width: 100%; border-collapse: collapse; margin: 10pt 0 12pt; font-size: 9.5pt; }
thead { display: table-header-group; }
th, td {
  border: 0.75pt solid $linha;
  padding: 5pt 7pt;
  text-align: left;
  vertical-align: top;
  /* "anywhere" (e não "break-word") entra no cálculo da largura mínima da coluna;
     com "break-word" uma palavra longa alarga a tabela além da página. */
  overflow-wrap: anywhere;
}
th { background: $creme; color: $vinho; font-weight: bold; border-bottom: 1.5pt solid $vinho; }
tr { break-inside: avoid; }

pre {
  font-family: $mono;
  font-size: 8.5pt;
  line-height: 1.4;
  background: $creme;
  border: 0.75pt solid $linha;
  border-left: 3pt solid $turquesa;
  padding: 8pt 10pt;
  margin: 8pt 0 12pt;
  white-space: pre-wrap;
  overflow-wrap: break-word;
}
code { font-family: $mono; font-size: 9pt; background: $creme; color: $vinho; }
pre code { background: none; color: inherit; font-size: inherit; }

img { display: block; max-width: 100%; height: auto; margin: 10pt auto; break-inside: avoid; }

hr { border: 0; border-top: 1pt solid $dourado; margin: 14pt 0; }

/* ===== Impressão ===== */
@media print {
  /* Sem isso o navegador descarta os fundos: a capa sairia branca, sem a
     ilustração nem a faixa de cor. */
  * { -webkit-print-color-adjust: exact; print-color-adjust: exact; }

  body { background: #fff; }

  /* A @page já aplica as margens; o container não pode somar as dele. */
  .pagina { max-width: none; margin: 0; padding: 0; }

  /* A capa usa a @page "capa" (margem zero), então ocupa o papel inteiro. */
  .capa {
    page: capa;
    width: 210mm;
    height: 297mm;
    margin: 0;
    break-after: page;
    page-break-after: always;
  }

  a { color: inherit; text-decoration: none; }
}
"""
).substitute(
    fontes=PILHA_DE_FONTES,
    mono=PILHA_DE_FONTES_MONO,
    vinho=COR_VINHO,
    dourado=COR_DOURADO,
    turquesa=COR_TURQUESA,
    turquesa_texto=COR_TURQUESA_TEXTO,
    creme=COR_CREME,
    grafite=COR_GRAFITE,
    linha=COR_LINHA,
)


def _renderizar_capa(titulo: str, subtitulo) -> str:
    """
    Monta a capa. Título e subtítulo vêm de conteúdo gerado por modelo: tudo escapado.

    A capa NÃO mostra o perfil de aprendizagem nem a data de geração: o aluno
    não pode saber para qual estilo o material foi adaptado, senão a avaliação
    com alunos fica enviesada.
    """
    bloco_subtitulo = (
        f'<p class="capa-subtitulo">{html.escape(subtitulo)}</p>' if subtitulo else ""
    )
    logo = _logo_ufma_data_uri()
    bloco_logo = (
        f'<img class="capa-logo" src="{logo}" alt="Logo da Universidade Federal do Maranhão">'
        if logo
        else ""
    )
    return (
        '<section class="capa">'
        f"{SVG_CAPA}"
        f"{bloco_logo}"
        '<div class="capa-id-ufma">UNIVERSIDADE<br>FEDERAL DO<br>MARANHÃO</div>'
        '<div class="capa-id-ccia">'
        '<p class="sigla">CCIA</p>'
        '<p class="nome">Ciência da Computação e Inteligência Artificial | UFMA</p>'
        "</div>"
        '<div class="capa-texto">'
        '<p class="capa-rotulo">MATERIAL DIDÁTICO PERSONALIZADO</p>'
        '<div class="capa-filete"></div>'
        f'<p class="capa-titulo" style="font-size: {_tamanho_do_titulo(titulo)}pt">'
        f"{html.escape(titulo)}</p>"
        f"{bloco_subtitulo}"
        "</div>"
        "</section>"
    )


_PADRAO_ITEM_DE_LISTA = re.compile(r"^[ ]{0,3}(?:[-*+]|\d+\.)[ \t]+\S")
_PADRAO_CERCA_DE_CODIGO = re.compile(r"^[ ]{0,3}(```|~~~)")


def _separar_listas_coladas(conteudo_markdown: str) -> str:
    """
    Insere uma linha em branco antes de uma lista colada ao parágrafo anterior.

    O python-markdown só reconhece a lista se houver linha em branco antes
    dela; sem isso, 'Observe as frases:\n- A\n- B' vira um parágrafo com os
    hífens visíveis para o aluno. A IA e o extrator de PDF produzem esse
    padrão com frequência. Não mexe em blocos de código, tabelas nem em itens
    seguidos (que já fazem parte da mesma lista).
    """
    saida = []
    anterior = ""
    dentro_de_codigo = False
    for linha in conteudo_markdown.splitlines():
        if _PADRAO_CERCA_DE_CODIGO.match(linha):
            dentro_de_codigo = not dentro_de_codigo
        elif (
            not dentro_de_codigo
            and _PADRAO_ITEM_DE_LISTA.match(linha)
            and anterior.strip()
            and not _PADRAO_ITEM_DE_LISTA.match(anterior)
            and not anterior.lstrip().startswith(("#", ">", "<"))
            and not anterior.startswith(("    ", "\t"))
        ):
            saida.append("")
        saida.append(linha)
        anterior = linha
    return "\n".join(saida)


def gerar_html(
    material_adaptado: str,
    assunto: str,
    pasta_saida: str = "materiais_gerados",
    abrir_no_navegador: bool = True,
) -> str:
    """
    Converte o material adaptado em uma página HTML autocontida e pronta para
    impressão, e salva também a versão bruta em Markdown.

    Retorna o caminho absoluto do arquivo HTML gerado.
    """
    print("\n***\nGerando página HTML do material adaptado (pronta para impressão)...")
    os.makedirs(pasta_saida, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    caminho_html = os.path.abspath(os.path.join(pasta_saida, f"material_{timestamp}.html"))

    caminho_md_adaptado = os.path.join(pasta_saida, f"material_{timestamp}.md")
    with open(caminho_md_adaptado, "w", encoding="utf-8") as f:
        f.write(material_adaptado)
    print(f"Versão bruta do conteúdo da IA salva em Markdown: {caminho_md_adaptado}")

    titulo, subtitulo = _dados_da_capa(material_adaptado, assunto)

    corpo_html = markdown.markdown(
        _separar_listas_coladas(material_adaptado),
        extensions=["tables", "fenced_code", "sane_lists"],
    )

    capa_html = _renderizar_capa(titulo, subtitulo)

    pagina = f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(titulo)}</title>
<style>
{ESTILO_CSS}
</style>
</head>
<body>
{capa_html}
<div class="pagina">
{corpo_html}
</div>
</body>
</html>
"""

    with open(caminho_html, "w", encoding="utf-8") as f:
        f.write(pagina)

    print(f"Página HTML gerada com sucesso: {caminho_html}\n***\n")

    if abrir_no_navegador:
        try:
            webbrowser.open(Path(caminho_html).as_uri())
            print("A página foi aberta no seu navegador padrão.")
        except Exception as e:
            print(f"(Não foi possível abrir o navegador automaticamente: {e})")
            print("Abra o arquivo manualmente no caminho indicado acima.")

    return caminho_html

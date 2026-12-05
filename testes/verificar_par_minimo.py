"""
Verificação do par mínimo da dimensão Processamento (Felder-Silverman).

Compara dois materiais gerados que diferem SÓ na Q4 (Ativo x Reflexivo) e
roda os critérios de aceite T1-T6:

  T1  blocos 'Tente agora' no Ativo            >= MINIMO
  T2  blocos 'Pare e reflita' no Ativo          == 0
  T3  blocos 'Pare e reflita' no Reflexivo      >= MINIMO
  T4  blocos 'Tente agora' no Reflexivo         == 0
  T5  núcleo de conteúdo igual nos dois:
        a) mesmas seções numeradas
        b) mesmas linhas de tabela-verdade (e iguais às do original, se informado)
        c) mesma quantidade de itens na seção de exercícios
  T6  seções numeradas na ordem do original, nos dois

Uso:
  python testes/verificar_par_minimo.py ATIVO.html REFLEXIVO.html [conteudo.md]

Com o conteudo.md, a T5b também confere as tabelas contra o material do
professor (após o mesmo recorte que o main.py aplica).
"""

import html as html_lib
import os
import re
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modulos.llm.blocos_atividade import MINIMO_DE_BLOCOS_DO_PERFIL  # noqa: E402

VALORES_LOGICOS = {"v": "V", "verdadeiro": "V", "f": "F", "falso": "F"}
PADRAO_NUMERO_DE_SECAO = re.compile(r"^\s*(\d+(?:\.\d+)+|\d+)\b")


def _sem_tags(trecho: str) -> str:
    return " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", trecho)).split())


def _contar_classe(pagina: str, classe: str) -> int:
    return len(re.findall(r'class="bloco-atividade ' + re.escape(classe) + r'"', pagina))


def _secoes_numeradas(pagina: str):
    """
    Seções numeradas na ordem do documento. Conta tanto títulos (<h1>-<h6>)
    quanto parágrafos que ABREM com número de seção em negrito: o extrator de
    PDF às vezes entrega um título do professor como linha em negrito
    ('**1.3.5 Bicondicional**'), e a IA pode mantê-lo assim ou promovê-lo a
    título — as duas formas preservam a seção.
    """
    padrao = re.compile(
        r"<h[1-6][^>]*>(.*?)</h[1-6]>"
        r"|<p>\s*<strong>(\s*\d+(?:\.\d+)+\b.*?)</strong>",
        re.S,
    )
    secoes = []
    for titulo, negrito in padrao.findall(pagina):
        achado = PADRAO_NUMERO_DE_SECAO.match(_sem_tags(titulo or negrito))
        if achado:
            secoes.append(achado.group(1))
    return secoes


def _linhas_logicas(celulas):
    normalizadas = [VALORES_LOGICOS.get(c.strip().lower().strip("*")) for c in celulas]
    if len(normalizadas) >= 2 and all(normalizadas):
        return "".join(normalizadas)
    return None


def _tabela_verdade_html(pagina: str) -> Counter:
    linhas = Counter()
    for linha in re.findall(r"<tr>(.*?)</tr>", pagina, re.S):
        celulas = [_sem_tags(c) for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", linha, re.S)]
        chave = _linhas_logicas(celulas)
        if chave:
            linhas[chave] += 1
    return linhas


def _tabela_verdade_markdown(texto: str) -> Counter:
    linhas = Counter()
    for linha in texto.splitlines():
        if linha.strip().startswith("|"):
            chave = _linhas_logicas(linha.strip().strip("|").split("|"))
            if chave:
                linhas[chave] += 1
    return linhas


def _itens_de_exercicio(pagina: str) -> int:
    """
    Itens entre o título que contém 'Exercício' e o próximo título. Conta os
    marcadores de enunciado e de alternativa ('1)', '2.', 'a)', 'b.'), porque
    a IA nem sempre gera uma lista HTML: muitas vezes são parágrafos.
    """
    achado = re.search(r"<h[1-6][^>]*>(?:(?!</h).)*Exerc[íi]cio.*?</h[1-6]>(.*?)(?=<h[1-6]|$)",
                       pagina, re.S | re.I)
    if not achado:
        return 0
    texto = _sem_tags(achado.group(1).replace("<li>", " 0) "))
    return len(re.findall(r"(?:^|\s)(?:\d{1,2}|[a-z])[).]\s", texto))


def _em_ordem(secoes) -> bool:
    chaves = [tuple(int(p) for p in s.split(".")) for s in secoes]
    return all(a <= b for a, b in zip(chaves, chaves[1:]))


def verificar(caminho_ativo: str, caminho_reflexivo: str, caminho_fonte: str = ""):
    ativo = open(caminho_ativo, encoding="utf-8").read()
    reflexivo = open(caminho_reflexivo, encoding="utf-8").read()

    resultados = []

    def registrar(codigo, descricao, obtido, passou):
        resultados.append((codigo, descricao, obtido, passou))

    t_ativo = _contar_classe(ativo, "bloco-tente-agora")
    p_ativo = _contar_classe(ativo, "bloco-pare-e-reflita")
    t_reflex = _contar_classe(reflexivo, "bloco-tente-agora")
    p_reflex = _contar_classe(reflexivo, "bloco-pare-e-reflita")
    registrar("T1", f"'Tente agora' no Ativo >= {MINIMO_DE_BLOCOS_DO_PERFIL}", t_ativo, t_ativo >= MINIMO_DE_BLOCOS_DO_PERFIL)
    registrar("T2", "'Pare e reflita' no Ativo == 0", p_ativo, p_ativo == 0)
    registrar("T3", f"'Pare e reflita' no Reflexivo >= {MINIMO_DE_BLOCOS_DO_PERFIL}", p_reflex, p_reflex >= MINIMO_DE_BLOCOS_DO_PERFIL)
    registrar("T4", "'Tente agora' no Reflexivo == 0", t_reflex, t_reflex == 0)

    secoes_a, secoes_r = _secoes_numeradas(ativo), _secoes_numeradas(reflexivo)
    so_a = sorted(set(secoes_a) - set(secoes_r))
    so_r = sorted(set(secoes_r) - set(secoes_a))
    registrar("T5a", "mesmas seções numeradas", f"{len(set(secoes_a))} x {len(set(secoes_r))}"
              + (f" | só Ativo: {so_a}" if so_a else "") + (f" | só Reflexivo: {so_r}" if so_r else ""),
              not so_a and not so_r)

    tv_a, tv_r = _tabela_verdade_html(ativo), _tabela_verdade_html(reflexivo)
    descricao = f"{sum(tv_a.values())} x {sum(tv_r.values())} linhas V/F"
    passou = tv_a == tv_r
    if caminho_fonte:
        from modulos.llm.rewrite import limitar_escopo
        fonte, _ = limitar_escopo(open(caminho_fonte, encoding="utf-8").read())
        tv_fonte = _tabela_verdade_markdown(fonte)
        faltam_a = tv_fonte - tv_a
        faltam_r = tv_fonte - tv_r
        descricao += f" (original: {sum(tv_fonte.values())})"
        if faltam_a:
            descricao += f" | faltam no Ativo: {dict(faltam_a)}"
        if faltam_r:
            descricao += f" | faltam no Reflexivo: {dict(faltam_r)}"
        passou = passou and not faltam_a and not faltam_r
    registrar("T5b", "mesmas linhas de tabela-verdade", descricao, passou)

    ex_a, ex_r = _itens_de_exercicio(ativo), _itens_de_exercicio(reflexivo)
    registrar("T5c", "mesmos itens na seção de exercícios", f"{ex_a} x {ex_r}", ex_a == ex_r and ex_a > 0)

    ordem_a, ordem_r = _em_ordem(secoes_a), _em_ordem(secoes_r)
    registrar("T6", "seções na ordem do original", f"Ativo {'ok' if ordem_a else 'FORA'} | "
              f"Reflexivo {'ok' if ordem_r else 'FORA'}", ordem_a and ordem_r)

    print(f"\nAtivo     : {caminho_ativo}\nReflexivo : {caminho_reflexivo}\n")
    for codigo, descricao, obtido, ok in resultados:
        print(f"  {'PASSOU' if ok else 'FALHOU'}  {codigo:<4} {descricao:<42} {obtido}")
    total = sum(1 for r in resultados if r[3])
    print(f"\n  {total}/{len(resultados)} critérios atendidos.")
    if not _em_ordem(secoes_a):
        print(f"  ordem no Ativo    : {secoes_a}")
    if not _em_ordem(secoes_r):
        print(f"  ordem no Reflexivo: {secoes_r}")
    return all(r[3] for r in resultados)


if __name__ == "__main__":
    if len(sys.argv) not in (3, 4):
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(0 if verificar(*sys.argv[1:]) else 1)

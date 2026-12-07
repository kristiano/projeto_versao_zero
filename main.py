# main.py
import os

from modulos.aluno.questionario import aplicar_questionario, mapear_dimensoes, exibir_resultado
from modulos.pdf.leitor_pdf import converter_pdf_para_md, identificar_disciplina
from modulos.llm.rewrite import (
    LIMITE_DO_RECORTE,
    MARCADOR_DE_FALHA,
    adaptar_material,
    dividir_em_blocos,
    limitar_escopo,
)
from modulos.llm.gemini_config import ErroAutenticacaoAPI
from modulos.llm.image_generator import processar_imagens, remover_sugestoes_de_imagem
from modulos.llm.blocos_atividade import processar_blocos_de_atividade
from modulos.pdf.gerador_html import gerar_html
from limpar_latex import processar_markdown

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PASTA_DE_SAIDA = os.path.join(BASE_DIR, "materiais_gerados")

# Mínimo de texto extraído para considerar que o PDF é adaptável. Abaixo disso,
# provavelmente é um PDF só de imagens sem OCR possível, protegido ou corrompido.
MIN_CARACTERES_UTEIS = 200

# Nome da disciplina impresso na capa do material.
# O nome da disciplina normalmente NÃO está escrito no PDF (um material de
# "Lógica de Programação" pode começar direto em "Fundamentos da Lógica"), por
# isso ele é informado aqui. Deixe "" para o sistema tentar deduzir do próprio
# material (metadado do PDF, primeiro título ou nome do arquivo).
NOME_DA_DISCIPLINA = "Lógica de Programação"


def localizar_pdf_base() -> str:
    """
    Localiza o PDF do material a ser adaptado. Prioriza 'disciplina.pdf'; se não
    existir, aceita qualquer PDF único na raiz do projeto (permitindo que o
    usuário apenas solte o arquivo na pasta, com qualquer nome).
    Retorna "" se não houver um PDF claramente identificável.
    """
    caminho_padrao = os.path.join(BASE_DIR, "disciplina.pdf")
    if os.path.exists(caminho_padrao):
        return caminho_padrao

    pdfs = sorted(
        os.path.join(BASE_DIR, nome)
        for nome in os.listdir(BASE_DIR)
        if nome.lower().endswith(".pdf")
    )

    if len(pdfs) == 1:
        return pdfs[0]

    if len(pdfs) > 1:
        print("\nForam encontrados vários PDFs na pasta do projeto:")
        for caminho in pdfs:
            print(f"   - {os.path.basename(caminho)}")
        print("\nRenomeie o material desejado para 'disciplina.pdf' "
              "(ou deixe apenas um PDF na pasta) e execute novamente.")

    return ""


if __name__ == "__main__":

    print("\n" + "="*60)
    print("   SISTEMA DE PERSONALIZAÇÃO DE MATERIAIS DIDÁTICOS")
    print("="*60)

    CAMINHO_PDF = localizar_pdf_base()
    if not CAMINHO_PDF:
        if not any(n.lower().endswith(".pdf") for n in os.listdir(BASE_DIR)):
            print("\nNENHUM PDF ENCONTRADO NA PASTA DO PROJETO!")
            print("Adicione o material da disciplina em PDF (de preferência como 'disciplina.pdf').")
        raise SystemExit(0)

    print(f"\nPDF base detectado: {os.path.basename(CAMINHO_PDF)}")

    # Etapa 1 - Questionário
    respostas = aplicar_questionario()
    dimensoes = mapear_dimensoes(respostas)
    exibir_resultado(dimensoes)

    # Etapa 2 - Leitura do PDF e extração do conteúdo para MD (via Python)
    print("\n" + "="*60)
    print("   ETAPA 2/4: LEITURA DO PDF")
    print("="*60)
    caminho_md = converter_pdf_para_md(CAMINHO_PDF)

    # Etapa 2.1 - Todo o conteúdo do PDF como um único assunto (a escolha de
    # assunto pelo aluno fica para a v2; ver modulos/llm/assuntos_llm.py).
    print("\nCarregando todo o conteúdo da disciplina (arquivo único)...")
    with open(caminho_md, "r", encoding="utf-8") as arquivo:
        texto_assunto = arquivo.read()

    # Validação: PDFs só de imagem (sem OCR possível), protegidos ou corrompidos
    # geram pouco ou nenhum texto — adaptar isso produziria um material vazio.
    if len(texto_assunto.strip()) < MIN_CARACTERES_UTEIS:
        print("\n" + "="*60)
        print("   ERRO: NÃO FOI POSSÍVEL EXTRAIR TEXTO DO PDF")
        print("="*60)
        print(f"\nForam extraídos apenas {len(texto_assunto.strip())} caracteres de "
              f"'{os.path.basename(CAMINHO_PDF)}' — insuficiente para adaptar.")
        print("\nCausas comuns:")
        print("   - O PDF contém apenas imagens/digitalizações sem texto reconhecível")
        print("   - O PDF está protegido contra extração de conteúdo")
        print("   - O arquivo está corrompido")
        print("\nTente um PDF com texto selecionável, ou passe o arquivo por um OCR antes.\n")
        raise SystemExit(1)

    print(f"   Conteúdo extraído: {len(texto_assunto)} caracteres")

    # Título da capa: o nome configurado acima tem prioridade; sem ele, deduz
    # do próprio material.
    titulo_da_capa = NOME_DA_DISCIPLINA.strip() or identificar_disciplina(
        CAMINHO_PDF, texto_assunto
    )
    print(f"   Disciplina (título da capa): {titulo_da_capa}")

    # Recorte do material. O documento final precisa caber numa sessão de
    # avaliação com alunos; o corte é feito em fronteira de seção para o
    # material terminar num ponto coerente. Ajuste LIMITE_DO_RECORTE em
    # modulos/llm/rewrite.py (0 = adaptar o material completo).
    texto_assunto, foi_recortado = limitar_escopo(texto_assunto)
    if foi_recortado:
        print(f"   Recorte aplicado: {len(texto_assunto)} caracteres serão adaptados "
              f"(limite de {LIMITE_DO_RECORTE}, cortado em fim de seção).")

    total_blocos = len(dividir_em_blocos(texto_assunto))
    print(f"   Será adaptado em {total_blocos} bloco(s) — cada bloco é uma chamada à IA.")
    if total_blocos > 15:
        print(f"\n   AVISO: material extenso ({total_blocos} blocos). Isso pode levar bastante")
        print("   tempo e consumir boa parte da cota da sua API key.")

    # Etapa 3 - Adaptação do material com base no contexto do assunto e perfil
    print("\n" + "="*60)
    print("   ETAPA 3/4: ADAPTAÇÃO DO MATERIAL (pode levar alguns minutos)")
    print("="*60)
    avisos_de_fidelidade = []
    try:
        material_adaptado = adaptar_material(
            dimensoes=dimensoes,
            texto=texto_assunto,
            avisos_de_fidelidade=avisos_de_fidelidade,
        )
    except ErroAutenticacaoAPI as e:
        print("\n" + "="*60)
        print("   ERRO: NÃO FOI POSSÍVEL ADAPTAR O MATERIAL")
        print("="*60)
        print(f"\nO material não pôde ser adaptado devido ao seguinte erro:\n\n  {e}\n")
        raise SystemExit(1)

    # Se a cota/créditos se esgotaram em todos os provedores configurados durante
    # a adaptação, o(s) bloco(s) afetado(s) ficam marcados com este texto no lugar
    # do conteúdo adaptado — avisa claramente o usuário em vez de só reportar sucesso.
    adaptacao_incompleta = MARCADOR_DE_FALHA in material_adaptado
    if adaptacao_incompleta:
        print("\n" + "="*60)
        print("   ⚠ ATENÇÃO: A ADAPTAÇÃO FICOU INCOMPLETA")
        print("="*60)
        print("\nUm ou mais blocos do material NÃO puderam ser adaptados — provavelmente por "
              "cota/créditos esgotados na API configurada no .env. A página gerada a seguir "
              "pode conter trechos não adaptados ou mensagens de erro no lugar do conteúdo. "
              "Revise o material e verifique sua cota/créditos antes de usá-lo.\n")

    # Perda de dados do professor (tabela omitida, notação lida de forma
    # inventada): o material não pode ir para o aluno sem revisão.
    fidelidade_comprometida = bool(avisos_de_fidelidade)
    if fidelidade_comprometida:
        print("\n" + "="*60)
        print("   ⚠ ATENÇÃO: POSSÍVEL PERDA DE FIDELIDADE AO MATERIAL DO PROFESSOR")
        print("="*60 + "\n")
        for aviso in avisos_de_fidelidade:
            print(f"   - {aviso}")
        print("\nO material será salvo, mas NÃO deve ser usado na avaliação com alunos "
              "sem revisão ou nova geração.\n")

    # Etapa 3.1 - Limpeza de segurança: LaTeX residual vira Unicode
    print("\nExecutando limpeza de segurança (LaTeX -> Unicode)...")
    material_adaptado = processar_markdown(material_adaptado)

    # Etapa 3.2 - Sugestões de imagem (dimensão Entrada). O sistema não gera
    # imagens: no perfil Visual a sugestão vira um prompt para o aluno gerar a
    # figura em outra IA; no Verbal, qualquer sugestão que escapou é removida.
    if dimensoes["entrada"] == "Visual":
        print("\nFormatando sugestões de imagem para perfil visual...")
        material_adaptado = processar_imagens(material_adaptado)
    else:
        material_adaptado, removidas = remover_sugestoes_de_imagem(material_adaptado)
        if removidas:
            print(f"\n{removidas} sugestão(ões) de imagem removida(s): o perfil Verbal não recebe figuras.")

    # Etapa 3.3 - Blocos de atividade da dimensão Processamento
    # ([TENTE_AGORA] para Ativo, [PARE_E_REFLITA] para Reflexivo) viram blocos
    # com classe CSS própria; os do polo oposto são removidos.
    material_adaptado, atividades = processar_blocos_de_atividade(
        material_adaptado, dimensoes["processamento"]
    )
    print(f"\nBlocos '{atividades['rotulo']}' (perfil {atividades['perfil']}): "
          f"{atividades['gerados']} gerado(s) — mínimo esperado: {atividades['minimo']}.")
    if atividades["removidos_do_polo_oposto"]:
        print(f"   {atividades['removidos_do_polo_oposto']} bloco(s) do polo oposto "
              "removido(s) para não contaminar o perfil.")
    processamento_incompleto = not atividades["ok"]
    if processamento_incompleto:
        print("\n" + "="*60)
        print("   ⚠ ATENÇÃO: ADAPTAÇÃO DO PROCESSAMENTO ABAIXO DO MÍNIMO")
        print("="*60)
        print(f"\nO perfil {atividades['perfil']} exige ao menos {atividades['minimo']} blocos "
              f"'{atividades['rotulo']}', mas a IA gerou {atividades['gerados']}. O material será "
              "salvo, mas NÃO deve ser usado na avaliação com alunos sem antes ser gerado de novo.\n")

    # Etapa 4 - Gerar a página HTML final (o aluno imprime em PDF pelo navegador)
    print("\n" + "="*60)
    print("   ETAPA 4/4: GERAÇÃO DA PÁGINA HTML FINAL")
    print("="*60)
    caminho_html = gerar_html(
        material_adaptado=material_adaptado,
        assunto=titulo_da_capa,
        pasta_saida=PASTA_DE_SAIDA,
    )

    print("\n" + "="*60)
    if adaptacao_incompleta or processamento_incompleto or fidelidade_comprometida:
        print("   MATERIAL GERADO, MAS COM ADAPTAÇÃO INCOMPLETA (ver aviso acima)")
    else:
        print("   MATERIAL PERSONALIZADO GERADO COM SUCESSO!")
    print("="*60)
    print(f"\n  Arquivo salvo em: {caminho_html}")
    print("\n  Abra o arquivo no navegador e use Ctrl+P (ou ⌘+P no Mac)")
    print("  escolhendo 'Salvar como PDF' para gerar sua versão em PDF.\n")
    print("="*60)

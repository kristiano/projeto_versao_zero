# gemini_config.py
# Acesso ao Gemini pelo SDK oficial atual (google-genai), com nova tentativa
# em erros temporários e fallback automático entre modelos.
#
# O SDK anterior (google-generativeai) foi descontinuado pela Google; a
# migração manteve a mesma interface (criar_modelo / SmartModel.generate_content
# e as duas exceções), então rewrite.py e assuntos_llm.py não mudaram de forma.

import os
import re
import time
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

from modulos.utils.progresso import acompanhar_progresso

# .env na raiz do projeto, independentemente da pasta de onde o programa é rodado.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")

# Tempo máximo que uma única chamada pode ficar aguardando resposta antes de
# ser abortada (vira erro temporário e entra no retry/fallback abaixo).
TIMEOUT_SEGUNDOS = 90

# Modelos em ordem de preferência. Os três constam em client.models.list()
# para a chave do projeto (conferido em 05/12/2026).
MODELOS_EM_ORDEM_DE_PREFERENCIA = [
    "gemini-2.5-flash",
    "gemini-3.8-flash",
    "gemini-3.1-flash-lite",
]

# Novas tentativas no MESMO modelo para erros temporários, antes do fallback.
TENTATIVAS_EXTRAS_POR_MODELO = 2
ESPERA_BASE_SEGUNDOS = 10

# Códigos HTTP temporários: cota/limite de taxa (429), erro interno (500),
# modelo sobrecarregado (503) e timeout do servidor (504).
_CODIGOS_TEMPORARIOS = {429, 500, 503, 504}

# Conteúdo acadêmico (ex.: história, saúde, direito) às vezes dispara os
# filtros padrão; o material é do professor, então os filtros ficam abertos.
_CONFIGURACOES_DE_SEGURANCA = [
    types.SafetySetting(category=categoria, threshold="BLOCK_NONE")
    for categoria in (
        "HARM_CATEGORY_HARASSMENT",
        "HARM_CATEGORY_HATE_SPEECH",
        "HARM_CATEGORY_SEXUALLY_EXPLICIT",
        "HARM_CATEGORY_DANGEROUS_CONTENT",
    )
]


class QuotaExceededError(Exception):
    """Todos os modelos da lista falharam (cota, sobrecarga ou erro persistente)."""


class ErroAutenticacaoAPI(Exception):
    """A GEMINI_API_KEY é inválida, expirada ou sem permissão."""


_PADRAO_ERRO_API_KEY = re.compile(
    r"api[_ -]?key|unauthenticated|permission[_ -]?denied", re.IGNORECASE
)


def _e_erro_de_api_key(e: Exception) -> bool:
    """
    Erro da chave (inválida, revogada, sem permissão) — trocar de modelo não
    resolve, porque a mesma chave é usada em todos. A API devolve chave
    inválida como 400 com 'API key not valid', por isso o texto também conta.
    """
    if isinstance(e, errors.APIError) and e.code in (401, 403):
        return True
    return bool(_PADRAO_ERRO_API_KEY.search(str(e)))


def _e_erro_de_rede(e: Exception) -> bool:
    """
    Timeout ou falha de conexão. Reconhecido pela hierarquia de classes, e não
    por import, porque o SDK troca de biblioteca HTTP entre versões (httpx na
    1.x, httpx2 na 3.x) e as duas chamam a classe-base de TransportError.
    """
    if isinstance(e, (TimeoutError, ConnectionError)):
        return True
    return any(
        classe.__name__ == "TransportError" and classe.__module__.split(".")[0] in ("httpx", "httpx2")
        for classe in type(e).__mro__
    )


def _e_erro_temporario(e: Exception) -> bool:
    if isinstance(e, errors.APIError):
        return e.code in _CODIGOS_TEMPORARIOS
    return _e_erro_de_rede(e)


def texto_da_resposta(resposta) -> Optional[str]:
    """Texto final da resposta (sem as partes de raciocínio), ou None se vazia/bloqueada."""
    texto = resposta.text if resposta is not None else None
    return texto if texto and texto.strip() else None


def motivo_da_resposta_vazia(resposta) -> str:
    """Motivo legível de uma resposta sem texto (bloqueio do prompt ou finish_reason)."""
    if resposta is None:
        return "sem resposta"
    feedback = getattr(resposta, "prompt_feedback", None)
    if feedback is not None and feedback.block_reason:
        return f"prompt bloqueado ({feedback.block_reason})"
    if resposta.candidates:
        return f"finish_reason={resposta.candidates[0].finish_reason}"
    return "nenhum candidato devolvido"


class SmartModel:
    """
    Chama o Gemini com fallback automático entre modelos: erro temporário
    (cota, sobrecarga, timeout) tenta de novo no mesmo modelo com espera
    crescente e, se persistir, passa ao próximo modelo da lista.
    """

    def __init__(self, cliente: genai.Client, model_names: List[str],
                 system_instruction: Optional[str] = None):
        self.cliente = cliente
        self.model_names = model_names
        self.current_model_index = 0
        self._modelos_informados = set()
        self.config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            safety_settings=_CONFIGURACOES_DE_SEGURANCA,
            http_options=types.HttpOptions(timeout=TIMEOUT_SEGUNDOS * 1000),  # em ms
        )
        print(f"[SmartModel] Ativando modelo: {self.modelo_atual}")

    @property
    def modelo_atual(self) -> str:
        return self.model_names[self.current_model_index]

    def _chamar(self, conteudo):
        with acompanhar_progresso(f"Aguardando resposta do Gemini ({self.modelo_atual})"):
            resposta = self.cliente.models.generate_content(
                model=self.modelo_atual, contents=conteudo, config=self.config
            )
        self._registrar_modelo_efetivo(resposta)
        return resposta

    def _registrar_modelo_efetivo(self, resposta):
        """
        A API pode atender um nome de modelo com outro modelo (redirecionamento
        do lado do Google; visto em 05/12/2026: 'gemini-2.5-flash' respondido
        por 'gemini-3.5-flash-lite'). Para a pesquisa, o modelo que conta é o
        que de fato gerou o texto, então ele é informado uma vez por modelo.
        """
        efetivo = getattr(resposta, "model_version", None)
        chave = (self.modelo_atual, efetivo)
        if efetivo and chave not in self._modelos_informados:
            self._modelos_informados.add(chave)
            if efetivo != self.modelo_atual:
                print(f"[SmartModel] Atenção: '{self.modelo_atual}' foi atendido pelo modelo '{efetivo}'.")

    def generate_content(self, conteudo):
        # Uma chamada anterior pode já ter esgotado a lista: sem esta guarda o
        # laço abaixo não rodaria e a função devolveria None em silêncio.
        if self.current_model_index >= len(self.model_names):
            raise QuotaExceededError(
                "Todos os modelos já falharam ou atingiram o limite de cota nesta execução. "
                "Verifique sua chave de API ou tente novamente mais tarde."
            )

        while self.current_model_index < len(self.model_names):
            for tentativa in range(TENTATIVAS_EXTRAS_POR_MODELO + 1):
                try:
                    return self._chamar(conteudo)
                except Exception as e:
                    if _e_erro_de_api_key(e):
                        raise ErroAutenticacaoAPI(
                            "Falha de autenticação com a API do Gemini. Verifique se a "
                            "GEMINI_API_KEY no arquivo .env é válida e está ativa. "
                            f"Erro original: {e}"
                        ) from e
                    if not _e_erro_temporario(e):
                        print(f"\n[!] Erro no modelo {self.modelo_atual}: {e}")
                        break  # erro permanente neste modelo (ex.: 404): próximo
                    if tentativa < TENTATIVAS_EXTRAS_POR_MODELO:
                        espera = (tentativa + 1) * ESPERA_BASE_SEGUNDOS
                        print(f"\n[!] Erro temporário ({_resumo_do_erro(e)}) no modelo "
                              f"{self.modelo_atual}. Aguardando {espera}s "
                              f"(tentativa {tentativa + 1}/{TENTATIVAS_EXTRAS_POR_MODELO})...")
                        time.sleep(espera)
                    else:
                        print(f"\n[!] Erro persistente no modelo {self.modelo_atual}.")

            self.current_model_index += 1
            if self.current_model_index < len(self.model_names):
                print(f"[SmartModel] Fallback para o modelo: {self.modelo_atual}")

        raise QuotaExceededError(
            "Todos os modelos falharam ou atingiram o limite de cota. "
            "Verifique sua chave de API ou tente novamente mais tarde."
        )


def _resumo_do_erro(e: Exception) -> str:
    if isinstance(e, errors.APIError):
        return f"HTTP {e.code} {e.status or ''}".strip()
    return type(e).__name__


def get_api_key() -> str:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise ErroAutenticacaoAPI("GEMINI_API_KEY não encontrada no arquivo .env.")
    return api_key


def criar_modelo(system_instruction: Optional[str] = None) -> SmartModel:
    """Cria o cliente do Gemini e o modelo com fallback automático."""
    cliente = genai.Client(api_key=get_api_key())
    return SmartModel(cliente, list(MODELOS_EM_ORDEM_DE_PREFERENCIA), system_instruction)

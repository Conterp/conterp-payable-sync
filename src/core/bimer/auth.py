# src/core/auth.py
"""
Autenticação Bimer (Alterdata).
Variáveis usadas: ALTERDATA_BASE_URL, ALTERDATA_USER, ALTERDATA_PASS, BIMER_TIMEOUT_S.
"""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from typing import Tuple, Set

from src.config.settings import (
    ALTERDATA_USER, ALTERDATA_PASS, ALTERDATA_BASE_URL,
    BIMER_TIMEOUT_S, get_retry_config
)

def _build_retry_for(methods: Set[str]) -> Retry:
    max_retries, backoff = get_retry_config()
    return Retry(
        total=max_retries,
        connect=max_retries,
        read=max_retries,
        status=max_retries,
        backoff_factor=backoff,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=methods,              # ex.: {"POST"} ou {"GET"}
        respect_retry_after_header=True,
        raise_on_status=False,
    )

def _build_session(methods: Set[str]) -> requests.Session:
    retry_strategy = _build_retry_for(methods)
    adapter = HTTPAdapter(max_retries=retry_strategy)

    http_session = requests.Session()
    http_session.mount("https://", adapter)
    http_session.mount("http://", adapter)
    return http_session

def get_bimer_token() -> str:
    """
    Faz login na API da Alterdata (Bimer) e retorna o access_token.
    Usa retry/backoff e timeout baseados no .env.
    """
    if not (ALTERDATA_BASE_URL and ALTERDATA_USER and ALTERDATA_PASS):
        raise RuntimeError("Config Bimer ausente: verifique ALTERDATA_BASE_URL/USER/PASS no .env")

    login_url = f"{ALTERDATA_BASE_URL.rstrip('/')}/auth/token"
    credentials = {"username": ALTERDATA_USER, "password": ALTERDATA_PASS}

    http_session = _build_session({"POST"})
    timeout: Tuple[int, int] = (BIMER_TIMEOUT_S, BIMER_TIMEOUT_S)

    try:
        response = http_session.post(login_url, data=credentials, timeout=timeout)
        if response.status_code != 200:
            body_snippet = (response.text or "")[:300]
            raise ConnectionError(f"HTTP {response.status_code} no login Bimer. Corpo: {body_snippet}")
    except requests.exceptions.RequestException as exc:
        raise ConnectionError(f"Erro de rede ao autenticar no Bimer: {exc}")

    try:
        response_json = response.json()
    except ValueError:
        raise ValueError("Resposta inválida da API (não é JSON).")

    access_token = response_json.get("accessToken")
    if not access_token:
        raise ValueError("Token não encontrado na resposta da API.")

    print("🔓 Login na Alterdata efetuado com sucesso!")
    return access_token

def build_bimer_session(access_token: str) -> requests.Session:
    """
    Retorna uma requests.Session com Authorization Bearer e retry para GETs.
    Use esta sessão nas consultas subsequentes.
    """
    if not access_token:
        raise ValueError("access_token vazio.")
    http_session = _build_session({"GET"})
    http_session.headers.update({"Authorization": f"Bearer {access_token}"})
    return http_session

if __name__ == "__main__":
     # Teste rápido (opcional)
    token = get_bimer_token()
    print(f"Token obtido (parcial): {token[:20]}...")

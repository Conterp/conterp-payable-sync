from __future__ import annotations

from typing import Dict
import json
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.core.bimer.auth import get_bimer_token
from src.config.settings import ALTERDATA_BASE_URL, BIMER_TIMEOUT_S

COST_CENTERS_URL = f"{ALTERDATA_BASE_URL.rstrip('/')}/api/centros-de-custo"


def _build_session_with_retry(bearer_token: str) -> requests.Session:
    retry_strategy = Retry(
        total=5,
        backoff_factor=1,                         # 1s, 2s, 4s, 8s, ...
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods={"GET"},
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry_strategy)

    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"Authorization": f"Bearer {bearer_token}"})
    return session


def fetch_cost_centers() -> Dict[str, str]:
    """
    Busca todos os Centros de Custo na API da Alterdata e retorna um dicionário {id: nome}.
    """
    bearer_token = get_bimer_token()
    session = _build_session_with_retry(bearer_token)

    response = session.get(COST_CENTERS_URL, timeout=(BIMER_TIMEOUT_S, BIMER_TIMEOUT_S))
    response.raise_for_status()

    payload = response.json()
    # A API pode devolver direto uma lista ou um objeto com "ListaObjetos"
    lista = payload.get("ListaObjetos", payload) or []

    centers_map: Dict[str, str] = {}
    for cc in lista:
        ident = cc.get("Identificador")
        nome = cc.get("Nome", "")
        if ident is not None:
            centers_map[str(ident)] = str(nome)

    print(f"🏢 Total Centros de Custo: {len(centers_map)}")
    return centers_map


if __name__ == "__main__":
    centers = fetch_cost_centers()
    print(json.dumps(centers, indent=2, ensure_ascii=False))

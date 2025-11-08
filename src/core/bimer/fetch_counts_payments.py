from __future__ import annotations

from typing import Dict, Tuple
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.core.bimer.auth import get_bimer_token
from src.config.settings import ALTERDATA_BASE_URL, BIMER_TIMEOUT_S

TITULOS_URL = f"{ALTERDATA_BASE_URL.rstrip('/')}/api/titulosAPagar"


def _build_session_with_retry(token: str) -> requests.Session:
    retry = Retry(
        total=5,
        backoff_factor=1,                         # 1s, 2s, 4s, 8s, ...
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods={"GET"},                  # só GET aqui
        respect_retry_after_header=True,
        raise_on_status=False,                    # deixamos o raise para depois
    )
    adapter = HTTPAdapter(max_retries=retry)

    s = requests.Session()
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    s.headers.update({"Authorization": f"Bearer {token}"})
    return s


def fetch_counts_payments(params_dates: Dict[str, str]) -> Tuple[int, int]:
    """
    Consulta APENAS a primeira página de /api/titulosAPagar e retorna:
      (total_paginas, total_pagamentos)
    """
    token = get_bimer_token()
    session = _build_session_with_retry(token)

    params = dict(params_dates)
    params["pagina"] = "1"  # garante primeira página

    resp = session.get(TITULOS_URL, params=params, timeout=(BIMER_TIMEOUT_S, BIMER_TIMEOUT_S))
    resp.raise_for_status()  # se os retries esgotarem e ainda vier 4xx/5xx, levanta aqui
    data = resp.json()

    pag = data.get("Paginacao") or {}
    total_paginas = int(pag.get("TotalPagina", 1))
    total_pagamentos = int(pag.get("Total", 0))
    return total_paginas, total_pagamentos


if __name__ == "__main__":
    # Execução direta: python -m src.core.bimer.fetch_counts_payments
    from src.utils.bimer_params_dates import build_params

    params = build_params()  # já contém datas e "limite"
    total_paginas, total_pagamentos = fetch_counts_payments(params)

    print(f'📃Total de Páginas: {total_paginas}')
    print(f'📃Total de Pagamentos: {total_pagamentos}')

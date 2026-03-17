from __future__ import annotations

import json

from typing import Dict, List, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from math import ceil
from datetime import datetime
import requests
import pandas as pd
from tqdm import tqdm
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.core.bimer.auth import get_bimer_token
from src.config.settings import ALTERDATA_BASE_URL, BIMER_TIMEOUT_S

TITULOS_URL = f"{ALTERDATA_BASE_URL.rstrip('/')}/api/titulosAPagar"
BIMER_PAYABLES_COLUMNS = [
    "ID",
    "DataBaixa",
    "DataExclusao",
    "DataReferencia",
    "DataVencimento",
    "ValorBruto",
    "ValorMulta",
    "ValorJuros",
    "ValorLiquido",
]


class BimerAPIError(RuntimeError):
    """Erro de consulta à API do Bimer."""


# --------------------------
# Sessão HTTP com Retry
# --------------------------
def _build_session_with_retry(bearer_token: str) -> requests.Session:
    retry_strategy = Retry(
        total=5,
        connect=5,
        read=5,
        status=5,
        backoff_factor=1.5,                       # 1.5s, 3s, 4.5s, ...
        status_forcelist=[429, 500, 502, 503, 504, 524],
        allowed_methods={"GET"},
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=50, pool_maxsize=50)

    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"Authorization": f"Bearer {bearer_token}"})
    return session


# --------------------------
# Helpers de transformação
# --------------------------
def _to_date_str(value):
    """Converte para 'YYYY-MM-DD'; preserva None/''; mantém '0001-...' como está."""
    if value is None or value == "":
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
        except Exception:
            if "T" in value and len(value.split("T")[0]) == 10:
                return value.split("T")[0]
            if len(value) >= 10 and value[4] == "-" and value[7] == "-":
                return value[:10]
    return str(value)


def _nested_val(obj, *keys, default=0.0):
    cur = obj
    for key in keys:
        if not isinstance(cur, dict):
            return default
        cur = cur.get(key)
    return cur if cur is not None else default


def _safe_float(value) -> float:
    try:
        return round(float(value or 0), 2)
    except Exception:
        return 0.0


def _numeric_part(desmembramento: dict | None) -> float:
    try:
        return round(float((desmembramento or {}).get("Valor") or 0), 2)
    except Exception:
        return 0.0


def _resolve_pis_cofins_csll_total(obj: dict) -> float:
    """
    Resolve o total de PIS/COFINS/CSLL sem duplicidade:
    - se o consolidado vier preenchido (> 0), usa ele;
    - senão soma PIS + COFINS + CSLL separados.
    """
    consolidado = _numeric_part(obj.get("DesmembramentoPisCofinsCsll"))
    if consolidado > 0:
        return consolidado

    pis = _numeric_part(obj.get("DesmembramentoPIS"))
    cofins = _numeric_part(obj.get("DesmembramentoCOFINS"))
    csll = _numeric_part(obj.get("DesmembramentoCSLL"))
    return round(pis + cofins + csll, 2)


def _extract_rows(items: List[dict]) -> List[dict]:
    rows: List[dict] = []

    for it in (items or []):
        valor_bruto = _safe_float(it.get("Valor"))
        valor_multa = _numeric_part(it.get("DesmembramentoMulta"))
        valor_juros = _numeric_part(it.get("DesmembramentoJuros"))

        desconto = _numeric_part(it.get("DesmembramentoDesconto"))
        pis_cofins_csll = _resolve_pis_cofins_csll_total(it)
        irrf = _numeric_part(it.get("DesmembramentoIRRF"))
        inss = _numeric_part(it.get("DesmembramentoINSS"))
        iss = _numeric_part(it.get("DesmembramentoISS"))
        outros = _numeric_part(it.get("DesmembramentoOutros"))

        valor_liquido = round(
            valor_bruto
            + valor_multa
            + valor_juros
            - desconto
            - pis_cofins_csll
            - irrf
            - inss
            - iss
            - outros,
            2,
        )

        rows.append({
            "ID": it.get("Identificador"),
            "DataBaixa": _to_date_str(it.get("DataBaixa")),
            "DataExclusao": _to_date_str(it.get("DataExclusao")),
            "DataReferencia": _to_date_str(it.get("DataReferencia")),
            "DataVencimento": _to_date_str(it.get("DataVencimento")),
            "ValorBruto": valor_bruto,
            "ValorMulta": valor_multa,
            "ValorJuros": valor_juros,
            "ValorLiquido": valor_liquido,
        })

    return rows


# --------------------------
# Funções de fetch
# --------------------------
def _fetch_page(
    session: requests.Session,
    params_base: Dict[str, str],
    page_number: int,
) -> Tuple[List[dict], Dict]:
    """Baixa 1 página e retorna (linhas_extraidas, paginacao_dict)."""
    params = dict(params_base)
    params["pagina"] = str(page_number)

    response = session.get(
        TITULOS_URL,
        params=params,
        timeout=(BIMER_TIMEOUT_S, BIMER_TIMEOUT_S),
    )

    # Alguns 400 vêm da API (ex.: “hidratar IPessoa”); tratamos como página vazia
    if response.status_code == 400:
        snippet = (response.text or "")[:160]
        print(f"⚠️ HTTP 400 na página {page_number}: {snippet}")
        return [], {}

    if response.status_code != 200:
        raise BimerAPIError(f"HTTP {response.status_code} pág {page_number}: {(response.text or '')[:200]}")

    payload = response.json()
    return _extract_rows(payload.get("ListaObjetos")), (payload.get("Paginacao") or {})


def fetch_payables(
    params_dates: Dict[str, str],
    fetch_all: bool = True,
    max_workers: int = 8,
    batch_size: int = 200,
) -> Tuple[int, int, pd.DataFrame]:
    """
    Retorna (total_paginas, total_registros, df_baixas).

    - fetch_all=False: baixa só a 1ª página (rápido)
    - fetch_all=True : pagina tudo em lotes paralelos (com tqdm) e monta o DF completo
    """
    bearer_token = get_bimer_token()
    session = _build_session_with_retry(bearer_token)

    # 1) Primeira página — descobrir paginação e já coletar linhas
    first_rows, pagination = _fetch_page(session, params_dates, 1)
    total_paginas   = int(pagination.get("TotalPagina", 1))
    total_registros = int(pagination.get("Total", len(first_rows)))

    if not fetch_all or total_paginas <= 1:
        df_first = pd.DataFrame(first_rows, columns=BIMER_PAYABLES_COLUMNS)
        return total_paginas, total_registros, df_first

    # 2) Demais páginas (2..N) em lotes paralelos
    all_rows = list(first_rows)
    remaining_pages = list(range(2, total_paginas + 1))
    number_of_batches = ceil(len(remaining_pages) / batch_size)

    for batch_index in range(number_of_batches):
        chunk = remaining_pages[batch_index * batch_size : (batch_index + 1) * batch_size]
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {executor.submit(_fetch_page, session, params_dates, page): page for page in chunk}
            for completed in tqdm(
                as_completed(futures),
                total=len(futures),
                desc=f"Carregando lotes ({batch_index+1}/{number_of_batches})",
                unit="pág",
            ):
                page_number = futures[completed]
                try:
                    rows, _ = completed.result()
                    all_rows.extend(rows)
                except Exception as exc:
                    print(f"⚠️ Falha na página {page_number}: {exc}")

    df_all = pd.DataFrame(all_rows, columns=BIMER_PAYABLES_COLUMNS)
    return total_paginas, total_registros, df_all


# --------------------------
# Execução isolada (CLI)
# --------------------------
if __name__ == "__main__":
    from src.utils.bimer_params_dates import build_params

    request_params = build_params()  # usa exatamente seu limite/datas

    total_pages, total_items, df_baixas = fetch_payables(
        request_params,
        fetch_all=True,      # baixa tudo (como sua célula 5)
        max_workers=8,
        batch_size=200,
    )

    print(json.dumps(df_baixas.head(3).to_dict(orient="records"), indent=2, ensure_ascii=False, default=str))
    print(f"📃 Páginas: {total_pages} | 📄 Total de Pagamentos: {total_items}")
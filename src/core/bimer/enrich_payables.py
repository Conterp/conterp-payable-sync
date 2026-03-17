from __future__ import annotations

from typing import Iterable, Dict, List
import re
import json
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from tqdm import tqdm

from src.core.bimer.auth import get_bimer_token
from src.config.settings import ALTERDATA_BASE_URL, BIMER_TIMEOUT_S, get_retry_config

# Endpoint de detalhes do título a pagar
BIMER_TITULOS_URL = f"{ALTERDATA_BASE_URL.rstrip('/')}/api/titulosApagar"  # ajuste aqui se for 'titulosAPagar'

# Ordem final das colunas que o DF enriquecido deve ter
ORDERED_COLUMNS: List[str] = [
    "Numero af",
    "Dt. venc. Original",
    "Dt. venc. Programado",
    "Nome da pessoa",
    "Nome curto",
    "Nr. título",
    "Vl. título (atualizado)",
    "Vl. desconto desmembramento",
    "Vl. PIS x COFINS x CSLL",
    "Vl. IRRF",
    "Vl. INSS",
    "Vl. ISS",
    "Vl. multa desmembramento",
    "Vl. juros desmembramento",
    "Vl. líquido",
    "Dt. da Realização",
    "Status",
    "Status Payment",
    "Reprogramar",
    "Forma de pagamento",
    "Centro(s) de custo",
    "Dt. Reprogramado",
    "Obs",
    "ID",
]


def _build_retrying_get_session(access_token: str) -> requests.Session:
    """Sessão HTTP para GET com retry/backoff e pool maior (ideal pro paralelismo)."""
    max_retries, backoff_factor = get_retry_config()
    retry_strategy = Retry(
        total=max_retries,
        connect=max_retries,
        read=max_retries,
        status=max_retries,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504, 524],
        allowed_methods={"GET"},
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(
        max_retries=retry_strategy,
        pool_connections=50,
        pool_maxsize=50,
    )

    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"Authorization": f"Bearer {access_token}"})
    return session


def _to_date_str(value):
    if value is None or value == "":
        return value
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
        except Exception:
            # "2024-01-05T00:00:00" -> "2024-01-05"
            if "T" in value and len(value.split("T")[0]) == 10:
                return value.split("T")[0]
            # já vem "YYYY-MM-DD..."
            if len(value) >= 10 and value[4] == "-" and value[7] == "-":
                return value[:10]
    return str(value)


def _extract_af_or_rq_number(observacao: str) -> str:
    if not observacao:
        return "Sem AF"
    match_af = re.search(r"\bAF\s\d{6}\b", observacao, flags=re.IGNORECASE)
    match_rq = re.search(r"\bRQ\s\d{6}\b", observacao, flags=re.IGNORECASE)
    if match_af:
        return match_af.group(0).upper()
    if match_rq:
        return match_rq.group(0).upper()
    return "Sem AF"


def _cost_center_label(item_list: list, cc_map: Dict[str, str]) -> str:
    names: List[str] = []
    for item in (item_list or []):
        for cc in item.get("CentrosDeCusto", []) or []:
            cc_id = cc.get("IdentificadorCentroDeCusto")
            if cc_id and cc_id in cc_map:
                names.append(cc_map[cc_id])
    unique_names = sorted(set([n for n in names if n]))
    if len(unique_names) > 1:
        return "Diversos centros de custo"
    return unique_names[0] if unique_names else ""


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


def _safe_float(value) -> float:
    try:
        return round(float(value or 0), 2)
    except Exception:
        return 0.0


def _fetch_one_detail(
    session: requests.Session,
    titulo_id: str,
    cc_map: Dict[str, str],
) -> dict | None:
    """
    Busca os detalhes de 1 título no Bimer e monta o dicionário com as colunas
    que o DF enriquecido precisa ter.
    """
    detail_url = f"{BIMER_TITULOS_URL}/{titulo_id}"
    try:
        response = session.get(detail_url, timeout=(BIMER_TIMEOUT_S, BIMER_TIMEOUT_S))
    except requests.exceptions.RequestException as exc:
        print(f"⚠️ Erro de rede para ID {titulo_id}: {exc}")
        return None

    if response.status_code != 200:
        snippet = (response.text or "")[:200]
        print(f"⚠️ HTTP {response.status_code} para ID {titulo_id}: {snippet}")
        return None

    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        print(f"⚠️ JSON inválido para ID {titulo_id}: {exc}")
        return None

    objetos = data.get("ListaObjetos", []) or []
    if not objetos:
        return None

    obj = objetos[0]

    # ---------------------------
    # Campos básicos do Bimer
    # ---------------------------
    sent_to_name = obj.get("Descricao", "") or ""
    short_name = " ".join(sent_to_name.split()[:2]) if sent_to_name else ""

    # Datas Bimer -> strings ISO (YYYY-MM-DD)
    due_date = _to_date_str(obj.get("DataVencimento"))    # vencimento programado
    baixa_date = _to_date_str(obj.get("DataBaixa"))
    ref_date = _to_date_str(obj.get("DataReferencia"))    # data de referência

    forma_pagamento = (obj.get("FormaPagamento") or {}).get("Nome") or ""
    status_admin = ((obj.get("SituacaoAdministrativa") or {}).get("Nome") or "").strip()

    observacao = (obj.get("Observacao") or "").strip()
    numero_af = _extract_af_or_rq_number(observacao)

    centro_custo_final = _cost_center_label(obj.get("Itens") or [], cc_map)

    # ---------------------------
    # Valores / desmembramentos
    # ---------------------------
    valor_atualizado = _safe_float(obj.get("Valor"))

    desconto = _numeric_part(obj.get("DesmembramentoDesconto"))
    pis_cofins_csll = _resolve_pis_cofins_csll_total(obj)
    irrf = _numeric_part(obj.get("DesmembramentoIRRF"))
    inss = _numeric_part(obj.get("DesmembramentoINSS"))
    iss = _numeric_part(obj.get("DesmembramentoISS"))
    multa = _numeric_part(obj.get("DesmembramentoMulta"))
    juros = _numeric_part(obj.get("DesmembramentoJuros"))
    outros = _numeric_part(obj.get("DesmembramentoOutros"))

    valor_liquido = round(
        valor_atualizado
        + multa
        + juros
        - desconto
        - pis_cofins_csll
        - irrf
        - inss
        - iss
        - outros,
        2,
    )

    numero_titulo = obj.get("Numero") or ""
    payment_id = obj.get("Identificador") or ""

    # ---------------------------
    # Dicionário final (1 linha)
    # ---------------------------
    return {
        "Numero af":                    numero_af,
        "Dt. venc. Original":           ref_date or "",
        "Dt. venc. Programado":         due_date,
        "Nome da pessoa":               sent_to_name,
        "Nome curto":                   short_name,
        "Nr. título":                   numero_titulo,
        "Vl. título (atualizado)":      valor_atualizado,
        "Vl. desconto desmembramento":  desconto,
        "Vl. PIS x COFINS x CSLL":      pis_cofins_csll,
        "Vl. IRRF":                     irrf,
        "Vl. INSS":                     inss,
        "Vl. ISS":                      iss,
        "Vl. multa desmembramento":     multa,
        "Vl. juros desmembramento":     juros,
        "Vl. líquido":                  valor_liquido,
        "Dt. da Realização":            baixa_date or "",
        "Status":                       "",
        "Status Payment":               "",
        "Reprogramar":                  "",
        "Forma de pagamento":           forma_pagamento,
        "Centro(s) de custo":           centro_custo_final,
        "Dt. Reprogramado":             "",
        "Obs":                          status_admin,
        "ID":                           payment_id,
    }


def enrich_payables_details(
    new_bimer_ids: Iterable[str],
    cost_centers_map: Dict[str, str],
    max_workers: int = 8,
) -> pd.DataFrame:
    """
    Enriquece uma lista de IDs do Bimer com detalhes completos (titulosAPagar)
    e retorna um DataFrame com as colunas na ordem esperada em ORDERED_COLUMNS.
    """
    access_token = get_bimer_token()
    session = _build_retrying_get_session(access_token)

    unique_ids = [str(i).strip() for i in set(new_bimer_ids) if str(i).strip()]
    if not unique_ids:
        return pd.DataFrame(columns=ORDERED_COLUMNS)

    rows: List[dict] = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_by_id = {
            executor.submit(_fetch_one_detail, session, titulo_id, cost_centers_map): titulo_id
            for titulo_id in unique_ids
        }
        for future in tqdm(
            as_completed(future_by_id),
            total=len(future_by_id),
            desc="📥 Buscando detalhes (Bimer)",
            unit="título",
        ):
            titulo_id = future_by_id[future]
            try:
                row = future.result()
                if row:
                    rows.append(row)
            except Exception as exc:
                print(f"⚠️ Falha ao detalhar ID {titulo_id}: {exc}")

    df_details = pd.DataFrame(rows)

    # Garante que todas as colunas da ordem desejada existam
    for col in ORDERED_COLUMNS:
        if col not in df_details.columns:
            df_details[col] = ""
    df_details = df_details[ORDERED_COLUMNS].copy()

    # Normalização numérica
    numeric_cols = [
        "Vl. título (atualizado)",
        "Vl. desconto desmembramento",
        "Vl. PIS x COFINS x CSLL",
        "Vl. IRRF",
        "Vl. INSS",
        "Vl. ISS",
        "Vl. multa desmembramento",
        "Vl. juros desmembramento",
        "Vl. líquido",
    ]
    for col in numeric_cols:
        if col in df_details.columns:
            df_details[col] = pd.to_numeric(df_details[col], errors="coerce")

    return df_details


if __name__ == "__main__":
    # Exemplo rápido (substitua pelos seus dados reais):
    ids_exemplo = ["00A0001HLA", "00A0001CGJ"]
    mapa_cc_exemplo = {"CC001": "Financeiro", "CC002": "TI"}
    df = enrich_payables_details(ids_exemplo, mapa_cc_exemplo, max_workers=8)
    print(df.head())    
    print(json.dumps(
    df.to_dict(orient="records"),
    indent=2,
    ensure_ascii=False,
    default=str
))
    print(f"✅ Enriquecidos: {len(df)}")
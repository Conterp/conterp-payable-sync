from __future__ import annotations

import json
import time
from typing import Dict, Optional, List

import pandas as pd
import requests
from tqdm import tqdm
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from src.config.settings import (
    MONDAY_BASE_URL,
    MONDAY_API_TOKEN,
    BOARD_CONTAS_A_PAGAR,
    GROUPS_CONTAS_JSON,
    get_retry_config,
)


def _build_monday_session() -> requests.Session:
    max_retries, backoff = get_retry_config()
    retry_strategy = Retry(
        total=max_retries,
        connect=max_retries,
        read=max_retries,
        status=max_retries,
        backoff_factor=backoff,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods={"POST"},
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(
        max_retries=retry_strategy,
        pool_connections=20,
        pool_maxsize=20,
    )
    s = requests.Session()
    s.mount("https://", adapter)
    s.headers.update({
        "Authorization": MONDAY_API_TOKEN or "",
        "Content-Type": "application/json",
    })
    return s


# IDs exatos das colunas no board
COLUMN_ID_MAP: Dict[str, str] = {
    # texts
    "Nome da pessoa": "text_mkqxtfp5",
    "Nome curto": "text_mkqxk09s",
    "Nr. título": "text_mkqxeyf3",
    "Obs": "text_mksxeb57",
    "ID": "text_mkw4q0st",
    # dates (NÃO enviar 'Dt. da Realização')
    "Dt. venc. Original": "date_mkxstzk2",
    "Dt. venc. Programado": "date_mkqxvzeq",
    "Dt. Reprogramado": "date_mksyqn1m",
    # numbers
    "Vl. título (atualizado)": "numeric_mkqxy04g",
    "Vl. desconto desmembramento": "numeric_mkqx47w2",
    "Vl. PIS x COFINS x CSLL": "numeric_mkqxr7tj",
    "Vl. IRRF": "numeric_mkqxd7s3",
    "Vl. INSS": "numeric_mkqx7x34",
    "Vl. ISS": "numeric_mkqx4txf",
    "Vl. multa desmembramento": "numeric_mkqxwng6",
    "Vl. juros desmembramento": "numeric_mkqxsj4r",
    "Vl. líquido": "numeric_mkqx21eq",
    # dropdowns
    "Forma de pagamento": "dropdown_mkqycyh1",
    "Centro(s) de custo": "dropdown_mkqyspwy",
    # name é enviado via item_name
}


def _is_blank(v) -> bool:
    if v is None:
        return True
    s = str(v).strip()
    return s == "" or s.lower() in {"nan", "nat", "none"}


def _date_value(v):
    if _is_blank(v):
        return None
    # Monday espera {"date": "YYYY-MM-DD"}
    return {"date": str(v)[:10]}


def _number_value(v):
    if _is_blank(v):
        return None
    if isinstance(v, (int, float)) and pd.notna(v):
        return float(v)
    s = str(v).strip()
    try:
        # Trata casos tipo '1.234,56' ou '1234,56'
        if "," in s and s.count(",") == 1 and s.count(".") > 1:
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", ".")
        return float(s)
    except Exception:
        return None


def _dropdown_value(v):
    if _is_blank(v):
        return None
    return {"labels": [str(v).strip()]}


def _text_value(v):
    if _is_blank(v):
        return None
    return str(v)


_CREATE_ITEM_MUTATION = """
mutation ($board_id: ID!, $group_id: String!, $item_name: String!, $column_values: JSON!) {
  create_item(board_id: $board_id, group_id: $group_id, item_name: $item_name, column_values: $column_values) {
    id
  }
}
"""


def _create_item_request(
    session: requests.Session,
    board_id,
    group_id: str,
    item_name: str,
    column_values: Dict,
    timeout: int = 30,
) -> str:
    variables = {
        "board_id": str(board_id),
        "group_id": group_id,
        "item_name": item_name,
        "column_values": json.dumps(column_values, ensure_ascii=False),
    }
    payload = {"query": _CREATE_ITEM_MUTATION, "variables": variables}
    resp = session.post(MONDAY_BASE_URL, data=json.dumps(payload), timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    if "errors" in data:
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return str(data["data"]["create_item"]["id"])


def _build_column_values_from_record(rec: Dict) -> Dict[str, object]:
    """
    Monta o dict column_values a partir de um registro do DataFrame
    (linha do df_enriquecido).

    Regras importantes:
    - "Dt. venc. Original":
        usa, na ordem:
          rec["Dt. venc. Original"]  (se existir)
          rec["DataReferencia"]
          rec["Data Referencia"]
          rec["Data Referência"]
          rec["Data Refer\u00eancia"]
          rec["Data_Referencia"]
    - "Dt. venc. Programado":
        usa, na ordem:
          rec["Dt. venc. Programado"]
          rec["DataVencimento"]
          rec["Data Vencimento"]
          rec["Dt. de Vencimento"]
          rec["Vencimento"]
    - "Dt. Reprogramado": usa o campo com exatamente esse nome, se existir.
    """
    cv: Dict[str, object] = {}

    # --------------------
    # Textos
    # --------------------
    for col in ["Nome da pessoa", "Nome curto", "Nr. título", "Obs", "ID"]:
        col_id = COLUMN_ID_MAP.get(col)
        if not col_id:
            continue
        val = _text_value(rec.get(col))
        if val is not None:
            cv[col_id] = val

    # --------------------
    # Datas (sem "Dt. da Realização")
    # --------------------
    # 1) Dt. venc. Original
    col_id_orig = COLUMN_ID_MAP.get("Dt. venc. Original")
    if col_id_orig:
        raw_orig = None
        for key in [
            "Dt. venc. Original",
            "DataReferencia",
            "Data Referencia",
            "Data Referência",
            "Data Refer\u00eancia",
            "Data_Referencia",
        ]:
            if key in rec and not _is_blank(rec.get(key)):
                raw_orig = rec.get(key)
                break
        val_orig = _date_value(raw_orig)
        if val_orig:
            cv[col_id_orig] = val_orig

    # 2) Dt. venc. Programado
    col_id_prog = COLUMN_ID_MAP.get("Dt. venc. Programado")
    if col_id_prog:
        raw_prog = None
        for key in [
            "Dt. venc. Programado",
            "DataVencimento",
            "Data Vencimento",
            "Dt. de Vencimento",
            "Vencimento",
        ]:
            if key in rec and not _is_blank(rec.get(key)):
                raw_prog = rec.get(key)
                break
        val_prog = _date_value(raw_prog)
        if val_prog:
            cv[col_id_prog] = val_prog

    # 3) Dt. Reprogramado (sem fallback, mesma regra de antes)
    col_id_reprog = COLUMN_ID_MAP.get("Dt. Reprogramado")
    if col_id_reprog:
        raw_reprog = rec.get("Dt. Reprogramado")
        val_reprog = _date_value(raw_reprog)
        if val_reprog:
            cv[col_id_reprog] = val_reprog

    # --------------------
    # Números
    # --------------------
    for col in [
        "Vl. título (atualizado)",
        "Vl. desconto desmembramento",
        "Vl. PIS x COFINS x CSLL",
        "Vl. IRRF",
        "Vl. INSS",
        "Vl. ISS",
        "Vl. multa desmembramento",
        "Vl. juros desmembramento",
        "Vl. líquido",
    ]:
        col_id = COLUMN_ID_MAP.get(col)
        if not col_id:
            continue
        val = _number_value(rec.get(col))
        if val is not None:
            cv[col_id] = val

    # --------------------
    # Dropdowns
    # --------------------
    for col in ["Forma de pagamento", "Centro(s) de custo"]:
        col_id = COLUMN_ID_MAP.get(col)
        if not col_id:
            continue
        val = _dropdown_value(rec.get(col))
        if val:
            cv[col_id] = val

    return cv


def create_monday_items(
    df_enriquecido: pd.DataFrame,
    board_id: Optional[int | str] = None,
    group_id: Optional[str] = None,
    item_name_col: str = "Numero af",
    sleep_on_error_sec: float = 0.8,
    debug_first_n: int = 0,
) -> List[str]:
    if df_enriquecido is None or df_enriquecido.empty:
        print("ℹ️ DataFrame vazio — nada a enviar.")
        return []

    effective_board_id = board_id if board_id is not None else BOARD_CONTAS_A_PAGAR
    if not effective_board_id:
        raise RuntimeError("BOARD_CONTAS_A_PAGAR não configurado e 'board_id' não informado.")

    effective_group_id = group_id if group_id else (GROUPS_CONTAS_JSON[0] if GROUPS_CONTAS_JSON else None)
    if not effective_group_id:
        raise RuntimeError("Nenhum 'group_id' informado e GROUPS_CONTAS_JSON está vazio.")

    session = _build_monday_session()
    created_ids: List[str] = []

    records: List[Dict] = df_enriquecido.to_dict(orient="records")

    for idx, rec in tqdm(
        enumerate(records, start=1),
        total=len(records),
        desc="⬆️ Enviando para Monday",
        unit="item",
    ):
        item_name = str(rec.get(item_name_col, "")).strip() or f"Pagamento {rec.get('ID','')}".strip()
        try:
            column_values = _build_column_values_from_record(rec)
            if debug_first_n and idx <= debug_first_n:
                print(f"[DEBUG] item_name={item_name}")
                print(f"[DEBUG] raw DataReferencia={rec.get('DataReferencia')}")
                print(f"[DEBUG] raw Dt. venc. Original={rec.get('Dt. venc. Original')}")
                print(f"[DEBUG] column_values={json.dumps(column_values, ensure_ascii=False)}")

            mid = _create_item_request(
                session=session,
                board_id=effective_board_id,
                group_id=effective_group_id,
                item_name=item_name,
                column_values=column_values,
            )
            created_ids.append(mid)
        except Exception as e:
            print(f"⚠️ Falha ao criar item (ID Bimer={rec.get('ID','')}): {e}")
            time.sleep(sleep_on_error_sec)

    print(f"✅ Criados no Monday: {len(created_ids)} itens")
    return created_ids


if __name__ == "__main__":
    print("✅ Esse módulo deve ser chamado pelo fluxo principal (src.main).")

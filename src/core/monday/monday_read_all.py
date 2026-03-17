from __future__ import annotations

import json
from typing import Dict, List, Tuple, Set

import requests
import pandas as pd
from tqdm import tqdm
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ⚙️ Config: pegamos tudo do settings pra manter padronização do projeto
from src.config.settings import (
    MONDAY_BASE_URL,
    MONDAY_API_TOKEN,
    BOARD_CONTAS_A_PAGAR,
    GROUPS_CONTAS_JSON,
    MONDAY_COLS_JSON,
    get_retry_config,
)

# === Estrutura esperada de saída ===
OUTPUT_COLUMNS = [
    "Board",
    "Board ID",
    "ID (Monday)",
    "ID do Grupo",
    "Nome do Grupo",
    "ID (Bimer)",
    "Dt. da Realização",
    "Dt. de Vencimento",
    "Dt. venc. Original",   # 👈 nova coluna no DF
    "Valor Bruto",
    "Multa",
    "Juros",
    "Vl. líquido",
]

# === Queries GraphQL ===
QUERY_GROUPS = """
query ($board_ids: [ID!]) {
  boards(ids: $board_ids) {
    id
    name
    groups { id title }
  }
}
"""

QUERY_ITEMS_PAGE = """
query ($board_ids: [ID!], $limit: Int!, $cursor: String) {
  boards(ids: $board_ids) {
    id
    name
    items_page(limit: $limit, cursor: $cursor) {
      cursor
      items {
        id
        name
        group { id title }
        column_values { id text value }
      }
    }
  }
}
"""


def build_monday_session() -> requests.Session:
    """Sessão HTTP com retry/backoff para POST (GraphQL)."""
    max_retries, backoff_factor = get_retry_config()
    retry_strategy = Retry(
        total=max_retries,
        connect=max_retries,
        read=max_retries,
        status=max_retries,
        backoff_factor=backoff_factor,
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

    session = requests.Session()
    session.mount("https://", adapter)
    session.headers.update({
        "Authorization": MONDAY_API_TOKEN or "",
        "Content-Type": "application/json",
    })
    return session


def gql_request(session: requests.Session, query: str, variables: Dict) -> Dict:
    """Executa uma query GraphQL no Monday e retorna o dict `data`."""
    payload = {"query": query, "variables": variables}
    response = session.post(MONDAY_BASE_URL, data=json.dumps(payload), timeout=30)
    if response.status_code != 200:
        snippet = (response.text or "")[:300]
        raise RuntimeError(f"HTTP {response.status_code} no Monday: {snippet}")
    data = response.json()
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data.get("data") or {}


def _extract_col_value(column_values: List[Dict], column_id: str) -> str:
    """
    Tenta extrair um valor textual; se for date, busca em .value -> {'date': 'YYYY-MM-DD'}.
    """
    for cv in column_values or []:
        if cv.get("id") == column_id:
            text_val = (cv.get("text") or "").strip()
            if text_val:
                return text_val
            raw_val = cv.get("value")
            if raw_val:
                try:
                    j = json.loads(raw_val)
                    if isinstance(j, dict) and j.get("date"):
                        return (j.get("date") or "").strip()
                except Exception:
                    pass
            return ""
    return ""


def read_one_board(
    session: requests.Session,
    board_id: int,
    allowed_group_ids: Set[str] | None,
    board_name_hint: str = "",
    limit_per_page: int = 500,
) -> pd.DataFrame:
    """
    Lê um board por paginação e retorna DataFrame somente com itens dos grupos indicados.
    """
    # Mapa de colunas vindo do settings (já é um dict)
    cols_map = MONDAY_COLS_JSON or {}

    col_id_bimer        = cols_map.get("id_bimer") or "text_mkw4q0st"
    col_dt_real         = cols_map.get("dt_realizacao") or "date_mkqy24ca"
    col_dt_venc         = cols_map.get("dt_venc") or "date_mkqxvzeq"
    col_dt_venc_orig    = cols_map.get("dt_venc_original") or "date_mkxstzk2"  # 👈 nova coluna

    col_valor_bruto = cols_map.get("vl_titulo") or "numeric_mkqxy04g"
    col_multa = cols_map.get("vl_multa") or "numeric_mkqxwng6"
    col_juros = cols_map.get("vl_juros") or "numeric_mkqxsj4r"
    col_valor_liquido = cols_map.get("vl_liquido") or "numeric_mkqx21eq"

    # 1) grupos do board
    data_groups = gql_request(session, QUERY_GROUPS, {"board_ids": [board_id]})
    boards = data_groups.get("boards") or []
    if not boards:
        print(f"⚠️ Board {board_id} não encontrado ou sem acesso.")
        return pd.DataFrame(columns=OUTPUT_COLUMNS)

    board_name = boards[0].get("name") or board_name_hint or str(board_id)
    groups = boards[0].get("groups") or []
    group_title_by_id = {g["id"]: g["title"] for g in groups}

    print(f"🗂️ Board: {board_name}")
    if allowed_group_ids:
        grupos_legiveis = ", ".join(
            f"{group_title_by_id.get(gid, gid)}({gid})" for gid in sorted(allowed_group_ids)
        )
        print(f"   Grupos alvo: {grupos_legiveis}")
    else:
        print("   Grupos alvo: TODOS")

    # 2) paginação
    all_rows: List[Dict] = []
    cursor = None
    batch_idx = 0

    with tqdm(total=None, desc=f"Lendo items de '{board_name}'", unit="lote") as progress:
        while True:
            variables = {
                "board_ids": [board_id],
                "limit": int(limit_per_page),
                "cursor": cursor,
            }
            data_items = gql_request(session, QUERY_ITEMS_PAGE, variables)

            boards_page = data_items.get("boards") or []
            page_obj = (boards_page[0].get("items_page") if boards_page else {}) or {}
            items = page_obj.get("items") or []
            cursor = page_obj.get("cursor")

            # Contagem por grupo (apenas dos grupos alvo)
            count_by_group: Dict[str, int] = {}
            for item in items:
                group_id = (item.get("group") or {}).get("id")
                if allowed_group_ids and group_id not in allowed_group_ids:
                    continue
                count_by_group[group_id] = count_by_group.get(group_id, 0) + 1

            batch_idx += 1
            if count_by_group:
                grupos_log = ", ".join(
                    f"{group_title_by_id.get(g, g)}={qtd}" for g, qtd in count_by_group.items()
                )
            else:
                grupos_log = "sem itens nos grupos-alvo"

            print(f"📦 Lote {batch_idx}: {len(items)} itens lidos | {grupos_log}")

            # Extrair apenas dos grupos desejados
            for item in items:
                group_id = (item.get("group") or {}).get("id")
                if allowed_group_ids and group_id not in allowed_group_ids:
                    continue

                cvals = item.get("column_values") or []
                all_rows.append({
                    "Board": board_name,
                    "Board ID": str(board_id),
                    "ID (Monday)": str(item.get("id") or ""),
                    "ID do Grupo": group_id,
                    "Nome do Grupo": group_title_by_id.get(group_id, group_id),
                    "ID (Bimer)": _extract_col_value(cvals, col_id_bimer),
                    "Dt. da Realização": _extract_col_value(cvals, col_dt_real),
                    "Dt. de Vencimento": _extract_col_value(cvals, col_dt_venc),
                    "Dt. venc. Original": _extract_col_value(cvals, col_dt_venc_orig),  # 👈 aqui
                    "Valor Bruto": _extract_col_value(cvals, col_valor_bruto),
                    "Multa": _extract_col_value(cvals, col_multa),
                    "Juros": _extract_col_value(cvals, col_juros),  
                    "Vl. líquido": _extract_col_value(cvals, col_valor_liquido),                  
                })

            progress.update(1)
            if not cursor:
                break

    df_board = pd.DataFrame(all_rows, columns=OUTPUT_COLUMNS)
    return df_board


def read_targets_and_consolidate() -> Tuple[pd.DataFrame, Set[str]]:
   
    if not BOARD_CONTAS_A_PAGAR:
        print("⚠️ BOARD_CONTAS_A_PAGAR não está configurado. Retornando DF vazio.")
        df_empty = pd.DataFrame(columns=OUTPUT_COLUMNS)
        return df_empty, set()

    targets = [
        {
            "board_id": int(BOARD_CONTAS_A_PAGAR),
            "group_ids": set(GROUPS_CONTAS_JSON or []),
            "board_name_hint": "[Py] Contas a Pagar",
        },
    ]

    session = build_monday_session()

    dataframes: List[pd.DataFrame] = []
    for tgt in targets:
        board_id = tgt["board_id"]
        group_ids = tgt["group_ids"]
        hint = tgt.get("board_name_hint", "")

        if not board_id:
            print(f"ℹ️ Ignorando target sem board_id válido: {tgt}")
            continue

        df_part = read_one_board(
            session=session,
            board_id=board_id,
            allowed_group_ids=group_ids,
            board_name_hint=hint,
            limit_per_page=500,
        )
        if not df_part.empty:
            dataframes.append(df_part)

    if dataframes:
        df_all = pd.concat(dataframes, ignore_index=True)
    else:
        df_all = pd.DataFrame(columns=OUTPUT_COLUMNS)

    # Set de IDs (Bimer) únicos (não vazios)
    ids_bimer_unicos = set(
        df_all["ID (Bimer)"]
        .dropna()
        .astype(str)
        .str.strip()
        .loc[lambda s: s.ne("")]
        .tolist()
    )
    return df_all, ids_bimer_unicos


if __name__ == "__main__":
    df_monday_existentes, ids_bimer_existentes = read_targets_and_consolidate()
    # preview
    print(f"\n{df_monday_existentes}")
    print(f"✅ Consolidado: {len(df_monday_existentes)} itens de {df_monday_existentes['Board'].nunique()} board(s).")
    print(f"🔎 IDs (Bimer) únicos encontrados: {len(ids_bimer_existentes)}")
    print(json.dumps(df_monday_existentes.head(3).to_dict(orient="records"), indent=2, ensure_ascii=False, default=str))

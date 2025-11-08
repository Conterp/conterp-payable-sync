from __future__ import annotations

import json
import re
import time
from typing import Dict, Iterable, List, Optional, Tuple, Union

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from tqdm import tqdm
from urllib3.util.retry import Retry

from src.config.settings import (
    MONDAY_BASE_URL,
    MONDAY_API_TOKEN,
    BOARD_REPROGRAMADOS,
    GROUPS_REPROGRAMADOS_JSON,
    get_retry_config,
)

# ===========================
# 🔧 Column IDs (Monday)
# ===========================
COL_ID_BIMER       = "text_mkw4q0st"   # "ID (Bimer)"
COL_NOME_PESSOA    = "text_mkqxtfp5"   # "Nome da pessoa"
COL_DIAS_REPROG    = "text_mkxcrv5s"   # "Dias Reprogramados"

# ===========================
# 🔌 Sessão / GraphQL
# ===========================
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
    adapter = HTTPAdapter(max_retries=retry_strategy, pool_connections=20, pool_maxsize=20)
    session = requests.Session()
    session.mount("https://", adapter)
    session.headers.update({"Authorization": MONDAY_API_TOKEN or "", "Content-Type": "application/json"})
    return session


def _gql(session: requests.Session, query: str, variables: dict, timeout: int = 30) -> dict:
    payload = {"query": query, "variables": variables}
    resp = session.post(MONDAY_BASE_URL, data=json.dumps(payload), timeout=timeout)
    if resp.status_code != 200:
        snippet = (resp.text or "")[:300]
        raise RuntimeError(f"HTTP {resp.status_code}: {snippet}")
    data = resp.json()
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]

# ===========================
# 📜 GraphQL – Queries/Mutations
# ===========================
QUERY_GROUPS = """
query ($board_id: [ID!]) {
  boards(ids: $board_id) {
    id
    name
    groups { id title }
  }
}
"""

QUERY_ITEMS_PAGE = """
query ($board_id: [ID!], $limit: Int!, $cursor: String) {
  boards (ids: $board_id) {
    id
    name
    items_page (limit: $limit, cursor: $cursor) {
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

MUT_CHANGE_SIMPLE = """
mutation ($board_id: ID!, $item_id: ID!, $column_id: String!, $value: String!) {
  change_simple_column_value (board_id: $board_id, item_id: $item_id, column_id: $column_id, value: $value) {
    id
  }
}
"""

MUT_DELETE_ITEM = """
mutation ($item_id: ID!) {
  delete_item (item_id: $item_id) { id }
}
"""

# ===========================
# 🧰 Helpers
# ===========================
def _clean_invisibles(s: str) -> str:
    if s is None:
        return ""
    return s.replace("\u200b", "").replace("\u00A0", " ")

def _extract_col_text(column_values: list, column_id: str) -> str:
    for cv in column_values or []:
        if cv.get("id") == column_id:
            return (cv.get("text") or "").strip()
    return ""

def _parse_dr_0_to_7(value: str) -> Optional[int]:

    if value is None:
        return None
    txt = _clean_invisibles(str(value)).strip()
    if not txt or not re.fullmatch(r"\d+", txt):
        return None
    val = int(txt)
    return val if 0 <= val <= 7 else None

def _set_text_value(session: requests.Session, board_id: Union[int, str], item_id: str, column_id: str, value: str) -> None:
    _gql(session, MUT_CHANGE_SIMPLE, {
        "board_id": str(board_id),
        "item_id": str(item_id),
        "column_id": column_id,
        "value": value
    })

def _delete_item(session: requests.Session, item_id: str) -> None:
    _gql(session, MUT_DELETE_ITEM, {"item_id": str(item_id)})

# ===========================
# 📥 Leitura do board Pagamentos Reprogramados
# ===========================
def _read_reprogrammed_board(
    session: requests.Session,
    board_id: Union[int, str],
    allowed_group_ids: Optional[Iterable[str]],
    verbose: bool,
) -> pd.DataFrame:
    # grupos (id -> título) + cabeçalho de log
    groups_resp = _gql(session, QUERY_GROUPS, {"board_id": [str(board_id)]})
    board_node = (groups_resp.get("boards") or [{}])[0]
    board_name = board_node.get("name") or str(board_id)
    groups = board_node.get("groups") or []
    group_title_by_id = {g["id"]: g["title"] for g in groups}

    if verbose:
        target_groups_log = ", ".join(sorted(map(str, allowed_group_ids))) if allowed_group_ids else "(todos)"
        print(f"🗂️ Board: {board_name} ({board_id}) — grupos alvo: {target_groups_log}")

    # paginação
    rows: List[dict] = []
    cursor: Optional[str] = None
    batch_no = 0
    allowed_set = set(map(str, allowed_group_ids)) if allowed_group_ids else None

    with tqdm(total=None, desc=f"Lendo '{board_name}'", unit="lote", disable=not verbose) as pbar:
        while True:
            page_resp = _gql(session, QUERY_ITEMS_PAGE, {
                "board_id": [str(board_id)],
                "limit": 500,
                "cursor": cursor
            })
            items_page = (page_resp.get("boards") or [{}])[0].get("items_page") or {}
            items = items_page.get("items") or []
            cursor = items_page.get("cursor")

            # log por lote (contagem por grupo)
            if verbose:
                counts_by_group: Dict[str, int] = {}
                for item in items:
                    gid = (item.get("group") or {}).get("id")
                    if not allowed_set or (gid in allowed_set):
                        counts_by_group[gid] = counts_by_group.get(gid, 0) + 1
                batch_no += 1
                grupos_log = (
                    ", ".join(f"{group_title_by_id.get(g, g)}={q}" for g, q in counts_by_group.items())
                    if counts_by_group else "sem itens nos grupos-alvo"
                )
                print(f"📦 Lote {batch_no}: {len(items)} itens | {grupos_log}")

            for item in items:
                gid = (item.get("group") or {}).get("id")
                if allowed_set and gid not in allowed_set:
                    continue
                cvs = item.get("column_values") or []
                rows.append({
                    "Board": board_name,
                    "Board ID": str(board_id),
                    "ID (Monday)": str(item.get("id")),
                    "ID do Grupo": gid,
                    "Nome do Grupo": group_title_by_id.get(gid, gid),
                    "Numero af": (item.get("name") or "").strip(),
                    "Nome da pessoa": _extract_col_text(cvs, COL_NOME_PESSOA),
                    "ID (Bimer)": _extract_col_text(cvs, COL_ID_BIMER),
                    "Dias Reprogramados": _extract_col_text(cvs, COL_DIAS_REPROG),
                })

            if verbose:
                pbar.update(1)

            if not cursor:
                break

    df = pd.DataFrame(rows, columns=[
        "Board", "Board ID", "ID (Monday)", "ID do Grupo", "Nome do Grupo",
        "Numero af", "Nome da pessoa", "ID (Bimer)", "Dias Reprogramados"
    ])
    return df

# ===========================
# ▶️ Snapshot(0) + Excluir(0) + Decrementar(1..7)
# ===========================
def run_reprogrammed_days_maintenance(
    apply_changes: bool = True,
    sleep_between_seconds: float = 0.20,
    allowed_group_ids: Optional[Iterable[str]] = None,
    verbose: bool = True,
    return_dataframe: bool = False,   # 👈 permite retornar o DF atualizado
) -> Union[Dict[str, int | list | bool], Tuple[pd.DataFrame, Dict[str, int | list | bool]]]:

    if not BOARD_REPROGRAMADOS:
        raise RuntimeError("Config ausente: BOARD_REPROGRAMADOS.")

    if verbose:
        print("\n# ============================================================")
        print('# "Dias Reprogramados" – Snapshot (0) + EXCLUSÃO de zeros + Decremento (7→0)')
        print(f"# Board: Pagamentos Reprogramados")
        print("# ============================================================\n")

    session = _build_monday_session()

    # 1) Leitura
    df_read = _read_reprogrammed_board(
        session=session,
        board_id=str(BOARD_REPROGRAMADOS),
        allowed_group_ids=allowed_group_ids or GROUPS_REPROGRAMADOS_JSON,
        verbose=verbose,
    )
    if verbose:
        print(f"\n✅ Total de itens lidos no board Reprogramados: {len(df_read)}")

    # 2) Snapshot de zeros
    df_work = df_read.copy()
    df_work["DR_val"] = df_work["Dias Reprogramados"].map(_parse_dr_0_to_7)

    mask_zero = df_work["DR_val"].fillna(-1).eq(0)
    df_zeros_view = (
        df_work.loc[mask_zero, ["Numero af", "Nome da pessoa", "ID (Bimer)", "Dias Reprogramados"]]
        .copy()
        .reset_index(drop=True)
    )

    if verbose:
        print(f"\n📝 Snapshot — itens com Dias Reprogramados = 0 (antes da exclusão): {len(df_zeros_view)}\n")
        if len(df_zeros_view):
            print(df_zeros_view.head(30))

    # 3) Excluir zeros
    deleted_zero = 0
    delete_failures: List[str] = []
    if apply_changes and mask_zero.any():
        to_delete = df_work.loc[mask_zero, ["ID (Monday)"]].copy()
        for _, row in tqdm(to_delete.iterrows(), total=len(to_delete), desc="\n🗑️ Excluindo itens com Dias Reprogramados = 0", disable=not verbose):
            item_id = str(row["ID (Monday)"])
            try:
                _delete_item(session, item_id)
                deleted_zero += 1
                time.sleep(sleep_between_seconds)
            except Exception as e:
                delete_failures.append(f"{item_id}: {e}")
        if verbose:
            print(f"✅ Excluídos (0 dias): {deleted_zero} | ⚠️ Falhas: {len(delete_failures)}")
            for msg in delete_failures[:30]:
                print(f" - {msg}")
    elif verbose:
        print("💡 Nenhum item com 0 para excluir ou apply_changes=False.")

    # 4) Decremento 1..7 -> 0
    mask_decrement = df_work["DR_val"].between(1, 7, inclusive="both")
    df_candidates = df_work.loc[mask_decrement, ["ID (Monday)", "DR_val"]].copy()

    if verbose:
        print(f"\n🔧 Itens a decrementar (1..7): {len(df_candidates)}")

    updated_count = 0
    update_failures: List[str] = []

    # DF que será retornado (espelha as mudanças)
    df_updated = df_read.copy()
    df_updated["DR_val"] = df_work["DR_val"]  # começa com os valores atuais

    for _, row in tqdm(df_candidates.iterrows(), total=len(df_candidates), desc="⏬ Decrementando Dias Reprogramados", disable=not verbose):
        item_id = str(row["ID (Monday)"])
        current_value = int(row["DR_val"])
        new_value = max(current_value - 1, 0)
        try:
            if apply_changes:
                _set_text_value(session, BOARD_REPROGRAMADOS, item_id, COL_DIAS_REPROG, str(new_value))
                updated_count += 1
                time.sleep(sleep_between_seconds)
            elif verbose:
                print(f"[DRY-RUN] item {item_id}: {current_value} -> {new_value}")
            # refletir no DF de retorno
            df_updated.loc[df_updated["ID (Monday)"] == item_id, "DR_val"] = new_value
            df_updated.loc[df_updated["ID (Monday)"] == item_id, "Dias Reprogramados"] = str(new_value)
        except Exception as e:
            update_failures.append(f"{item_id}: {e}")

    # Remover do DF final os que tinham 0 (se de fato foram excluídos)
    if apply_changes and mask_zero.any():
        ids_zero = set(df_work.loc[mask_zero, "ID (Monday)"].astype(str))
        df_updated = df_updated.loc[~df_updated["ID (Monday)"].astype(str).isin(ids_zero)].copy()

    # Limpeza/ordenação do DF final
    cols_final = [
        "Board", "Board ID", "ID (Monday)", "ID do Grupo", "Nome do Grupo",
        "Numero af", "Nome da pessoa", "ID (Bimer)", "Dias Reprogramados"
    ]
    cols_final = [c for c in cols_final if c in df_updated.columns]
    df_updated = df_updated[cols_final].reset_index(drop=True)

    if verbose:
        print(f"\n✅ Atualizados (decremento): {updated_count} | ⚠️ Falhas: {len(update_failures)}")
        for msg in update_failures[:30]:
            print(f" - {msg}")

    summary = {
        "total_read": int(len(df_read)),
        "zeros_snapshot": int(len(df_zeros_view)),
        "deleted_zero": int(deleted_zero),
        "delete_failures": delete_failures,
        "decrement_candidates": int(len(df_candidates)),
        "updated_count": int(updated_count),
        "update_failures": update_failures,
        "dry_run": (not apply_changes),
        "df_zeros_view": df_zeros_view,  
    }

    return (df_updated, summary) if return_dataframe else summary

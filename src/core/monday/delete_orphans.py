from __future__ import annotations

import json
from typing import Any, Dict, Iterable, Optional, Tuple, List

import pandas as pd
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from tqdm import tqdm

from src.config.settings import (
    MONDAY_BASE_URL,
    MONDAY_API_TOKEN,
    BOARD_CONTAS_A_PAGAR,
    BOARD_REPROGRAMADOS,
    get_retry_config,
)
from src.utils.find_monday_orphans import find_monday_orphans


# ---------------------------
# Sessão HTTP com retry
# ---------------------------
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
    session.headers.update({
        "Authorization": MONDAY_API_TOKEN or "",
        "Content-Type": "application/json",
    })
    return session


def _gql(session: requests.Session, query: str, variables: dict, timeout: int = 30) -> dict:
    payload = {"query": query, "variables": variables}
    resp = session.post(MONDAY_BASE_URL, data=json.dumps(payload), timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
    data = resp.json()
    if "errors" in data:
        raise RuntimeError(f"GraphQL errors: {data['errors']}")
    return data["data"]


# ---------------------------
# Mutations
# ---------------------------
_MUT_DELETE_ITEM = """
mutation ($item_id: ID!) {
  delete_item (item_id: $item_id) { id }
}
"""


def _delete_item(session: requests.Session, item_id: str) -> None:
    _gql(session, _MUT_DELETE_ITEM, {"item_id": str(item_id)})


# ---------------------------
# Executor principal
# ---------------------------
def delete_orphans(
    df_monday_all: pd.DataFrame,
    df_sem_exclusao: pd.DataFrame,
    target_board_ids: Optional[Iterable[str]] = None,
    include_empty_id: bool = True,
    apply_changes: bool = False,
    verbose: bool = True,
) -> Dict[str, Any]:
  
    default_targets = []
    if BOARD_CONTAS_A_PAGAR:
        default_targets.append(str(BOARD_CONTAS_A_PAGAR))
    if BOARD_REPROGRAMADOS:
        default_targets.append(str(BOARD_REPROGRAMADOS))

    if target_board_ids is None:
        target_board_ids = default_targets

    # Descobrir órfãos
    df_orphans, df_orphans_view, metrics = find_monday_orphans(
        df_monday_all=df_monday_all,
        df_sem_exclusao=df_sem_exclusao,
        target_board_ids=target_board_ids,
        include_empty_id=include_empty_id,
    )

    result: Dict[str, Any] = {
        **metrics,
        "deleted": 0,
        "failures": [],  # mensagens "id: erro"
    }

    if verbose:
        print(f"🔎 IDs válidos no Bimer (df_sem_exclusao): {metrics['valid_ids_count']}")
        print(f"🔎 Itens nos boards alvo: {metrics['items_in_target']}")
        print(f"❗ Itens órfãos (a excluir): {metrics['orphans_count']}")

    if not apply_changes or df_orphans_view.empty:
        if verbose:
            print(f"🗑️ Excluindo órfãos no Monday: {metrics['orphans_count']}it")
            print("✅ Excluídos: 0")
            if result["failures"]:
                print("⚠️ Falhas (primeiras 30):")
                for msg in result["failures"][:30]:
                    print(" -", msg)
        return result

    # Executa exclusão
    session = _build_monday_session()
    deleted_ok = 0
    failures: List[str] = []

    for _, row in tqdm(
        df_orphans_view.iterrows(),
        total=len(df_orphans_view),
        desc="🗑️ Excluindo órfãos no Monday",
        unit="it",
    ):
        item_id = str(row["Id do Monday"])
        try:
            _delete_item(session, item_id)
            deleted_ok += 1
        except Exception as e:
            failures.append(f"{item_id}: {e}")

    result["deleted"] = deleted_ok
    result["failures"] = failures

    if verbose:
        print(f"✅ Excluídos: {deleted_ok}")
        if failures:
            print("⚠️ Falhas (primeiras 30):")
            for msg in failures[:30]:
                print(" -", msg)

    return result

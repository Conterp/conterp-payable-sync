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
    get_retry_config,
)
from src.utils.find_monday_orphans import find_monday_orphans


# ---------------------------
# Sessão HTTP com retry
# ---------------------------
def _build_monday_session() -> requests.Session:
    """
    Cria uma sessão HTTP (requests.Session) com política de retry,
    usando as configurações globais definidas em settings.
    """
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

    session = requests.Session()
    session.mount("https://", adapter)
    session.headers.update({
        "Authorization": MONDAY_API_TOKEN or "",
        "Content-Type": "application/json",
    })
    return session


def _gql(session: requests.Session, query: str, variables: dict, timeout: int = 30) -> dict:
    """
    Executa uma query/mutation GraphQL simples no endpoint do Monday.
    """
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
    """
    Deleta 1 item no Monday pelo ID.
    """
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

    # Boards alvo: se não vier nenhum, usa o Contas a Pagar como padrão
    if target_board_ids is None:
        default_targets: List[str] = []
        if BOARD_CONTAS_A_PAGAR:
            default_targets.append(str(BOARD_CONTAS_A_PAGAR))

        target_board_ids = default_targets

    # Se, por algum motivo, não houver board configurado, não faz nada
    target_board_ids = list(target_board_ids)
    if not target_board_ids:
        if verbose:
            print("⚠️ Nenhum board alvo definido para exclusão de órfãos. Nada a fazer.")
        return {
            "valid_ids_count": 0,
            "items_in_target": 0,
            "orphans_count": 0,
            "deleted": 0,
            "failures": [],
        }

    # ---------------------------
    # Descobrir órfãos
    # ---------------------------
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
        # Tenta pegar o(s) nome(s) dos boards a partir do df_monday_all
        board_names_log = "desconhecido(s)"
        if "Board ID" in df_monday_all.columns and "Board" in df_monday_all.columns:
            mask = df_monday_all["Board ID"].astype(str).isin([str(bid) for bid in target_board_ids])
            names = (
                df_monday_all.loc[mask, "Board"]
                .dropna()
                .astype(str)
                .unique()
                .tolist()
            )
            if names:
                board_names_log = ", ".join(sorted(names))

        print(f"🎯 Board(s) alvo para exclusão de órfãos: {board_names_log}")
        print(f"🔎 IDs do Bimer (vivos): {metrics.get('valid_ids_count', 0)}")
        print(f"🔎 Itens nos boards-alvo: {metrics.get('items_in_target', 0)}")
        print(f"❗ Itens órfãos (a excluir): {metrics.get('orphans_count', 0)}")

    # Se for dry-run ou não houver nada para excluir, apenas reporta e sai
    if not apply_changes or df_orphans_view.empty:
        if verbose:
            if not apply_changes:
                print("🧪 Modo simulação (apply_changes=False): nenhuma exclusão enviada ao Monday.")
            if df_orphans_view.empty:
                print("ℹ️ Nenhum órfão encontrado com os critérios atuais.")
            print("✅ Excluídos: 0")
            if result["failures"]:
                print("⚠️ Falhas (primeiras 30):")
                for msg in result["failures"][:30]:
                    print(" -", msg)
        return result

    # ---------------------------
    # Executa exclusão de fato
    # ---------------------------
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

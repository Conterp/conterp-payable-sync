# src/utils/find_monday_duplicates.py
from __future__ import annotations

import pandas as pd
from typing import Tuple


def find_monday_duplicates(
    df_monday_all: pd.DataFrame,
    key_col: str = "ID (Bimer)",
) -> Tuple[pd.DataFrame, pd.DataFrame]:
  
    if df_monday_all is None or df_monday_all.empty:
        print("ℹ️ Monday: DataFrame vazio — nada para deduplicar.")
        return pd.DataFrame(), pd.DataFrame()

    df = df_monday_all.copy()

    # normalização leve
    if key_col not in df.columns:
        raise ValueError(f"Coluna '{key_col}' não encontrada no DataFrame do Monday.")
    for c in ["ID (Monday)", "Board", "Board ID", "ID do Grupo", "Nome do Grupo", "Numero af", key_col]:
        if c in df.columns:
            df[c] = df[c].astype(str).str.strip()

    # conta ocorrências por ID(Bimer)
    counts = df[key_col].replace({"": None}).dropna().astype(str).str.strip().value_counts()

    # ids com mais de 1 ocorrência
    dup_ids = counts[counts > 1].index.tolist()

    # linhas duplicadas
    mask_dup = df[key_col].astype(str).str.strip().isin(dup_ids) & df[key_col].astype(str).str.strip().ne("")
    df_duplicados = df.loc[mask_dup].copy().reset_index(drop=True)

    total_ids_unicos = len(dup_ids)
    total_linhas_para_excluir = len(df_duplicados)

    print(f"IDs duplicados únicos: {total_ids_unicos}")
    print(f"Total de linhas duplicadas: {total_linhas_para_excluir}")

    # visão amigável
    cols_view = [
        "ID (Monday)", "ID (Bimer)", "Numero af", "Board", "Board ID", "Nome do Grupo", "ID do Grupo",
    ]
    cols_view = [c for c in cols_view if c in df_duplicados.columns]
    df_view = (
        df_duplicados[cols_view]
        .rename(columns={"ID (Monday)": "Id do Monday"})
        .copy()
        .reset_index(drop=True)
    )

    return df_duplicados, df_view

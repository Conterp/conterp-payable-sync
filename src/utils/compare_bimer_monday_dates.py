from __future__ import annotations

from typing import Tuple

import pandas as pd


def _norm_date_str(value) -> str:
    if pd.isna(value):
        return ""
    s = str(value).strip()
    if s in ("", "NaT", "None"):
        return ""
    # Se vier '2024-01-05T00:00:00' ou similar, isso resolve também
    return s[:10]


def compare_bimer_monday_dates(
    df_bimer: pd.DataFrame,
    df_monday: pd.DataFrame,
) -> pd.DataFrame:
  
    # --- 1) Preparar DF do Bimer ---
    if "ID" not in df_bimer.columns:
        raise ValueError("df_bimer deve conter a coluna 'ID'")

    for col_needed in ["DataReferencia", "DataVencimento"]:
        if col_needed not in df_bimer.columns:
            raise ValueError(f"df_bimer deve conter a coluna '{col_needed}'")

    bimer = df_bimer.copy()

    # Normaliza ID (Bimer) no estilo do Monday
    bimer["ID (Bimer)"] = (
        bimer["ID"]
        .astype(str)
        .str.strip()
    )

    bimer["DataReferencia_bimer"] = bimer["DataReferencia"].map(_norm_date_str)
    bimer["DataVencimento_bimer"] = bimer["DataVencimento"].map(_norm_date_str)

    bimer_key = bimer[[
        "ID (Bimer)",
        "DataReferencia_bimer",
        "DataVencimento_bimer",
    ]].copy()

    # --- 2) Preparar DF do Monday ---
    for col_needed in ["ID (Bimer)", "Dt. venc. Original", "Dt. de Vencimento", "ID (Monday)"]:
        if col_needed not in df_monday.columns:
            raise ValueError(f"df_monday deve conter a coluna '{col_needed}'")

    monday = df_monday.copy()
    monday["ID (Bimer)"] = (
        monday["ID (Bimer)"]
        .astype(str)
        .str.strip()
    )
    monday["ID (Monday)"] = (
        monday["ID (Monday)"]
        .astype(str)
        .str.strip()
    )

    monday["DtVencOriginal_monday"] = monday["Dt. venc. Original"].map(_norm_date_str)
    monday["DtVencProgramado_monday"] = monday["Dt. de Vencimento"].map(_norm_date_str)

    monday_key = monday[[
        "ID (Bimer)",
        "ID (Monday)",
        "DtVencOriginal_monday",
        "DtVencProgramado_monday",
    ]].copy()

    # --- 3) Merge por ID (Bimer) ---
    merged = bimer_key.merge(
        monday_key,
        on="ID (Bimer)",
        how="inner",   # só queremos IDs que existem nos dois lados
    )

    if merged.empty:
        # Sem interseção → nada para comparar
        return merged

    # --- 4) Comparações ---
    merged["ref_equal"] = (
        merged["DataReferencia_bimer"] == merged["DtVencOriginal_monday"]
    )
    merged["venc_equal"] = (
        merged["DataVencimento_bimer"] == merged["DtVencProgramado_monday"]
    )

    # --- 5) Filtra apenas onde há diferença em pelo menos uma das datas ---
    df_diff = merged.loc[
        ~(merged["ref_equal"] & merged["venc_equal"])
    ].copy()

    # Ordena pelo vencimento do Bimer (mais antigo -> mais novo), e depois por ID (Bimer)
    if not df_diff.empty:
        df_diff = df_diff.sort_values(
            by=["DataVencimento_bimer", "ID (Bimer)"],
            ascending=[True, True],
        ).reset_index(drop=True)

    return df_diff

from __future__ import annotations

import pandas as pd


def _norm_date_str(value) -> str:
    if pd.isna(value):
        return ""
    s = str(value).strip()
    if s in ("", "NaT", "None"):
        return ""
    return s[:10]


def compare_bimer_monday_changes(
    df_bimer: pd.DataFrame,
    df_monday: pd.DataFrame,
) -> pd.DataFrame:

    # --- 1) Preparar DF do Bimer ---
    if "ID" not in df_bimer.columns:
        raise ValueError("df_bimer deve conter a coluna 'ID'")

    for col_needed in [
        "DataReferencia",
        "DataVencimento",
        "ValorBruto",
        "ValorMulta",
        "ValorJuros",
        "ValorLiquido",
    ]:
        if col_needed not in df_bimer.columns:
            raise ValueError(f"df_bimer deve conter a coluna '{col_needed}'")

    bimer = df_bimer.copy()

    bimer["ID (Bimer)"] = bimer["ID"].astype(str).str.strip()

    bimer["DataReferencia_bimer"] = bimer["DataReferencia"].map(_norm_date_str)
    bimer["DataVencimento_bimer"] = bimer["DataVencimento"].map(_norm_date_str)

    # 🔥 VALORES COMO NÚMERO (CORREÇÃO PRINCIPAL)
    bimer["ValorBruto_bimer"] = pd.to_numeric(bimer["ValorBruto"], errors="coerce")
    bimer["ValorMulta_bimer"] = pd.to_numeric(bimer["ValorMulta"], errors="coerce")
    bimer["ValorJuros_bimer"] = pd.to_numeric(bimer["ValorJuros"], errors="coerce")
    bimer["ValorLiquido_bimer"] = pd.to_numeric(bimer["ValorLiquido"], errors="coerce")

    bimer_key = bimer[[
        "ID (Bimer)",
        "DataReferencia_bimer",
        "DataVencimento_bimer",
        "ValorBruto_bimer",
        "ValorMulta_bimer",
        "ValorJuros_bimer",
        "ValorLiquido_bimer",
    ]].copy()

    # --- 2) Preparar DF do Monday ---
    for col_needed in [
        "ID (Bimer)",
        "Dt. venc. Original",
        "Dt. de Vencimento",
        "ID (Monday)",
        "Valor Bruto",
        "Multa",
        "Juros",
        "Vl. líquido",
    ]:
        if col_needed not in df_monday.columns:
            raise ValueError(f"df_monday deve conter a coluna '{col_needed}'")

    monday = df_monday.copy()

    monday["ID (Bimer)"] = monday["ID (Bimer)"].astype(str).str.strip()
    monday["ID (Monday)"] = monday["ID (Monday)"].astype(str).str.strip()

    monday["DtVencOriginal_monday"] = monday["Dt. venc. Original"].map(_norm_date_str)
    monday["DtVencProgramado_monday"] = monday["Dt. de Vencimento"].map(_norm_date_str)

    # 🔥 VALORES COMO NÚMERO (CORREÇÃO PRINCIPAL)
    monday["ValorBruto_monday"] = pd.to_numeric(monday["Valor Bruto"], errors="coerce")
    monday["ValorMulta_monday"] = pd.to_numeric(monday["Multa"], errors="coerce")
    monday["ValorJuros_monday"] = pd.to_numeric(monday["Juros"], errors="coerce")
    monday["ValorLiquido_monday"] = pd.to_numeric(monday["Vl. líquido"], errors="coerce")

    monday_key = monday[[
        "ID (Bimer)",
        "ID (Monday)",
        "DtVencOriginal_monday",
        "DtVencProgramado_monday",
        "ValorBruto_monday",
        "ValorMulta_monday",
        "ValorJuros_monday",
        "ValorLiquido_monday",
    ]].copy()

    # --- 3) Merge ---
    merged = bimer_key.merge(
        monday_key,
        on="ID (Bimer)",
        how="inner",
    )

    if merged.empty:
        return merged

    # --- 4) Comparações ---
    merged["ref_equal"] = (
        merged["DataReferencia_bimer"] == merged["DtVencOriginal_monday"]
    )

    merged["venc_equal"] = (
        merged["DataVencimento_bimer"] == merged["DtVencProgramado_monday"]
    )

    merged["valor_bruto_equal"] = (
        merged["ValorBruto_bimer"] == merged["ValorBruto_monday"]
    )

    merged["multa_equal"] = (
        merged["ValorMulta_bimer"] == merged["ValorMulta_monday"]
    )

    merged["juros_equal"] = (
        merged["ValorJuros_bimer"] == merged["ValorJuros_monday"]
    )

    merged["valor_liquido_equal"] = (
        merged["ValorLiquido_bimer"] == merged["ValorLiquido_monday"]
    )

    # --- 5) Diferenças ---
    df_diff = merged.loc[
        ~(
            merged["ref_equal"]
            & merged["venc_equal"]
            & merged["valor_bruto_equal"]
            & merged["multa_equal"]
            & merged["juros_equal"]
            & merged["valor_liquido_equal"]
        )
    ].copy()

    if not df_diff.empty:
        df_diff = df_diff.sort_values(
            by=["DataVencimento_bimer", "ID (Bimer)"],
            ascending=[True, True],
        ).reset_index(drop=True)

    return df_diff


if __name__ == "__main__":
    import json

    # Exemplo mínimo de teste local
    df_bimer_test = pd.DataFrame([
        {
            "ID": "00A0000006",
            "DataReferencia": "2023-12-22",
            "DataVencimento": "2024-01-04",
            "ValorBruto": 1000.00,
            "ValorMulta": 0.00,
            "ValorJuros": 0.00,
            "ValorLiquido": 1000.10,
        },
        {
            "ID": "00A00007BR",
            "DataReferencia": "2024-05-06",
            "DataVencimento": "2024-06-06",
            "ValorBruto": 2000.00,
            "ValorMulta": 10.00,
            "ValorJuros": 5.00,
            "ValorLiquido": 2015.00,
        },
    ])

    df_monday_test = pd.DataFrame([
        {
            "ID (Bimer)": "00A0000006",
            "ID (Monday)": "123456",
            "Dt. venc. Original": "2023-12-22",
            "Dt. de Vencimento": "2024-01-04",
            "Valor Bruto": "1000",
            "Multa": "0",
            "Juros": "0",
            "Vl. líquido": "1000",
        },
        {
            "ID (Bimer)": "00A00007BR",
            "ID (Monday)": "789012",
            "Dt. venc. Original": "2024-05-06",
            "Dt. de Vencimento": "2024-06-06",
            "Valor Bruto": "2000",   # propositalmente diferente
            "Multa": "10",
            "Juros": "5",
            "Vl. líquido": "2115",
        },
    ])

    df_diff = compare_bimer_monday_changes(
        df_bimer=df_bimer_test,
        df_monday=df_monday_test,
    )

    print("\n🔍 Diferenças encontradas:")
    print(json.dumps(df_diff.to_dict(orient="records"), indent=2, ensure_ascii=False, default=str))
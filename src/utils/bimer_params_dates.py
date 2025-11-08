from datetime import date

# --- ajuste aqui se quiser simular "hoje" ---
# FAKE_TODAY = date(2042, 7, 31)  # Simula o ano que quiser
FAKE_TODAY = None  # Vai gerar na data real

def build_params(fake_today: date | None = FAKE_TODAY) -> dict[str, str]:
    """Retorna um dict com os valores (sem 'chave=')."""
    today = fake_today or date.today()
    target_year = today.year + 5
    last_day_second_semester = f"{target_year}-12-31"

    params = {
        "limite": "10",
        "pagina": "1",
        "dataCadastroInicial": "1970-01-01",
        "dataCadastroFinal": last_day_second_semester,
        "dataVencimentoInicial": "1970-01-01",
        "dataVencimentoFinal": last_day_second_semester,
    }
    return params

def as_key_equals_value(params: dict[str, str]) -> tuple[str, str, str, str, str, str]:
    """
    Converte para strings no formato "chave=valor".
    Retorna (limite, pagina, dataCadastroInicial=..., dataCadastroFinal=..., dataVencimentoInicial=..., dataVencimentoFinal=...).
    """
    return (
        f"limite={params['limite']}",
        f"pagina={params['pagina']}",
        f"dataCadastroInicial={params['dataCadastroInicial']}",
        f"dataCadastroFinal={params['dataCadastroFinal']}",
        f"dataVencimentoInicial={params['dataVencimentoInicial']}",
        f"dataVencimentoFinal={params['dataVencimentoFinal']}",
    )

if __name__ == "__main__":
    params = build_params()
    limite, pagina, data_cadastro_ini, data_cadastro_fim, data_venc_ini, data_venc_fim = as_key_equals_value(params)

    # Imprime exatamente como no seu código atual (as 4 linhas principais)
    print(data_cadastro_ini)
    print(data_cadastro_fim)
    print(data_venc_ini)
    print(data_venc_fim)
    
"""Total cost of ownership in code. The model never scores price.

TCO = unit price x volume + freight + duty + payment-terms effect + switching cost
  payment-terms effect = goods x cost of capital x (standard terms - offered terms) / 365
  (paying sooner than the standard costs money; paying later saves it)
price score = 10 x lowest TCO / this TCO
"""


def tco(sheet: dict, volume: int, cfg: dict) -> dict:
    goods = sheet["unit_price_usd"] * volume
    parts = {
        "goods": goods,
        "freight": sheet["freight_usd_per_unit"] * volume,
        "duty": goods * cfg["duty_rates"][sheet["origin"]],
        "payment_terms": goods * cfg["cost_of_capital"] * (cfg["standard_payment_terms_days"] - sheet["payment_terms_days"]) / 365,
        "switching": sheet["switching_cost_usd"],
    }
    return {**{k: round(v) for k, v in parts.items()}, "total": round(sum(parts.values()))}


def price_scores(tcos: dict) -> dict:
    lo = min(t["total"] for t in tcos.values())
    return {sid: round(10 * lo / t["total"], 1) for sid, t in tcos.items()}

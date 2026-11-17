COMPARISON_FIELDS = ["product_specifications", "quantity", "unit_of_measure", "taxes", "currency", "shipping", "warranty", "installation", "payment_terms", "delivery_schedule"]

def number(value):
    if value is None: return None
    if isinstance(value,(int,float)): return float(value)
    try: return float(str(value).replace(",","").replace("₹","").replace("$","").strip())
    except (ValueError,TypeError): return None

def normalize_vendor_quote(raw: dict) -> dict:
    q=dict(raw)
    q["unit_price_value"]=number(q.get("unit_price") or q.get("quoted_unit_price"))
    q["quantity_value"]=number(q.get("quantity"))
    q["currency"]=(q.get("currency") or "UNKNOWN").upper()
    q["field_completeness"]={f:("provided" if q.get(f) not in (None,"", "unknown") else "not stated") for f in COMPARISON_FIELDS}
    q["base_total"]=q["unit_price_value"]*q["quantity_value"] if q["unit_price_value"] is not None and q["quantity_value"] is not None else None
    return q

def compare_quotations(quotes: list[dict]) -> dict:
    normalized=[normalize_vendor_quote(q) for q in quotes]
    currencies={q["currency"] for q in normalized if q["unit_price_value"] is not None}
    comparable=len(currencies)<=1 and "UNKNOWN" not in currencies
    ranked=sorted([(q.get("vendor_name","Unknown"),q["unit_price_value"],q["base_total"]) for q in normalized if q["unit_price_value"] is not None],key=lambda x:x[1])
    return {
      "quotes":normalized,"currency_comparable":comparable,
      "currency_warning":None if comparable else "Different or unknown currencies: totals are not ranked. Convert using an approved exchange-rate source first.",
      "price_ranking":[{"vendor":v,"unit_price":p,"base_total":t} for v,p,t in ranked] if comparable else [],
      "lowest_price_vendor":ranked[0][0] if ranked and comparable else None,
      "field_comparison":{f:[{"vendor":q.get("vendor_name","Unknown"),"value":q.get(f),"status":q["field_completeness"][f]} for q in normalized] for f in COMPARISON_FIELDS},
      "normalization_notes":["Missing values are not treated as zero.","Taxes, shipping and installation are not included in landed cost unless explicitly extracted.","Product specifications and unit of measure must match before comparing unit prices."]
    }

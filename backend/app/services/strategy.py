import json
from app.services.llm import generate_text

def prepare_strategy(prompt, comparison, historical_context, market_context, selected_vendor):
    evidence={"request":prompt,"selected_vendor":selected_vendor,"comparison":comparison,"historical_evidence":historical_context[:10000],"market_research":market_context[:7000]}
    prompt_text=f'''You are a procurement negotiation analyst. Produce a practical natural-language Markdown report, not JSON.
Use only supplied evidence. Clearly distinguish current vendor quotation, historical company record, public market source, estimate, and recommendation. Compare these fields wherever present: product specifications, quantity, unit of measure, taxes, currency, shipping, warranty, installation, payment terms, delivery schedule. Flag missing/non-comparable data. Identify overpriced line items and negotiation levers including discount, extended warranty, bonus units, free delivery, installation, training, spare parts, service credits, payment terms and price protection. Explain evidence and confidence. Never invent prices or savings. Never disclose buyer walk-away price, confidential budget ceiling, or private notes.
Sections: Executive summary; Vendor comparison; Cost and term opportunities; Selected-vendor negotiation strategy; Suggested opening message; Risks and missing information; Evidence and confidence.
EVIDENCE: {json.dumps(evidence,ensure_ascii=False,default=str)}'''
    result=generate_text(prompt_text)
    if result: return result
    rows="\n".join(f"- {r['vendor']}: {r['unit_price']:,.2f} per unit; base total {r['base_total']}" for r in comparison.get("price_ranking",[])) or "- No safely comparable numeric ranking is available."
    return f'''## Procurement analysis — demo mode

Selected vendor: **{selected_vendor or "Not selected"}**

### Vendor comparison
{rows}

### Cost and term opportunities
Review all ten commercial dimensions in the comparison. Missing terms are marked as not stated and must be confirmed. Validate specifications, quantity, unit, currency, taxes, shipping, warranty and installation before determining total cost.

### Selected-vendor negotiation strategy
1. Ask the selected vendor to explain any line item materially above comparable offers.
2. Request an itemized revised quotation with taxes, freight and installation separated.
3. Ask whether extended warranty, installation, training, spare parts or bonus units can be included.
4. Negotiate payment terms, delivery commitments and price protection.
5. Request service-level commitments and confirm exclusions in writing.

### Risks and missing information
This is a rule-based offline draft, not LLM analysis or a verified market benchmark. Historical evidence: {"available" if historical_context else "not supplied"}. External market research: {"available" if market_context else "not configured or no results"}.

### Evidence and confidence
Any ranking is based only on extracted numeric unit prices. Product equivalence and full landed cost must be validated before relying on it.'''

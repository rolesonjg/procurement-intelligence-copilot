from app.services.quotation_engine import compare_quotations

def test_price_ranking():
    x=compare_quotations([{"vendor_name":"A","unit_price":50000,"quantity":10,"currency":"INR"},{"vendor_name":"B","unit_price":47000,"quantity":10,"currency":"INR"}])
    assert x["lowest_price_vendor"]=="B"
    assert x["price_ranking"][0]["base_total"]==470000

def test_mixed_currency_not_ranked():
    x=compare_quotations([{"vendor_name":"A","unit_price":100,"currency":"INR"},{"vendor_name":"B","unit_price":2,"currency":"USD"}])
    assert not x["currency_comparable"] and x["price_ranking"]==[]

def test_missing_warranty_not_zero():
    x=compare_quotations([{"vendor_name":"A","unit_price":10,"currency":"INR"}])
    assert x["quotes"][0]["field_completeness"]["warranty"]=="not stated"

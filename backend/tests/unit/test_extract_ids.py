from zerotrace.nlp.extract_ids import extract_identifiers


def test_batch_b_dash_402_is_unconfirmed_candidate():
    out = extract_identifiers("Problem with batch B-402, please check")
    assert out["batch"][0]["normalised"] == "B402"
    assert out["batch"][0]["confirmed"] is False


def test_lot_serial_delivery_quantity():
    out = extract_identifiers("lot L-7701, serial 004412, delivery DN-12345, we got 200 units")
    assert out["lot"][0]["normalised"] == "L-7701"
    assert out["serial"][0]["normalised"] == "4412"
    assert out["delivery"][0]["normalised"] == "DN-12345"
    assert out["quantity"][0]["normalised"] == "200"
    assert all(not x["confirmed"] for v in out.values() for x in v)


def test_nothing_found_returns_empty():
    assert extract_identifiers("tastes bitter") == {}

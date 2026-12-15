from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket


def test_nifty_ws_token_aliases_to_rest_history_token():
    aliases = CrudeATMWebSocket._angel_index_token_aliases("26000")
    assert aliases[0] == "26000"
    assert "99926000" in aliases


def test_nifty_rest_token_aliases_back_to_ws():
    aliases = CrudeATMWebSocket._angel_index_token_aliases("99926000")
    assert "26000" in aliases

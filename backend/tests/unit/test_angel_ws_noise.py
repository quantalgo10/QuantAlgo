from src.core.angel_ws_noise import is_angel_waf_handshake_reject


def test_detects_request_rejected_html():
    msg = (
        "Handshake status 200 OK -+-+- {'cache-control': 'no-cache', "
        "'connection': 'close', 'content-type': 'text/html; charset=utf-8', "
        "'pragma': 'no-cache', 'content-length': '246'} -+-+- "
        "<html><head><title>Request Rejected</title></head>"
        "<body>The requested URL was rejected. "
        "Your support ID is: 5723118689748984285</body></html> - goodbye"
    )
    assert is_angel_waf_handshake_reject(msg) is True


def test_detects_empty_html_handshake():
    msg = (
        "Handshake status 200 OK -+-+- {'cache-control': 'no-cache', "
        "'connection': 'close', 'content-type': 'text/html; charset=utf-8', "
        "'pragma': 'no-cache', 'content-length': '0'} -+-+- None - goodbye"
    )
    assert is_angel_waf_handshake_reject(msg) is True


def test_ignores_normal_ws_errors():
    assert is_angel_waf_handshake_reject("Connection reset by peer") is False
    assert is_angel_waf_handshake_reject("429 rate limit exceeded") is False
    assert is_angel_waf_handshake_reject("") is False

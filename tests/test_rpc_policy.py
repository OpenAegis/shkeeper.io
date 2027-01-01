import json
import re
from importlib import import_module
from unittest.mock import patch

import pytest
from flask import Flask, g
from flask_smorest import Api
from requests import Response, Timeout

from shkeeper.modules.classes.crypto import Crypto
from shkeeper.wallet import bp_wallet

URL = "/wallet/MATIC/rpc-policy"
POLICY = {
    "coin": "MATIC",
    "network": "main",
    "catalog": "ab12",
    "revision": 0,
    "candidates": [
        {"id": 0, "operator": "First", "host": "a.example"},
        {"id": 1, "operator": "Second", "host": "b.example"},
        {"id": 2, "operator": "First", "host": "c.example"},
    ],
    "minimum": 2,
    "order": [],
    "applied_revision": 0,
    "applied_order": [],
    "applied_at": "2027-01-01T12:00:00Z",
    "state": "applied",
}


def reply(code=200, **changes):
    result = Response()
    result.status_code = code
    result._content = json.dumps({**POLICY, **changes}).encode()
    return result


@pytest.fixture
def client(monkeypatch):
    app = Flask("shkeeper")
    app.config.update(
        TESTING=True, SECRET_KEY="test", REQUESTS_TIMEOUT=8,
        API_TITLE="test", API_VERSION="1", OPENAPI_VERSION="3.0.2",
    )
    app.jinja_env.autoescape = True
    Api(app).register_blueprint(bp_wallet)
    app.add_url_rule("/logout", "auth.logout", lambda: "")
    app.add_url_rule("/login", "auth.login", lambda: "")

    @app.before_request
    def load_viewer():
        g.user = app.config.get("TEST_VIEWER")

    monkeypatch.setenv("RPC_POLICY_KEY", "isolated-key")
    monkeypatch.setenv("POLYGON_API_SERVER_HOST", "scanner")
    monkeypatch.setenv("POLYGON_SERVER_PORT", "9011")
    monkeypatch.setenv("POLYGON_USERNAME", "service")
    monkeypatch.setenv("POLYGON_PASSWORD", "fake-password")
    monkeypatch.setattr(Crypto, "instances", {})
    for wallet in ("eth", "arbeth", "opeth", "bnb", "avax", "matic", "sol", "polygon-usdc"):
        module = import_module("shkeeper.modules.cryptos." + wallet)
        adapter = getattr(module, wallet.replace("-", "_"))()
        Crypto.instances[adapter.crypto] = adapter

    with app.test_client() as client:
        app.config["TEST_VIEWER"] = 1
        yield client


@pytest.fixture
def service():
    with patch("requests.Session.request", autospec=True, return_value=reply()) as call:
        yield call


def selection(client, **changes):
    page = client.get(URL).data
    token = re.search(rb'name="csrf_token" value="([^"]+)"', page)[1].decode()
    return dict({
        "csrf_token": token, "coin": "MATIC",
        "network": "main", "catalog": "ab12", "revision": "0",
        "action": "save", "source": ["1", "0"],
    }, **changes)


@pytest.mark.parametrize("symbol", ["MATIC", "ARBETH", "OPETH", "BNB", "AVAX", "ETH", "POLYGON-USDC"])
def test_network_derived_from_wallet(client, service, symbol):
    coin = Crypto.instances[symbol].network_currency
    service.return_value = reply(coin=coin, private_url="never-expose")
    result = client.get(f"/wallet/{symbol}/rpc-policy")
    assert result.status_code == 200 and b"Save priority" in result.data
    assert result.headers["Cache-Control"] == "no-store"
    assert b"never-expose" not in result.data and b"isolated-key" not in result.data
    args, kwargs = service.call_args
    assert args[0].trust_env is False
    assert args[1] == "GET" and args[2].endswith(f"/{coin}/rpc-policy")
    assert kwargs["allow_redirects"] is False and kwargs["timeout"] == 8
    if coin == "MATIC":
        assert args[2] == "http://scanner:9011/MATIC/rpc-policy"
        assert kwargs["auth"] == ("service", "fake-password")
        assert kwargs["headers"] == {"X-RPC-Policy-Key": "isolated-key"}


def test_submit_pending_readback_and_restore(client, service):
    pending = dict(revision=1, order=[1, 0], state="pending")
    applied = dict(pending, state="applied", applied_revision=1, applied_order=[1, 0])
    service.side_effect = [
        reply(), reply(), reply(**pending), reply(**pending),
        reply(**applied), reply(**applied), reply(**applied),
        reply(revision=2, state="pending"),
    ]
    result = client.post(URL, data=selection(client), follow_redirects=True)
    assert result.history[0].status_code == 303
    assert b"Pending application" in result.data and b"Scanner" in result.data
    assert service.call_args_list[2].kwargs["json"] == {
        "coin": "MATIC", "network": "main", "revision": 0, "catalog": "ab12", "order": [1, 0]
    }
    page = client.get(URL).data
    assert b"Applied" in page and page.index(b"b.example") < page.index(b"a.example")
    assert client.post(URL, data=selection(client, action="restore", revision="1")).status_code == 303
    assert service.call_args.kwargs["json"]["order"] == []


def test_session_csrf_and_disabled_guards(client, service, monkeypatch):
    assert client.post(URL).status_code == 403
    assert client.post(URL, data={"csrf_token": "ñ"}).status_code == 403
    assert client.get("/wallet/SOL/rpc-policy").status_code == 404
    assert client.get("/wallet/UNKNOWN/rpc-policy").status_code == 404
    monkeypatch.delenv("RPC_POLICY_KEY")
    assert client.get(URL).status_code == 503
    client.application.config["TEST_VIEWER"] = None
    assert client.get(URL).status_code == 302
    assert "doesn't accept" in client.post(URL, headers={"X-Shkeeper-Api-Key": "x"}).json["message"]
    service.assert_not_called()


@pytest.mark.parametrize("changes,code", [
    ({"revision": "1"}, 409), ({"network": "test"}, 409), ({"coin": "ETH"}, 409),
    ({"catalog": "cafe"}, 409), ({"action": "unknown"}, 400),
    ({"source": []}, 400), ({"source": ["0", "2"]}, 400),
    ({"source": ["0", "1", "0"]}, 400), ({"source": ["0", "9"]}, 400),
    ({"source": ["https://example.com"]}, 400),
])
def test_invalid_submission_never_updates(client, service, changes, code):
    assert client.post(URL, data=selection(client, **changes)).status_code == code
    assert [call.args[1] for call in service.call_args_list] == ["GET", "GET"]


@pytest.mark.parametrize("response,code", [
    (reply(302), 503), (reply(404), 503), (reply(403), 403),
    (reply(409), 409), (Timeout("internal-key"), 503),
    (reply(coin="ETH"), 503), (reply(applied_revision=4), 503),
    (reply(candidates=[dict(id=1, operator="a", host="https://private/?internal-key")]), 503),
])
def test_service_failures_do_not_leak_or_offer_save(client, service, response, code):
    service.side_effect = [response]
    result = client.get(URL)
    assert result.status_code == code
    assert b"internal-key" not in result.data and b"Save priority" not in result.data
    assert b"Refresh status" in result.data


def test_concurrent_change_after_form_check(client, service):
    service.side_effect = [reply(), reply(), reply(409)]
    result = client.post(URL, data=selection(client))
    assert result.status_code == 409 and b"settings changed" in result.data

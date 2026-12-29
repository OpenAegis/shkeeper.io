from datetime import datetime
from decimal import Decimal
from inspect import unwrap
from unittest.mock import Mock, patch

import pytest
from flask import Flask

from shkeeper import api_v1, tasks, models
from shkeeper.modules.classes.tron_token import TronToken
from shkeeper.services.balance_service import _build_balance


@pytest.fixture
def wallet(monkeypatch):
    app = Flask(__name__)
    token = Mock(crypto="TRX", display_name="TRX")
    token.balance.side_effect = lambda: TronToken.balance(token)
    token.getstatus.return_value = "Synced"
    monkeypatch.setattr(api_v1.Crypto, "instances", {"TRX": token})
    with app.app_context(), patch.object(models.ExchangeRate, "get") as rate, patch(
        "shkeeper.modules.classes.tron_token.requests.post"
    ) as post:
        rate.return_value.get_rate.return_value = 2
        yield app, token, post


@pytest.mark.parametrize("raw", [None, False, True, "nan", "Infinity", "invalid"])
def test_malformed_balance_is_not_money(wallet, raw):
    _, token, post = wallet
    post.return_value.json.return_value = {"balance": raw}
    assert token.balance() is None


def test_failure_and_recovery(wallet):
    app, token, post = wallet
    post.side_effect = TimeoutError
    assert token.balance() is None
    assert _build_balance("TRX", app.logger, app) is None
    assert unwrap(api_v1.status)("TRX")["amount"] is False
    assert unwrap(api_v1.balance)("TRX")["status"] == "error"

    post.side_effect = None
    post.return_value.json.return_value = {"balance": 0}
    assert token.balance() == Decimal(0)
    assert _build_balance("TRX", app.logger, app)["amount_crypto"] == "0"
    assert unwrap(api_v1.status)("TRX")["amount"] == 0
    assert unwrap(api_v1.balance)("TRX")["amount_crypto"] == 0
    post.return_value.json.return_value = {"balance": "3.5"}
    post.reset_mock()
    assert unwrap(api_v1.balance)("TRX")["amount_fiat"] == "7"
    post.assert_called_once()


def test_error_response_ignored(wallet):
    _, token, post = wallet
    post.return_value.raise_for_status.side_effect = ValueError
    post.return_value.json.return_value = {"balance": 0}
    assert token.balance() is None


@pytest.mark.parametrize("policy", [models.PayoutPolicy.LIMIT, models.PayoutPolicy.SCHEDULED])
def test_unavailable_skips_only_affected_wallet(wallet, policy):
    app, token, post = wallet
    post.side_effect = TimeoutError
    token.wallet.ppolicy = policy
    token.wallet.pcond = "0"
    token.wallet.last_payout_attempt = datetime.min
    other = Mock()
    other.wallet.ppolicy = models.PayoutPolicy.LIMIT
    other.wallet.pcond = "2"
    other.balance.return_value = Decimal(3)
    api_v1.Crypto.instances["other"] = other
    with patch.object(tasks, "scheduler", app=app):
        tasks.task_payout()
    token.wallet.do_payout.assert_not_called()
    other.wallet.do_payout.assert_called_once()


def test_failed_recheck_stops_payout(wallet):
    _, token, post = wallet
    post.side_effect = TimeoutError
    with patch.object(models, "db"):
        assert models.Wallet.do_payout(Mock(crypto="TRX", payout=True)) is False
    token.mkpayout.assert_not_called()

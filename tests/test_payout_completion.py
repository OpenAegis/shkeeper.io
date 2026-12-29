from datetime import datetime
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

from flask import Flask
import pytest

from shkeeper import callback


@pytest.fixture
def job(monkeypatch):
    app = Flask(__name__)
    app.config.update(MIN_CONFIRMATION_BLOCK_FOR_PAYOUT=3, ENABLE_PAYOUT_CALLBACK=True)
    payout = SimpleNamespace(
        id=42, crypto="TRX", status=callback.PayoutStatus.IN_PROGRESS,
        success=None, amount=Decimal("4"), external_id="example",
        created_at=datetime.now(), callback_url="https://billing.example.test",
        transactions=[],
    )
    model = MagicMock()
    model.created_at.__ge__.return_value = True
    model.query.filter.return_value.all.return_value = [payout]
    model.query.get.return_value = payout
    monkeypatch.setattr(callback, "Payout", model)
    monkeypatch.setattr(callback, "db", Mock())
    coin = Mock(wallet=None)
    monkeypatch.setattr(callback.Crypto, "instances", {"TRX": coin})
    with app.app_context():
        yield payout, coin


@pytest.mark.parametrize("counts", [
    [], [3], [5, 0], [0, 5], [5, 3], [5, None], [5, TimeoutError()], [TimeoutError(), 5],
    [5, float("nan")], [5, float("inf")], [5, 3.5], [5, True],
])
def test_missing_or_partial_proof_waits_then_recovers(job, counts):
    payout, coin = job
    payout.transactions = [SimpleNamespace(txid=str(i)) for i in range(len(counts))]
    coin.get_confirmations_by_txid.side_effect = counts
    callback.poll_unconfirmed_payouts()
    assert payout.status == callback.PayoutStatus.IN_PROGRESS
    assert payout.success is None
    callback.db.session.add.assert_not_called()

    if counts:
        coin.get_confirmations_by_txid.side_effect = [4] * len(counts)
        callback.poll_unconfirmed_payouts()
        assert payout.status == callback.PayoutStatus.SUCCESS
        assert payout.success == "Yes"
        callback.db.session.add.assert_called_once()
        assert callback.db.session.add.call_args.args[0].txid == "0"


def test_invalid_reference_cannot_be_skipped(job):
    payout, coin = job
    payout.transactions = [SimpleNamespace(txid="ok"), SimpleNamespace(txid=None)]
    coin.get_confirmations_by_txid.return_value = 5
    callback.poll_unconfirmed_payouts()
    assert payout.status == callback.PayoutStatus.IN_PROGRESS
    callback.db.session.add.assert_not_called()


def test_notification_keeps_confirmed_transaction_when_order_changes(job, monkeypatch):
    payout, _ = job
    payout.transactions = [SimpleNamespace(txid="other"), SimpleNamespace(txid="recorded")]
    notification = SimpleNamespace(object_id=42, txid="recorded")
    exchange = Mock()
    exchange.get.return_value.get_rate.return_value = Decimal("2")
    monkeypatch.setattr(callback, "ExchangeRate", exchange)
    post = Mock(return_value=SimpleNamespace(status_code=202))
    monkeypatch.setattr(callback.requests, "post", post)
    assert callback.send_payout_notification(notification)
    assert json.loads(post.call_args.kwargs["data"])["tx_hash"] == "recorded"

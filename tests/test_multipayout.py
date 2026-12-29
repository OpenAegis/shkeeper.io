from unittest.mock import Mock, patch

import pytest
from flask import Flask

from shkeeper import db
from shkeeper.api_v1 import handle_request_error
from shkeeper.models import Payout, PayoutStatus, PayoutTx
from shkeeper.services.payout_service import PayoutService


@pytest.fixture
def wallet():
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    adapter = Mock()
    adapter.multipayout.return_value = {"task_id": "batch"}
    with app.app_context(), patch.object(PayoutService, "get_crypto", return_value=adapter):
        db.create_all()
        yield adapter
        db.session.remove()
        db.engine.dispose()


def item(dest, external_id, amount="1"):
    return {"dest": dest, "amount": amount, "external_id": external_id}


@pytest.mark.parametrize("other", [
    item("first", "two"),
    item("FIRST", "two", "2"),
    {"destination": "first", "amount": "3"},
    {"dest": "first", "destination": "second", "amount": "1"},
])
def test_ambiguous_destination_rejected_before_reservation(wallet, other):
    request = [item("first", "one"), other]
    with patch.object(PayoutService, "create_payout_record") as create:
        response, code = handle_request_error(PayoutService.multiple_payout)("TEST", request)
    assert code == 400
    assert "destination" in response["message"]
    create.assert_not_called()
    wallet.multipayout.assert_not_called()


def test_legacy_duplicate_payouts_do_not_share_a_transaction(wallet):
    for i in ("one", "two"):
        PayoutService.create_payout_record(item("same", i), "TEST", "batch")
    for results in (
        [{"dest": "same", "txids": ["tx1"]}],
        [{"dest": "same", "txids": ["tx1"]}, {"dest": "same", "txids": ["tx2"]}],
    ):
        Payout.update_from_task({"status": "SUCCESS", "result": results}, "batch")
        assert PayoutTx.query.count() == 0
        assert all(p.status == PayoutStatus.IN_PROGRESS for p in Payout.query.all())


def test_duplicate_results_leave_only_ambiguous_destination_pending(wallet):
    request = [item("first", "one"), item("second", "two")]
    PayoutService.multiple_payout("TEST", request)
    wallet.multipayout.assert_called_once_with(request)
    result = [
        {"dest": "second", "txids": ["tx2"]},
        {"dest": "first", "txids": ["wrong"]},
        {"dest": "FIRST", "txids": ["other"]},
    ]
    Payout.update_from_task({"status": "SUCCESS", "result": result}, "batch")
    assert [(t.payout.external_id, t.txid) for t in PayoutTx.query.all()] == [("two", "tx2")]

    result = [{"dest": "second", "txids": ["tx2"]}, {"dest": "first", "txids": ["tx1"]}]
    for _ in range(2):
        Payout.update_from_task({"status": "SUCCESS", "result": result}, "batch")
    assert sorted((t.payout.external_id, t.txid) for t in PayoutTx.query.all()) == [
        ("one", "tx1"), ("two", "tx2"),
    ]


def test_single_destination_still_accepts_multiple_transactions(wallet):
    request = item("first", "one")
    PayoutService.create_payout_record(request, "TEST", "single")
    Payout.update_from_task(
        {"status": "SUCCESS", "result": [{"dest": "first", "txids": ["a", "b"]}]},
        "single",
    )
    assert sorted(t.txid for t in PayoutTx.query.all()) == ["a", "b"]


def test_malformed_results_and_repeated_transaction_ids(wallet):
    PayoutService.create_payout_record(item("same", "one"), "TEST", "batch")
    for result in (None, [None, {}, {"dest": "same", "txids": "not-a-list"}]):
        Payout.update_from_task({"status": "SUCCESS", "result": result}, "batch")
        assert PayoutTx.query.count() == 0

    result = [{"dest": "same", "txids": ["tx1", "tx1"]}]
    Payout.update_from_task({"status": "SUCCESS", "result": result}, "batch")
    assert PayoutTx.query.one().txid == "tx1"


def test_failure_does_not_bind_transactions(wallet):
    PayoutService.multiple_payout("TEST", [item("first", "one"), item("second", "two")])
    Payout.update_from_task({"status": "FAILURE", "result": "offline"}, "batch")
    assert PayoutTx.query.count() == 0
    assert Payout.query.filter_by(status=PayoutStatus.FAIL, error="offline").count() == 2

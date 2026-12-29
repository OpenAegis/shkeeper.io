from decimal import Decimal
from inspect import unwrap

import pytest
from flask import Flask

from shkeeper import api_v1, db
from shkeeper.models import Payout


@pytest.fixture
def lookup():
    app = Flask(__name__)
    app.config.update(
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)

    def query(currency, amount):
        with app.test_request_context(query_string={"amount": amount}):
            return unwrap(api_v1.list_payouts)(currency)

    with app.app_context():
        Payout.__table__.create(db.engine)
        db.session.add_all([
            Payout(crypto="TRX", amount=Decimal("2")),
            Payout(crypto="USDT", amount=Decimal("3")),
        ])
        db.session.commit()
        yield query
        db.session.remove()


@pytest.mark.parametrize("coin,amount", [("USDT", "2"), ("TRX", "3"), ("OTHER", "2")])
def test_same_amount_other_currency_does_not_match(lookup, coin, amount):
    assert lookup(coin, amount) == {
        "status": "error",
        "message": f"No payouts for {amount} {coin} found.",
    }


def test_matching_currency_and_amount(lookup):
    assert lookup("TRX", "2.00") == {"status": "success"}
    assert lookup("USDT", "3") == {"status": "success"}
    assert lookup("TRX", "")["message"] == "No amount provided."

from unittest.mock import Mock, patch

from shkeeper.models import Invoice
from shkeeper.modules.classes.ethereum import Ethereum


@patch("shkeeper.modules.classes.ethereum.requests.post")
def test_only_forward_invoice_reference_to_evm(post):
    post.return_value.json.return_value = {"address": "generated"}
    adapter = Mock(crypto="ETH")
    for network in ("ETH", "BNB", "MATIC", "ARBETH", "AVAX", "OPETH", "BASEETH"):
        adapter.network_currency = network
        assert Ethereum.mkaddr(adapter, external_id="001", details={"value": 5}) == "generated"
        assert post.call_args.kwargs["json"] == {"external_id": "001"}
    for network in ("SOL", "TON", "XRP"):
        adapter.network_currency = network
        Ethereum.mkaddr(adapter, external_id="001")
        assert "json" not in post.call_args.kwargs
    adapter.network_currency = "ETH"
    Ethereum.mkaddr(adapter)
    assert "json" not in post.call_args.kwargs


@patch("shkeeper.models.db")
@patch("shkeeper.models.InvoiceAddress")
@patch("shkeeper.models.ExchangeRate")
def test_invoice_address_creation_and_reuse(rate, addresses, db):
    rate.get.return_value.convert.return_value = (5, 1)
    request = dict(external_id="001", callback_url="https://example.invalid", fiat="USD", amount=5)
    invoices = Mock()
    previous = invoices.query.filter_by.return_value.first
    previous.return_value = None
    adapter = Mock(crypto="BNB")
    invoice = Invoice.add.__func__(invoices, adapter, request)
    adapter.mkaddr.assert_called_once_with(details={"value": 5}, external_id="001")
    previous.return_value = invoice
    adapter.crypto = "AVAX"
    addresses.query.filter_by.return_value.first.return_value = None
    Invoice.add.__func__(invoices, adapter, request)
    assert adapter.mkaddr.call_count == 2
    assert adapter.mkaddr.call_args.kwargs["external_id"] == "001"
    adapter.crypto = "BNB"
    addresses.query.filter_by.return_value.first.return_value = Mock(addr="existing")
    assert Invoice.add.__func__(invoices, adapter, request).addr == "existing"
    assert adapter.mkaddr.call_count == 2

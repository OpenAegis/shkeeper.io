# EVM scanner source priority

In **Wallets → Manage → Manage RPC sources**, open the network's current
configuration. Token wallets use the same network service as their native
currency. Check the public sources to use, move them into failover order and
save. A selection replaces the environment order. Restore environment defaults
to go back to the service's original source resolution, including private nodes.

**Saved** is the desired revision. **Scanner** is the last reported revision.
Use **Refresh status** after a scan boundary to verify application. If another
operator saved first or the catalog changed, refresh and review the new list.
An unavailable service, rejected request or old endpoint cannot be treated as
an applied update. In the event of an ambiguous timeout, refresh before retrying.

## Service prerequisites

Deploy the compatible evm-shkeeper policy endpoint and scanner first. Keep the
existing chain-specific service host, port, Basic credentials and request
timeout. Configure a matching non-default RPC_POLICY_KEY on the two services
using managed secrets. Without that value this client sends no policy requests.
Like the other wallet calls, the adapter uses HTTP internally. Enable this only
on a private, encrypted service network with trusted destinations. Do not expose
the service endpoint publicly. Management requests bypass proxy environment
variables and do not follow redirects.

The management page uses the admin login and a session-bound form token.
Merchant API keys do not grant access. No RPC URL or credential is entered in
the form. The EVM service supplies the catalog and the minimum number of
independent operators. Two hosts or two brands do not necessarily represent
independent infrastructure. Check operator labels against actual ownership
when configuring the service, including for privately managed nodes.

Restore the original defaults and confirm the scanner revision before removing
the management UI if a policy rollback is needed. Disabling management alone
does not revert the stored scanner policy.

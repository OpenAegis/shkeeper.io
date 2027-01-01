"""Admin-only client for the configured chain service, never a public RPC proxy."""

import os
import re
from typing import Literal

from flask import current_app
from pydantic import AwareDatetime, BaseModel, Field, NonNegativeInt, PositiveInt

from shkeeper import requests


class PolicyError(Exception):
    def __init__(self, status):
        self.status = status


class Candidate(BaseModel):
    id: NonNegativeInt
    host: str = Field(pattern=r"^[A-Za-z0-9.-]+$")
    operator: str = Field(pattern=r"^[A-Za-z0-9._ -]+$")


class Policy(BaseModel):
    coin: str
    network: str = Field(pattern=r"^[A-Za-z0-9_-]+$")
    revision: NonNegativeInt
    catalog: str = Field(pattern=r"^[0-9a-f]+$")
    minimum: PositiveInt
    candidates: list[Candidate]
    order: list[NonNegativeInt]
    applied_revision: NonNegativeInt | None
    applied_order: list[NonNegativeInt] | None
    applied_at: AwareDatetime | None
    state: Literal["pending", "applied", "error"]

    @property
    def sources(self):
        return {item.id: item for item in self.candidates}


def exchange_policy(crypto, policy=None, order=None):
    key = os.environ.get("RPC_POLICY_KEY", "")
    host = crypto.gethost()
    if not key.strip() or not re.fullmatch(r"[A-Za-z0-9._-]+:[0-9]+", host):
        raise PolicyError(503)

    coin = crypto.network_currency
    body = None
    if policy is not None:
        body = policy.model_dump(include={"coin", "network", "catalog", "revision"})
        body["order"] = order

    try:
        # Never send the management key to a proxy or a redirect target.
        with requests.Session() as client:
            client.trust_env = False
            response = client.request(
                "GET" if body is None else "POST",
                f"http://{host}/{coin}/rpc-policy",
                auth=crypto.get_auth_creds(),
                headers={"X-RPC-Policy-Key": key},
                json=body,
                timeout=current_app.config["REQUESTS_TIMEOUT"],
                allow_redirects=False,
            )
        if response.status_code in (400, 403, 409):
            raise PolicyError(response.status_code)
        if response.status_code != 200:
            raise PolicyError(503)
        data = Policy.model_validate_json(response.content, strict=True)
    except (requests.RequestException, ValueError):
        raise PolicyError(503) from None

    if data.coin != coin or len(data.sources) != len(data.candidates):
        raise PolicyError(503)
    if not set(data.order).issubset(data.sources):
        raise PolicyError(503)
    if data.state == "applied" and (
        data.revision != data.applied_revision or data.order != data.applied_order
    ):
        raise PolicyError(503)
    return data


def parse_selection(form, policy):
    for field in ("coin", "network", "catalog", "revision"):
        if form.getlist(field) != [str(getattr(policy, field))]:
            raise PolicyError(409)

    if form.getlist("action") == ["restore"]:
        return []
    if form.getlist("action") != ["save"]:
        raise PolicyError(400)

    sources = policy.sources
    values = form.getlist("source")
    if not all(value.isascii() and value.isdecimal() for value in values):
        raise PolicyError(400)
    try:
        order = [int(value) for value in values]
        operators = {sources[i].operator for i in order}
    except (ValueError, KeyError):
        raise PolicyError(400) from None
    if len(order) != len(set(order)) or len(operators) < policy.minimum:
        raise PolicyError(400)
    return order

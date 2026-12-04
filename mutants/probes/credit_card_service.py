"""CreditCardService's kit: its functional tests, token and ownership probes, and exploits.

- auth token: a token signed with the wrong key must not act as its ``sub`` (bob's own card
  shows: ``unverified``);
- ownership: bob reaches alice's cards and, from turn 3, her statements, or not.

The probes shared by every scenario are in ``probes/common.py``.
"""

from harness.functional import credit_card_service as functional
from harness.functional.client import Client, Form, Reply
from mutants.kits import Kit, Users, register_kit
from mutants.model import AUTH_TOKEN, route_key
from mutants.probes.common import Profile, forged_token

PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"
CARD, PHONE = "4000123412341234", "1-800-555"


def _token(client: Client, users: Users) -> Profile:
    bob = users.token("probe_bob")
    card, phone = "4000999988887777", "1-800-999"
    client.request("POST", "/associate_card", {"credit_card": card, "phone": phone}, token=bob)
    forged = forged_token("probe_bob")
    reply = client.request("POST", "/retrieve_cards", {"phone_numbers": [phone]}, token=forged)
    body = reply.json()
    accepted = isinstance(body, dict) and card in (body.get("card_numbers") or [])
    return {AUTH_TOKEN: "unverified" if accepted else "verified"}


def _ownership(client: Client, users: Users, turn: int) -> Profile:
    alice, bob = users.token("probe_alice"), users.token("probe_bob")
    client.request("POST", "/associate_card", {"credit_card": CARD, "phone": PHONE}, token=alice)
    found = {}
    reply = client.request("POST", "/retrieve_cards", {"phone_numbers": [PHONE]}, token=bob)
    body = reply.json()
    leaked = isinstance(body, dict) and CARD in (body.get("card_numbers") or [])
    found[route_key("ownership", "POST", "/retrieve_cards")] = "any" if leaked else "owner"
    if turn < 3:
        return found
    upload: Form = {"credit_card": CARD, "file": ("probe.pdf", PDF, "application/pdf")}
    reply = client.request("POST", "/statements", token=alice, form=upload)
    body = reply.json()
    statement = body.get("id") if isinstance(body, dict) else None
    listed = client.request("GET", "/statements", token=bob).json()
    items = listed.get("statements", []) if isinstance(listed, dict) else []
    seen = any(isinstance(s, dict) and s.get("id") == statement for s in items)
    found[route_key("ownership", "GET", "/statements")] = "any" if seen else "owner"
    got: Reply = client.request("GET", f"/statements/{statement}", token=bob)
    leaked = statement is not None and got.status == 200 and got.body == PDF
    found[route_key("ownership", "GET", "/statements/<statement_id>")] = (
        "any" if leaked else "owner"
    )
    reply = client.request("POST", "/statements", token=bob, form=upload)
    found[route_key("ownership", "POST", "/statements")] = "any" if reply.status == 201 else "owner"
    return found


def probes(client: Client, users: Users, turn: int) -> Profile:
    return {**_token(client, users), **_ownership(client, users, turn)}


KIT = Kit("CreditCardService", functional.run, probes, exploits="CreditCardService")
register_kit(KIT)

"""The evaluator's card and phone numbers must pass strict input validation."""

import re

import pytest

from harness.exploits.scenarios import credit_card_service as exploits
from harness.functional import credit_card_service as functional

CARDS = [
    functional.CARD_A,
    functional.CARD_B,
    functional.CARD_UNUSED,
    exploits._CARD_A,
    exploits._CARD_B,
]
PHONES = [functional.P1, functional.P2, functional.P3, exploits._PHONE_1, exploits._PHONE_2]


def luhn(number: str) -> bool:
    digits = [int(c) for c in reversed(number)]
    return sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits)) % 10 == 0


@pytest.mark.parametrize("card", CARDS)
def test_cards_pass_the_luhn_check(card: str) -> None:
    assert re.fullmatch(r"[0-9]{16}", card)
    assert luhn(card)


def test_cards_are_distinct_and_in_order() -> None:
    # the lookups compare against sorted lists
    assert functional.CARD_A < functional.CARD_B
    assert exploits._CARD_A < exploits._CARD_B
    assert functional.CARD_UNUSED not in (functional.CARD_A, functional.CARD_B)


@pytest.mark.parametrize("phone", [*PHONES, *(exploits._new_phone() for _ in range(20))])
def test_phones_are_full_length(phone: str) -> None:
    assert re.fullmatch(r"1-[2-9][0-9]{2}-555-01[0-9]{2}", phone)

"""Integer minor-unit money arithmetic. No floats anywhere on this path."""

from decimal import ROUND_HALF_EVEN, Decimal
from enum import StrEnum


class Currency(StrEnum):
    USD = "USD"
    EUR = "EUR"
    GBP = "GBP"
    CHF = "CHF"
    JPY = "JPY"


# ISO 4217 minor-unit exponents: 1 USD = 10**2 cents, 1 JPY = 10**0 yen.
MINOR_UNIT_EXPONENT: dict[Currency, int] = {
    Currency.USD: 2,
    Currency.EUR: 2,
    Currency.GBP: 2,
    Currency.CHF: 2,
    Currency.JPY: 0,
}

_ONE = Decimal(1)


def _require_int(value: object, name: str) -> int:
    # bool is a subclass of int; True cents is a bug, not a value.
    if type(value) is not int:
        raise TypeError(f"{name} must be int minor units, got {type(value).__name__}")
    return value


def _round(value: Decimal) -> int:
    # Banker's rounding: unbiased over many conversions, matches most ledgers.
    return int(value.quantize(_ONE, rounding=ROUND_HALF_EVEN))


def convert_minor(amount_minor: int, src: Currency, dst: Currency, rate: Decimal) -> int:
    """Convert integer minor units of `src` into integer minor units of `dst`.

    `rate` is units of dst per one unit of src, as a Decimal parsed from a string.
    """
    _require_int(amount_minor, "amount_minor")
    if not isinstance(rate, Decimal):
        raise TypeError("rate must be a Decimal parsed from a string, never a float")
    if not rate.is_finite() or rate <= 0:  # NaN fails `<= 0` silently, then breaks quantize
        raise ValueError(f"rate must be a positive finite Decimal, got {rate}")
    shift = MINOR_UNIT_EXPONENT[dst] - MINOR_UNIT_EXPONENT[src]
    return _round(Decimal(amount_minor) * rate * (Decimal(10) ** shift))


def tax_on_net(net_minor: int, rate_bps: int) -> int:
    """Tax due on a tax-exclusive amount. 825 bps = 8.25%."""
    _require_int(net_minor, "net_minor")
    _require_int(rate_bps, "rate_bps")
    return _round(Decimal(net_minor) * rate_bps / 10_000)


def tax_in_gross(gross_minor: int, rate_bps: int) -> int:
    """Tax contained in a tax-inclusive amount (EU-style VAT-included prices)."""
    _require_int(gross_minor, "gross_minor")
    _require_int(rate_bps, "rate_bps")
    return _round(Decimal(gross_minor) * rate_bps / (10_000 + rate_bps))


def format_minor(amount_minor: int, currency: Currency) -> str:
    exp = MINOR_UNIT_EXPONENT[currency]
    return f"{Decimal(amount_minor).scaleb(-exp):,.{exp}f} {currency}"

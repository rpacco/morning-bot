"""
Deterministic checks run on every post text before it is delivered for approval
(the "Revisor").

Errors are problems that must be fixed before posting (e.g. a "nan" that leaked
from pandas into the text). Warnings are things worth a look but not wrong.
Both are shown at the top of the Telegram message; nothing is blocked, because
a human always reviews and posts by hand.
"""
import re
from dataclasses import dataclass, field

# X counts most characters as 1 and others (emoji, CJK...) as 2; free accounts
# get 280 weighted characters per post, Premium accounts up to 25,000.
X_FREE_LIMIT = 280

# Values that only show up when a number failed to compute.
_BAD_VALUE = re.compile(r"(?<![\w.])(nan|inf|none|null)(?!\w)", re.IGNORECASE)
# f-string or .format() placeholders left unfilled, e.g. "{name}".
_PLACEHOLDER = re.compile(r"\{[^{}\s]*\}")

_ZERO_WIDTH = {0xFE0F, 0x200D}


@dataclass
class ReviewResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def x_weighted_length(text: str) -> int:
    """Approximate X's weighted character count (twitter-text v3 ranges)."""
    total = 0
    for ch in text:
        cp = ord(ch)
        if cp in _ZERO_WIDTH:
            continue
        if cp <= 4351 or 8192 <= cp <= 8205 or 8208 <= cp <= 8223 or 8242 <= cp <= 8247:
            total += 1
        else:
            total += 2
    return total


def review_post_text(text: str) -> ReviewResult:
    """Return the problems found in a post text."""
    result = ReviewResult()

    if not text or not text.strip():
        result.errors.append("Texto vazio.")
        return result

    bad_values = sorted({m.group(1).lower() for m in _BAD_VALUE.finditer(text)})
    if bad_values:
        result.errors.append(
            "Valor inválido no texto: " + ", ".join(f'"{v}"' for v in bad_values)
            + " (algum número não foi calculado)."
        )

    placeholders = sorted(set(_PLACEHOLDER.findall(text)))
    if placeholders:
        result.errors.append("Variável não preenchida: " + ", ".join(placeholders) + ".")

    length = x_weighted_length(text)
    if length > X_FREE_LIMIT:
        result.warnings.append(
            f"~{length} caracteres: acima de {X_FREE_LIMIT}, só cabe inteiro com X Premium."
        )

    return result

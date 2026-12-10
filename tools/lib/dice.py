"""True-random D&D 5.5e dice expression engine with transparent formulas."""

from __future__ import annotations

import random
import re
from typing import Any

DICE_TOKEN_RE = re.compile(r"([+-]?)\s*(?:(\d*)d(\d+)|(\d+))", re.IGNORECASE)


def ability_mod(score: int) -> int:
    return (int(score) - 10) // 2


def roll_d20(modifier: int = 0, advantage: bool = False, disadvantage: bool = False, rng: random.Random | None = None) -> dict[str, Any]:
    r = rng or random.SystemRandom()
    # Advantage and disadvantage cancel out per 5.5e rules.
    if advantage and disadvantage:
        advantage = False
        disadvantage = False
    if advantage or disadvantage:
        rolls = [r.randint(1, 20), r.randint(1, 20)]
        chosen = max(rolls) if advantage else min(rolls)
        mode = "優勢" if advantage else "劣勢"
        raw_str = f"d20{mode}({rolls[0]}, {rolls[1]} → 取 {chosen})"
    else:
        chosen = r.randint(1, 20)
        rolls = [chosen]
        mode = "常規"
        raw_str = f"d20({chosen})"
    total = chosen + modifier
    mod_str = f"{modifier:+d}" if modifier != 0 else "+0"
    return {
        "rolls": rolls,
        "natural": chosen,
        "modifier": modifier,
        "total": total,
        "mode": mode,
        "is_nat20": chosen == 20,
        "is_nat1": chosen == 1,
        "formula": f"{raw_str} {mod_str} = {total}",
    }


def roll_expr(expr: str, crit: bool = False, maximize: bool = False, rng: random.Random | None = None) -> dict[str, Any]:
    """Evaluate dice expressions like '2d8+4+1d6', supporting crit doubling and maximize."""
    r = rng or random.SystemRandom()
    cleaned = expr.strip().replace(" ", "")
    if not cleaned:
        raise ValueError("Empty dice expression")

    pos = 0
    total = 0
    parts_desc: list[str] = []
    terms: list[dict[str, Any]] = []

    for m in DICE_TOKEN_RE.finditer(cleaned):
        if m.start() != pos:
            raise ValueError(f"Invalid dice expression syntax near '{cleaned[pos:]}'")
        pos = m.end()
        sign_str, count_str, sides_str, const_str = m.groups()
        sign = -1 if sign_str == "-" else 1

        if sides_str is not None:
            base_count = int(count_str) if count_str else 1
            count = base_count * 2 if crit else base_count
            sides = int(sides_str)
            if sides <= 0 or count <= 0:
                raise ValueError(f"Invalid die {count}d{sides}")
            rolls = [sides] * count if maximize else [r.randint(1, sides) for _ in range(count)]
            subtotal = sign * sum(rolls)
            total += subtotal
            prefix = "-" if sign < 0 else ("+" if parts_desc else "")
            tag = "[極大]" if maximize else ""
            parts_desc.append(f"{prefix}{count}d{sides}{tag}({'+'.join(map(str, rolls))})")
            terms.append({"type": "dice", "sign": sign, "count": count, "sides": sides, "rolls": rolls, "subtotal": subtotal})
        else:
            val = int(const_str)
            subtotal = sign * val
            total += subtotal
            prefix = "-" if sign < 0 else ("+" if parts_desc else "")
            parts_desc.append(f"{prefix}{val}")
            terms.append({"type": "const", "sign": sign, "value": val, "subtotal": subtotal})

    if pos != len(cleaned):
        raise ValueError(f"Invalid trailing token in dice expression: '{cleaned[pos:]}'")

    return {
        "expression": expr,
        "crit": crit,
        "maximize": maximize,
        "total": total,
        "terms": terms,
        "formula": f"{' '.join(parts_desc)} = {total}",
    }


def roll_d100(rng: random.Random | None = None) -> int:
    r = rng or random.SystemRandom()
    return r.randint(1, 100)

"""Per-order instructions: cutlery, a note for the kitchen, a delivery note, and a stricter diet for this order.

The text is stored and shown as data. It never changes a rule. A diet for this order can only be STRICTER
than the profile diet (a veg user may ask for jain; a veg user may not ask for non-veg).
"""
import re

from app.services.accounts import DIETS
from app.services.errors import RuleError

MAX_NOTE = 200
STRICTNESS = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean_note(value: object, field: str) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise RuleError(f"{field} must be text of at most {MAX_NOTE} characters.")
    text = " ".join(CONTROL.sub(" ", value).split())
    if len(text) > MAX_NOTE:
        raise RuleError(f"{field} is too long ({len(text)} characters). Use at most {MAX_NOTE}.")
    return text


def clean_instructions(profile_diet: str, cutlery: object = True, food_note: object = "",
                       delivery_note: object = "", diet_for_this_order: object = None) -> dict:
    if not isinstance(cutlery, bool):
        raise RuleError("cutlery must be true or false.")
    diet = None
    if diet_for_this_order is not None:
        if diet_for_this_order not in DIETS:
            raise RuleError(f"diet_for_this_order must be one of: {', '.join(DIETS)}.")
        if STRICTNESS[diet_for_this_order] < STRICTNESS.get(profile_diet, 0):
            raise RuleError(f"diet_for_this_order can only be as strict as your {profile_diet} diet or stricter. "
                            "Change your diet in your profile if it really changed.")
        diet = diet_for_this_order if diet_for_this_order != profile_diet else None
    return {"cutlery": cutlery, "food_note": clean_note(food_note, "food_note"),
            "delivery_note": clean_note(delivery_note, "delivery_note"), "diet_override": diet}

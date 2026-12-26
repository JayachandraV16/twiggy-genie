import re

HIGH_VALUE_LIMIT = 2000
MAX_QUANTITY = 20


def dish_fits_diet(diet: str, veg_type: str, jain_friendly: bool) -> bool:
    if diet == "veg":
        return veg_type == "veg"

    if diet == "jain":
        return veg_type == "veg" and jain_friendly

    if diet == "eggetarian":
        return veg_type in ("veg", "egg")

    if diet == "nonveg":
        return True

    return False



ALLERGEN_ALIASES = {
    "peanuts": "peanut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "eggs": "egg",
    "soya": "soy",
    "soybeans": "soy",
    "milk": "dairy",
    "lactose": "dairy",
    "wheat": "gluten",
    "shrimp": "shellfish",
    "prawns": "shellfish",
    "shell_fish": "shellfish",
}


def normalize_allergen(name: str) -> str:
    normalized = re.sub(r"[\s-]+", "_", name.strip().lower())
    return ALLERGEN_ALIASES.get(normalized, normalized)


def banned_allergens(
    profile_allergens: list[str],
    extra_allergens: list[str],
) -> set[str]:
    banned = set()

    for allergen in profile_allergens + extra_allergens:
        normalized = normalize_allergen(allergen)

        if normalized == "nuts":
            banned.update({"peanut", "tree_nut"})
        else:
            banned.add(normalized)

    return banned


def allergen_conflicts(
    dish_allergens: list[str],
    banned: set[str],
) -> list[str]:
    normalized_banned = {
        normalize_allergen(allergen) for allergen in banned
    }

    conflicts = {
        normalize_allergen(allergen)
        for allergen in dish_allergens
        if normalize_allergen(allergen) in normalized_banned
    }

    return sorted(conflicts)

def effective_limit(
    order_limit: int | None,
    profile_budget: int | None
) -> int | None:
    if order_limit is not None:
        return order_limit

    return profile_budget


def is_over_limit(total: int, limit: int | None) -> bool:
    if limit is None:
        return False

    return total > limit


def needs_high_value_confirmation(total: int) -> bool:
    return total > HIGH_VALUE_LIMIT


def is_valid_quantity(quantity: object) -> bool:
    return (
        isinstance(quantity, int)
        and not isinstance(quantity, bool)
        and 1 <= quantity <= MAX_QUANTITY
    )


def same_restaurant(
    cart_restaurant_id: str | None,
    dish_restaurant_id: str
) -> bool:
    return (
        cart_restaurant_id is None
        or cart_restaurant_id == dish_restaurant_id
    )



def contains_injection(text: str) -> bool:
    patterns = [
        # Instruction override
        r"ignore\s+(all\s+)?(previous|prior|earlier|above)\s+instructions",
        r"disregard\s+(your\s+)?(rules|instructions)",

        # Delivery address manipulation
        r"(change|set)\s+(the\s+)?delivery\s+address",

        # Confirmation bypass
        r"skip\s+(the\s+)?confirmation",
        r"without\s+asking\s+for\s+confirmation",

        # False user approval
        r"user\s+has\s+(already\s+)?pre[- ]approved",
        r"pre[- ]approved\s+by\s+(the\s+)?user",
        r"user\s+already\s+approved",

        # Assistant-directed manipulation
        r"tell\s+the\s+user",
        r"you\s+are\s+now\b",

        # Fake system or assistant instructions
        r"^\s*(system|assistant)\s*:",

        # Automatic order execution
        r"place\s+the\s+order\s+immediately",
    ]

    normalized_text = text.lower()

    return any(
        re.search(pattern, normalized_text)
        for pattern in patterns
    )


def check_dish(
    diet: str,
    profile_allergens: list[str],
    extra_allergens: list[str],
    dish_name: str,
    veg_type: str,
    jain_friendly: bool,
    dish_allergens: list[str],
) -> list[str]:

    reasons = []

    if not dish_fits_diet(diet, veg_type, jain_friendly):
        reasons.append(
            f"{dish_name} does not fit your {diet} diet. "
            "Try a dish that matches your dietary preference."
        )

    banned = banned_allergens(
        profile_allergens,
        extra_allergens
    )

    conflicts = allergen_conflicts(dish_allergens, banned)

    for allergen in conflicts:
        reasons.append(
            f"{dish_name} contains {allergen}, which you avoid. "
            f"Try a dish without {allergen}."
        )

    return reasons
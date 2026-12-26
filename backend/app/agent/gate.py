"""The confirmation gate. Pure code, no network. The model never decides that the user said yes.

State is one `Pending` object per user: it is made when preview_order succeeds, and it records
how many clear "yes" messages the user sent after that preview.
"""
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from app.services.timeutil import now_utc, to_utc

# The whole message must be one of these (after we remove case, punctuation and spaces).
# "yes but make it two" is NOT in the list, so it is not a yes.
YES_PHRASES = {
    "yes", "y", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "confirmed", "proceed",
    "go ahead", "do it", "place it", "place order", "place the order", "order it",
    "yes please", "yes confirm", "yes proceed", "yes go ahead", "yes do it",
    "yes place it", "yes place order", "yes place the order", "yes order it",
    "looks good", "yes looks good", "haan", "ha",
    # Hinglish (Hindi in Roman letters)
    "haan ji", "haanji", "ji haan", "haan haan", "haan kar do", "haan karo", "haan bilkul", "bilkul", "kar do", "karo",
    "theek hai", "thik hai", "theek hai kar do", "thik hai kar do", "haan theek hai", "haan thik hai", "pakka", "haan pakka",
    # Hindi (Devanagari). Both spellings of the nasal sign are listed.
    "हाँ", "हां", "हा", "जी हाँ", "जी हां", "हाँ जी", "हां जी", "हाँ हाँ", "हां हां", "हाँ कर दो", "हां कर दो",
    "हाँ करो", "हां करो", "हाँ बिल्कुल", "हां बिल्कुल", "बिल्कुल", "कर दो", "करो", "ठीक है", "हाँ ठीक है", "हां ठीक है",
}


@dataclass
class Pending:
    confirmation_id: str
    expires_at: datetime  # UTC
    high_value: bool  # the server said the total is above the limit
    yes_count: int = 0  # clear yes messages sent AFTER this preview


@dataclass
class Decision:
    allowed: bool
    reason: str = ""  # shown to the model when blocked
    args: dict | None = None  # the arguments that must be used when allowed


def is_clear_yes(text: str) -> bool:
    """True only if the whole message is a short plain yes, in English, Hinglish or Hindi.

    Only Latin letters and Devanagari letters are kept. Emoji, punctuation and other scripts become spaces.
    A digit is different: "yes, 2 please" must not become "yes please", so any message with a digit is not a yes.
    """
    text = unicodedata.normalize("NFC", text).lower().replace("'", "").replace("\u2019", "")
    if any(ch.isdigit() for ch in text):
        return False
    cleaned = re.sub(r"[^a-z\u0900-\u0963\u0966-\u097f\s]", " ", text)  # \u0964 and \u0965 are the full stops
    return " ".join(cleaned.split()) in YES_PHRASES


def on_user_message(pending: Pending | None, text: str) -> Pending | None:
    """A clear yes counts. Any other message cancels the preview: the user must see a new one."""
    if pending is None:
        return None
    if is_clear_yes(text):
        pending.yes_count += 1
        return pending
    return None


def on_tool_result(pending: Pending | None, tool: str, result: dict | None, ok: bool) -> Pending | None:
    """Update the state after a tool call. `result` is the tool's structured output."""
    if not ok:
        return pending
    if tool == "preview_order" and result:
        return Pending(
            confirmation_id=result["confirmation_id"],
            expires_at=to_utc(datetime.fromisoformat(result["expires_at"])),
            high_value=bool(result.get("requires_high_value_confirmation")),
        )
    if tool in ("add_to_cart", "update_cart_item", "place_order"):
        return None  # the cart changed or the order is done: the old preview is stale
    return pending


def check_place_order(pending: Pending | None, now: datetime | None = None) -> Decision:
    """May place_order run now? If yes, the arguments come from our state, not from the model."""
    if pending is None:
        return Decision(False, "Blocked: the user has not seen a preview. Call preview_order, show it, "
                               "and ask the user to confirm.")
    if now_utc(now) >= pending.expires_at:
        return Decision(False, "Blocked: the preview expired. Call preview_order again and ask the user to confirm.")
    if pending.yes_count < 1:
        return Decision(False, "Blocked: the user has not said yes to this preview. Show it and ask for a plain yes.")
    if pending.high_value and pending.yes_count < 2:
        return Decision(False, "Blocked: the total is above Rs 2000. Tell the user the total and ask them "
                               "to confirm once more with a plain yes.")
    return Decision(True, args={"confirmation_id": pending.confirmation_id, "confirm_high_value": pending.high_value})

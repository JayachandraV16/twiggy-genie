class RuleError(Exception):
    """A business rule blocked the action. The message says what was blocked and what to try."""

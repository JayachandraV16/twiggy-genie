import pytest

from app.database import get_db


def test_the_real_database_is_refused_in_tests():
    with pytest.raises(RuntimeError, match="real database"):
        next(get_db())

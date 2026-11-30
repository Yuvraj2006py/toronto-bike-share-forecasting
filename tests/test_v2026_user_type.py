"""Unit tests for User_Type canonicalization."""

from src.v2026.user_type import canonicalize_user_type


def test_canonicalize_zip_labels() -> None:
    assert canonicalize_user_type("Member") == "Member"
    assert canonicalize_user_type("Casual") == "Casual"


def test_canonicalize_poc_casual_member() -> None:
    assert canonicalize_user_type("Casual Member") == "Casual"


def test_canonicalize_annual_member() -> None:
    assert canonicalize_user_type("Annual Member") == "Member"


def test_canonicalize_empty() -> None:
    assert canonicalize_user_type(None) is None
    assert canonicalize_user_type("") is None

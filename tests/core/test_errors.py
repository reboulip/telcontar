"""Structured errors: the code set is pinned, the wire shape round-trips."""

from __future__ import annotations

from telcontar.core.errors import ErrorCode, TctError

# Codes are additive. Adding one means editing this list on purpose; removing or renaming
# one breaks every client that switches on it.
PINNED_CODES = {
    "kb_not_found",
    "path_outside_base",
    "profile_validation",
    "plan_not_approved",
    "approval_required",
    "budget_exceeded",
    "egress_blocked",
    "model_unavailable",
    "job_running",
    "not_supported",
    "plan_not_found",
    "job_not_found",
    "plan_already_applied",
    "migration_required",
    "invalid_argument",
    "internal",
    "kb_exists",
    "kb_invalid",
    "kb_read_only",
    "path_exists",
    "config_invalid",
    "keyring_unavailable",
    "daemon_unavailable",
    "policy_locked",
    "update_failed",
    "write_refused",
}


def test_error_code_set_is_pinned() -> None:
    assert {code.value for code in ErrorCode} == PINNED_CODES


def test_code_value_equals_member_name() -> None:
    assert all(code.name == code.value for code in ErrorCode)


def test_wire_shape_round_trips() -> None:
    error = TctError(ErrorCode.path_outside_base, "outside", "stay inside", {"reason": "dotdot"})
    wire = error.to_dict()
    assert wire == {
        "code": "path_outside_base",
        "message": "outside",
        "hint": "stay inside",
        "data": {"reason": "dotdot"},
    }
    rebuilt = TctError.from_dict(wire)
    assert rebuilt.code == ErrorCode.path_outside_base
    assert (rebuilt.message, rebuilt.hint, rebuilt.data) == (
        "outside",
        "stay inside",
        {"reason": "dotdot"},
    )


def test_data_is_left_out_when_none() -> None:
    assert "data" not in TctError(ErrorCode.internal, "boom").to_dict()


def test_string_code_becomes_the_enum_member() -> None:
    error = TctError("job_running", "busy")
    assert error.code is ErrorCode.job_running


def test_unknown_code_from_a_newer_peer_is_kept() -> None:
    error = TctError.from_dict({"code": "brand_new_code", "message": "x"})
    assert error.code == "brand_new_code"
    assert error.to_dict()["code"] == "brand_new_code"


def test_message_is_the_exception_text() -> None:
    assert str(TctError(ErrorCode.internal, "boom")) == "boom"

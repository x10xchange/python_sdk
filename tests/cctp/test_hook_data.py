import pytest
from eth_abi import decode as abi_decode
from hamcrest import assert_that, equal_to

from x10.cctp.hook_data import (
    address_to_bytes32,
    encode_cctp_deposit_hook_data,
    encode_cctp_forward_frame,
    encode_hook_frame,
    encode_perp_deposit_frame,
)
from x10.errors import ValidationError


def test_encode_cctp_forward_frame():
    frame = encode_cctp_forward_frame()

    assert_that(len(frame), equal_to(32))
    assert_that(frame[:12], equal_to(b"cctp-forward"))
    assert_that(frame[12:24], equal_to(b"\x00" * 12))
    assert_that(frame[24:28], equal_to(bytes.fromhex("00000001")))
    assert_that(frame[28:32], equal_to(bytes.fromhex("00000000")))


def test_encode_perp_deposit_frame():
    depositor = "0x1234567890abcdef1234567890abcdef12345678"
    frame = encode_perp_deposit_frame(42, depositor)

    assert_that(len(frame), equal_to(96))
    assert_that(frame[:12], equal_to(b"perp-deposit"))
    assert_that(frame[12:24], equal_to(b"\x00" * 12))
    assert_that(frame[24:28], equal_to(bytes.fromhex("00000001")))
    assert_that(frame[28:32], equal_to(bytes.fromhex("00000040")))

    decoded_position_id, decoded_depositor = abi_decode(["uint32", "address"], frame[32:96])
    assert_that(decoded_position_id, equal_to(42))
    assert_that(decoded_depositor.lower(), equal_to(depositor.lower()))


def test_encode_cctp_deposit_hook_data():
    depositor = "0xabcdef0123456789abcdef0123456789abcdef01"
    hook_data = encode_cctp_deposit_hook_data(100_001, depositor)
    raw = bytes.fromhex(hook_data[2:])

    assert_that(hook_data.startswith("0x"), equal_to(True))
    assert_that(len(raw), equal_to(128))
    assert_that(raw[:32], equal_to(encode_cctp_forward_frame()))
    assert_that(raw[32:128], equal_to(encode_perp_deposit_frame(100_001, depositor)))


def test_address_to_bytes32():
    result = address_to_bytes32("0x9999999999999999999999999999999999999999")

    assert_that(len(result), equal_to(32))
    assert_that(
        "0x" + result.hex(),
        equal_to("0x0000000000000000000000009999999999999999999999999999999999999999"),
    )


def test_invalid_hook_inputs_raise_validation_error():
    depositor = "0x1234567890abcdef1234567890abcdef12345678"

    with pytest.raises(ValidationError):
        encode_hook_frame("", 1, b"")

    with pytest.raises(ValidationError):
        encode_hook_frame("a" * 25, 1, b"")

    with pytest.raises(ValidationError):
        encode_hook_frame("non-ascii-\u00e9", 1, b"")

    with pytest.raises(ValidationError):
        encode_hook_frame("ok", -1, b"")

    with pytest.raises(ValidationError):
        encode_perp_deposit_frame(-1, depositor)

    with pytest.raises(ValidationError):
        encode_perp_deposit_frame(0x1_0000_0000, depositor)

    with pytest.raises(ValidationError):
        encode_perp_deposit_frame(True, depositor)

    with pytest.raises(ValidationError):
        encode_perp_deposit_frame(1, "not-an-address")

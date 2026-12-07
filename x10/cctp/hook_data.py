import struct

from eth_abi import encode as abi_encode
from eth_utils import to_checksum_address

from x10.errors import ValidationError

HOOK_NAME_BYTES = 24
HOOK_VERSION = 1
MAX_UINT32 = 0xFFFF_FFFF

CCTP_FORWARD_HOOK_NAME = "cctp-forward"
PERP_DEPOSIT_HOOK_NAME = "perp-deposit"


def _checksum_address(address: str) -> str:
    try:
        return to_checksum_address(address)
    except ValueError as exc:
        raise ValidationError(f"Invalid EVM address: {address}") from exc


def encode_hook_frame(name: str, version: int, payload: bytes) -> bytes:
    try:
        name_bytes = name.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValidationError(f"Hook name must be ASCII: {name!r}") from exc

    if len(name_bytes) == 0 or len(name_bytes) > HOOK_NAME_BYTES:
        raise ValidationError(f'Hook name "{name}" must be 1..{HOOK_NAME_BYTES} ASCII bytes')

    if isinstance(version, bool) or not isinstance(version, int) or version < 0 or version > MAX_UINT32:
        raise ValidationError(f"Invalid hook version: {version}")

    payload_len = len(payload)
    if payload_len > MAX_UINT32:
        raise ValidationError(f"Hook payload too large: {payload_len}")

    name_field = name_bytes.ljust(HOOK_NAME_BYTES, b"\x00")
    return name_field + struct.pack(">II", version, payload_len) + payload


def encode_cctp_forward_frame() -> bytes:
    return encode_hook_frame(CCTP_FORWARD_HOOK_NAME, HOOK_VERSION, b"")


def encode_perp_deposit_frame(position_id: int, depositor: str) -> bytes:
    if isinstance(position_id, bool) or not isinstance(position_id, int) or position_id < 0 or position_id > MAX_UINT32:
        raise ValidationError(f"position_id must be a uint32, received: {position_id}")

    checksummed_depositor = _checksum_address(depositor)
    payload = abi_encode(["uint32", "address"], [position_id, checksummed_depositor])
    return encode_hook_frame(PERP_DEPOSIT_HOOK_NAME, HOOK_VERSION, payload)


def encode_cctp_deposit_hook_data(position_id: int, depositor: str) -> str:
    raw = encode_cctp_forward_frame() + encode_perp_deposit_frame(position_id, depositor)
    return "0x" + raw.hex()


def address_to_bytes32(address: str) -> bytes:
    checksummed = _checksum_address(address)
    raw_address = bytes.fromhex(checksummed[2:])
    return raw_address.rjust(32, b"\x00")

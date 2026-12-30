from decimal import Decimal
from typing import Optional

from strenum import StrEnum

from x10.models.base import X10BaseModel


class CctpProtocol(StrEnum):
    CCTP_V2 = "CCTP_V2"
    CCTPX = "CCTPX"


class CctpTransferSpeed(StrEnum):
    FAST = "FAST"
    STANDARD = "STANDARD"


class IrisMessageState(StrEnum):
    PENDING = "PENDING"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class CctpChainInfoModel(X10BaseModel):
    chain: str
    domain_id: int
    evm_chain_id: int


class CctpDepositRouteModel(X10BaseModel):
    chain: str
    domain_id: int
    evm_chain_id: int
    token_address: str
    spender_address: str


class CctpWithdrawalRoutesModel(X10BaseModel):
    owner_paid: bool
    chains: list[str]


class CctpAssetInfoModel(X10BaseModel):
    asset_id: int
    name: str
    symbol: str
    arc_address: str
    protocol: CctpProtocol
    token_id: Optional[str] = None
    decimals: int
    deposit_routes: list[CctpDepositRouteModel]
    withdrawal_routes: CctpWithdrawalRoutesModel


class CctpInfoModel(X10BaseModel):
    iris_base_url: str
    arc_domain: int
    deposit_receiver: Optional[str] = None
    token_messenger_with_fees: str
    cross_chain_token_service: str
    chains: list[CctpChainInfoModel]
    assets: list[CctpAssetInfoModel]


class CctpDepositQuoteModel(X10BaseModel):
    protocol: CctpProtocol
    chain: str
    evm_chain_id: int
    source_domain: int
    destination_domain: int
    token_address: str
    spender_address: str
    signed_quote: str
    fee_total_units: int
    fee_token: str
    fee_token_usd: Optional[Decimal] = None
    burn_amount_units: int
    receive_amount_units: int
    approval_required_units: int
    native_fee_value: int
    transfer_speed: CctpTransferSpeed
    pre_finality: bool
    expires_at_ms: int
    hook_data: str


class EvmTransactionCallModel(X10BaseModel):
    chain_id: int
    to: str
    data: str
    value: int = 0


class CctpDepositTransactionsModel(X10BaseModel):
    quote: CctpDepositQuoteModel
    approve_tx: EvmTransactionCallModel
    deposit_tx: EvmTransactionCallModel


class CctpDepositResultModel(X10BaseModel):
    tx_hash: str
    approval_tx_hash: Optional[str] = None
    source_domain: int
    quote: CctpDepositQuoteModel


class CctpWithdrawalFeeModel(X10BaseModel):
    chain: str
    asset_symbol: str
    protocol: CctpProtocol
    fee_usd: Decimal
    fee_wei: int


class IrisMessageStatusModel(X10BaseModel):
    state: IrisMessageState
    forward_state: Optional[str] = None

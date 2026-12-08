# Migration Guide

## Unreleased (CCTP deposits & withdrawals)

- Migrated deposits and withdrawals to Circle CCTP V2 / CCTPx routes (EVM wallets only):
  - Removed legacy Rhino bridge helpers (`AccountModule.get_bridge_config`, `AccountModule.get_bridge_quote`,
    `AccountModule.commit_bridge_quote`) and `x10.models.bridge`.
  - `AccountModule.withdraw` now requires an EVM-wallet client and a supported CCTP/Arc `chain_id` (no default
    `"STRK"`, no `stark_address`, and no `quote_id` parameter). Starknet withdrawals are no longer supported.
    Withdrawals validate routes against `GET /api/v1/info/cctp` and send the asset's actual symbol (previously
    hardcoded to `"USD"`).
  - Added `InfoModule.get_cctp_info` (`GET /api/v1/info/cctp`), `AccountModule.get_withdrawal_fee`,
    `AccountModule.get_deposit_quote`, `AccountModule.prepare_deposit`, `AccountModule.deposit`, and
    `AccountModule.get_deposit_status`, backed by `x10.models.cctp` and `x10.cctp`.
  - Replaced `examples/cases/account/withdrawal_bridged.py` and `withdrawal_starknet.py` with
    `withdrawal_cctp.py` and `deposit_cctp.py`.

## 2.6.0 -> 2.7.0

- The `rfq_start_price` argument of `RestApiClient.place_order`, `BlockingTradingClient.create_and_place_order`
  and `create_order_object` has been replaced with `rfq: CreateOrderRfqModel` (`x10.models.order`), which carries
  `start_price` and the new `max_reprice_steps`. `NewOrderModel.rfq_start_price` has been replaced with `NewOrderModel.rfq`.
- `RestApiClient.place_order` has a new `order_type` parameter (default `OrderType.LIMIT`) right after `taker_fee`.
  Callers passing `post_only` or later arguments positionally must switch to keyword arguments.
- `DEFAULT_TAKER_FEE` (`x10.signing.order_object`), used by `create_order_object` when `taker_fee` is not passed,
  has changed from 5 bps (`0.0005`) to 5.5 bps (`0.00055`). Order hashes and signatures for such orders change accordingly.
- `AccountModule.get_fees` now returns `taker_fee_rate` as 5.5 bps (`0.00055`) for every market, regardless of the
  value returned by the API. `maker_fee_rate` and `builder_fee_rate` are returned unchanged.

## 2.0.0 -> 2.3.0

- `Config` dataclass has been renamed to `ClientConfig` and moved to `x10.core.client_config`.
  All client constructors now accept `ClientConfig` in their type signatures.
- `EndpointsConfig` has a new required field `api_base_order_management_url` (if you construct a custom config directly).
- New `EnvConfig` dataclass in `x10.core.env_config`. It reads all credentials from environment variables.
- The legacy `Asset` dataclass (`x10.models.asset.Asset`) has been deleted (replaced with `SettlementAsset`).
- `HumanReadableAmount` in `x10.core.amount` has been renamed to `InternalAmount`.

## 1.4.x -> 2.0.0 (new project structure)

- `x10.perpetual.trading_client.PerpetualTradingClient` has been replaced with
`x10.clients.rest.RestApiClient` (client has the same interface but new name reflects its purpose better).
- Leftover models were migrated to `x10.models.*`.
- Most of the dataclasses are immutable now.
- `markets_info` module has been merged into `info` module.
- `x10.perpetual.stream_client.PerpetualStreamClient` has been replaced with
  `x10.clients.stream.StreamClient` (same interface, renamed to match the `RestApiClient` naming convention).
- `UserClient` replaced by `OnboardingClient`, which accepts an account address and a sign-message callback instead of a raw L1 private key.
- `onboard_subaccount` error handling has changed. Previously, it silently recovered an existing sub-account (HTTP 409) by fetching it from `get_accounts()`. Now it raises `ValidationError` on conflict. Handle duplicates explicitly if you relied on the automatic recovery.
- Signing-related modules have been extracted from `x10.perpetual` into a dedicated `x10.signing` package. The old paths no longer exist — there are no backwards-compatible re-exports.
- `x10.perpetual.orderbook` has moved to `x10.tools.orderbook`.
- `x10.perpetual.simple_client.simple_trading_client.BlockingTradingClient` has moved to `x10.clients.blocking.BlockingTradingClient`. The class is also re-exported from `x10.clients.blocking` directly for convenience (aligned with other clients).
- Fixes https://github.com/x10xchange/python_sdk/issues/99.

---

## 1.3.x -> 1.4.0

- All data models have been moved from submodules under `x10/perpetual/*` and
`x10/utils/model.py` into a single, dedicated `x10.models` package. A small number of
classes were also renamed to follow the consistent `*Model` suffix convention.
- `StarkPerpetualAccount` (previously in `x10.perpetual.accounts`) has moved to `x10.core.stark_account`.
- The package now ships a `py.typed` marker (PEP 561), so mypy will now type-check against
the SDK's inline annotations by default.
- `x10.perpetual.configuration` has been **deleted**. All config types and pre-built instances now live in `x10.config`.
- `TESTNET_CONFIG` and `MAINNET_CONFIG` are now instances of the new `Config` dataclass (groups URLs, singing settings, defaults).
- Market names constants have been removed from `x10.config`. Define market name strings inline in your own code.

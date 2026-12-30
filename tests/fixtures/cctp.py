from x10.models.cctp import (
    CctpAssetInfoModel,
    CctpChainInfoModel,
    CctpDepositRouteModel,
    CctpInfoModel,
    CctpProtocol,
    CctpWithdrawalRoutesModel,
)


def create_cctp_info(*, iris_base_url: str = "https://iris-api.circle.com", deposit_receiver: str | None = None):
    receiver = "0xC3C059961d65e6142021f8856c6F67C2002e2903" if deposit_receiver is None else deposit_receiver
    return CctpInfoModel(
        iris_base_url=iris_base_url,
        arc_domain=26,
        deposit_receiver=receiver,
        token_messenger_with_fees="0x71f54F818671cD0D7ea140Da213e5C8b5C92a408",
        cross_chain_token_service="0x431871229103b780868f8C6BB820cd16ECf942BC",
        chains=[
            CctpChainInfoModel(chain="ETH", domain_id=0, evm_chain_id=1),
            CctpChainInfoModel(chain="AVALANCHE", domain_id=1, evm_chain_id=43114),
            CctpChainInfoModel(chain="ARB", domain_id=3, evm_chain_id=42161),
            CctpChainInfoModel(chain="BASE", domain_id=6, evm_chain_id=8453),
            CctpChainInfoModel(chain="POLYGON", domain_id=7, evm_chain_id=137),
        ],
        assets=[
            CctpAssetInfoModel(
                asset_id=1,
                name="USD",
                symbol="USD",
                arc_address="0x3600000000000000000000000000000000000000",
                protocol=CctpProtocol.CCTP_V2,
                token_id=None,
                decimals=6,
                deposit_routes=[
                    CctpDepositRouteModel(
                        chain="ETH",
                        domain_id=0,
                        evm_chain_id=1,
                        token_address="0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48",
                        spender_address="0x71f54F818671cD0D7ea140Da213e5C8b5C92a408",
                    ),
                    CctpDepositRouteModel(
                        chain="AVALANCHE",
                        domain_id=1,
                        evm_chain_id=43114,
                        token_address="0xB97EF9Ef8734C71904D8002F8b6Bc66Dd9c48a6E",
                        spender_address="0x71f54F818671cD0D7ea140Da213e5C8b5C92a408",
                    ),
                    CctpDepositRouteModel(
                        chain="ARB",
                        domain_id=3,
                        evm_chain_id=42161,
                        token_address="0xaf88d065e77c8cC2239327C5EDb3A432268e5831",
                        spender_address="0x71f54F818671cD0D7ea140Da213e5C8b5C92a408",
                    ),
                ],
                withdrawal_routes=CctpWithdrawalRoutesModel(
                    owner_paid=True,
                    chains=["ARC", "ETH", "AVALANCHE", "ARB", "BASE", "POLYGON"],
                ),
            ),
            CctpAssetInfoModel(
                asset_id=134,
                name="ETHSPOT",
                symbol="ETHSPOT",
                arc_address="0x128cC466B61f542da60c70e3aA11c10e19B84EDB",
                protocol=CctpProtocol.CCTPX,
                token_id="0x5c2cf12eccf48ab63313169ce192dc00af7c37a58bbc546ba4becf54df4962ea",
                decimals=18,
                deposit_routes=[
                    CctpDepositRouteModel(
                        chain="ETH",
                        domain_id=0,
                        evm_chain_id=1,
                        token_address="0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
                        spender_address="0x8b86d0a92d779bbcc3208a98df0ab1926b3ac4dd",
                    ),
                ],
                withdrawal_routes=CctpWithdrawalRoutesModel(
                    owner_paid=True,
                    chains=["ARC", "ETH"],
                ),
            ),
            CctpAssetInfoModel(
                asset_id=428,
                name="XTENSPOT",
                symbol="XTENSPOT",
                arc_address="0x10DEDcBc9601aeC2A941EDbB4D13FcA7Fc820f38",
                protocol=CctpProtocol.CCTPX,
                token_id="0xf5508b0ed1c86d093c3313e0b473c2d13a54f3c9512be439721a95fd4b765bbe",
                decimals=6,
                deposit_routes=[
                    CctpDepositRouteModel(
                        chain="ETH",
                        domain_id=0,
                        evm_chain_id=1,
                        token_address="0x10dedcbc9601aec2a941edbb4d13fca7fc820f38",
                        spender_address="0xa201f9015204d5578fa811faa84a1870e6a1b563",
                    ),
                ],
                withdrawal_routes=CctpWithdrawalRoutesModel(
                    owner_paid=True,
                    chains=["ARC", "ETH", "ARB"],
                ),
            ),
        ],
    )

"""Bot registry. To add a bot: write adapters/<bot>.py (subclass BotAdapter)
and append an instance here. The views pick it up with no other change."""
from .oanda import (OandaAdapter, OandaV2Adapter, OandaV3Adapter, OandaV4Adapter, PATrendTracerAdapter,
                    PATrendTracerV2Adapter, PATrendTracerV3Adapter, OrbBotAdapter, SupertrendAdapter,
                    MdsSupertrendAdapter, OrbBotV2Adapter, SuperTrendV2Adapter)

BOTS = [
    OandaAdapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    OandaV2Adapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    OandaV3Adapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    OandaV4Adapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    PATrendTracerAdapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    PATrendTracerV2Adapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    PATrendTracerV3Adapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    OrbBotAdapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    OrbBotV2Adapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    SupertrendAdapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    MdsSupertrendAdapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
    SuperTrendV2Adapter(r'C:\Projects\AI-Trading\WTA-Oanda'),
]

BY_ID = {b.id: b for b in BOTS}

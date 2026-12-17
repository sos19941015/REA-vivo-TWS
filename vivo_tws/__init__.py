"""vivo TWS Companion for Windows — Reverse-engineered Qualcomm GAIA / vivo 0x001B client."""

__version__ = "1.0.0"

from .gaia import GaiaAckStatus, GaiaPacket, GaiaStreamParser, VENDOR_QUALCOMM, VENDOR_VIVO
from .commands import (
    AncDepth,
    AudioEffect,
    ChargeState,
    DoubleClickAction,
    DualDevice,
    EarState,
    FeatureId,
    HqCodec,
    LongPressAction,
    NoiseMode,
    SpatialAudioMode,
    TransparentEffect,
    TriplePressAction,
    VivoCommand,
    VolumeSlideMode,
)
from .models import ModelDatabase, TwsModelConfig
from .client import VivoTwsClient, EarbudState

__all__ = [
    "__version__",
    "GaiaAckStatus",
    "GaiaPacket",
    "GaiaStreamParser",
    "VENDOR_QUALCOMM",
    "VENDOR_VIVO",
    "AncDepth",
    "AudioEffect",
    "ChargeState",
    "DoubleClickAction",
    "DualDevice",
    "EarState",
    "FeatureId",
    "HqCodec",
    "LongPressAction",
    "NoiseMode",
    "SpatialAudioMode",
    "TransparentEffect",
    "TriplePressAction",
    "VivoCommand",
    "VolumeSlideMode",
    "ModelDatabase",
    "TwsModelConfig",
    "VivoTwsClient",
    "EarbudState",
]

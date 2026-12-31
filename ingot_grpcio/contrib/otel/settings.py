"""The config of the buckets of the duration of a call."""

__all__ = ("GrpcOTelConfigs",)

from ingot_otel import OTelBucketsConfig

from ingot_grpcio.settings.configs import GrpcConfigs


class GrpcOTelConfigs(GrpcConfigs):
    """The configs of the addon with that of the buckets, in seconds."""

    # those the semantic conventions advise
    GRPC_OTEL_DURATION_BUCKETS = OTelBucketsConfig(
        (0.005, 0.01, 0.025, 0.05, 0.075, 0.1, 0.25, 0.5, 0.75, 1, 2.5, 5, 7.5, 10)
    )

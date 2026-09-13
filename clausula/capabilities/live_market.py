"""Read-only projections of an injected market query service."""
from clausula.application.live_market import MarketQueryService
from clausula.domain.live_market import QuoteSnapshot, json_schema, wire
from .registry import CapabilityRegistry, CapabilitySpec, SideEffect, object_schema


def build_market_registry(service: MarketQueryService) -> CapabilityRegistry:
    registry = CapabilityRegistry()
    schema = json_schema(QuoteSnapshot)
    quote_output = {
        'type': 'object', '$defs': schema['$defs'], 'additionalProperties': False,
        'required': ['data', 'metadata', 'error'],
        'properties': {
            'data': {'anyOf': [{'$ref': '#/$defs/QuoteSnapshot'}, {'type': 'null'}]},
            'metadata': {'$ref': '#/$defs/QueryMetadata'},
            'error': {'type': ['string', 'null']},
        },
    }
    registry.register(CapabilitySpec(
        name='market.quote', description='Best-effort public quote with source and freshness evidence.',
        input_schema=object_schema({'symbol': {'type': 'string', 'maxLength': 16},
            'timeout_seconds': {'type': 'integer', 'minimum': 1, 'maximum': 30}, 'max_age_seconds': {'type': 'integer', 'minimum': 0, 'maximum': 86400},
            'provider': {'type': 'string'}}, required=('symbol',)),
        output_schema=quote_output, mode='read', deterministic=False,
        side_effect=SideEffect.EXTERNAL_READ, permissions=('market:read', 'network:read'),
        confirmation_required=False, provenance='Response body hash and distinct event/receive/query times.'),
        lambda **args: service.quote(**args).as_dict())
    registry.register(CapabilitySpec(
        name='market.provider_health', description='Local routing state; not a live reachability probe.',
        input_schema=object_schema(), output_schema={'type': 'array'}, mode='read', deterministic=True,
        side_effect=SideEffect.NONE, permissions=('market:read',), confirmation_required=False,
        provenance='Process-local circuit state.'), lambda: wire(service.provider_health()))
    return registry

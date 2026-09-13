"""Research capability registration shared by clients and the MCP transport."""
from clausula.application.quant_query import QuantQueryService
from .registry import CapabilityRegistry, CapabilitySpec, SideEffect, object_schema


UUID_INPUT = {'type': 'string', 'format': 'uuid', 'maxLength': 36}
PAGING = {'offset': {'type': 'integer', 'minimum': 0},
          'limit': {'type': 'integer', 'minimum': 1, 'maximum': 500}}
FACTOR_INPUT = {'dataset_id': UUID_INPUT, 'symbol': {'type': 'string', 'maxLength': 16},
                'lookback': {'type': 'integer', 'minimum': 2, 'maximum': 252},
                'known_as_of': {'type': 'string', 'format': 'date-time', 'maxLength': 40}}


def register_quant_queries(registry: CapabilityRegistry, service: QuantQueryService):
    entries = [
        ('dataset.list', 'List immutable datasets available to this server; no filesystem paths.',
         PAGING, (), service.list_datasets),
        ('dataset.describe', 'Describe a pinned dataset, coverage, source and retrospective semantics.',
         {'dataset_id': UUID_INPUT}, ('dataset_id',), service.describe_dataset),
        ('factor.list', 'List supported daily reference formulas and window semantics.',
         {}, (), service.list_factors),
        ('factor.history', 'Compute bounded daily factor history from a pinned dataset and symbol.',
         {**FACTOR_INPUT, **PAGING}, ('dataset_id', 'symbol'), service.history),
        ('factor.snapshot', 'Compute latest locally available reference factors from a pinned dataset.',
         FACTOR_INPUT, ('dataset_id', 'symbol'), service.snapshot),
    ]
    for name, description, properties, required, handler in entries:
        registry.register(CapabilitySpec(name=name, description=description,
            input_schema=object_schema(properties, required=required),
            output_schema={'type': 'object'}, mode='read', deterministic=True,
            side_effect=SideEffect.LOCAL_READ, permissions=('quant:read',),
            confirmation_required=False, provenance='Immutable dataset and reference formula identity.'), handler)
    return registry

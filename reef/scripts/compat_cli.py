"""Run the command line of the external SDK suite that compat.py pins, with a newer Python SDK.

Up to version 3.5.0 the SDK gave the schema of a namespace's metadata twice, as `schema_` and as
`schema`. Newer versions give only the first and the suite reads the second, so it is added here.
"""

import runpy

from turbopuffer.types import NamespaceMetadata

dump = NamespaceMetadata.model_dump


def dump_with_schema(metadata, **options):
    """The fields of a namespace's metadata, with the schema under both names."""
    fields = dump(metadata, **options)
    return fields | {"schema": fields["schema_"]} if "schema_" in fields else fields


if __name__ == "__main__":
    NamespaceMetadata.model_dump = dump_with_schema
    runpy.run_module("compat.cli", run_name="__main__", alter_sys=True)

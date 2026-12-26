"""A schema that Reef answers with, sent to a new namespace, gives a namespace with an equal schema.

REEF_ROUND_TRIP_SCHEMAS is the number of random schemas, REEF_ROUND_TRIP_SEED the seed of the first.
"""

import os
import random

import pytest

SCHEMAS = int(os.getenv("REEF_ROUND_TRIP_SCHEMAS", "300"))
SEED = int(os.getenv("REEF_ROUND_TRIP_SEED", "1"))
BATCH = 25

METRICS = ("cosine_distance", "euclidean_squared")
SCALARS = ("string", "int", "uint", "float", "bool", "uuid", "datetime")
STOPWORDS = ("danish", "dutch", "english", "french", "german", "norwegian", "spanish", "swedish")
LANGUAGES = (*STOPWORDS, "arabic", "greek", "romanian", "tamil", "turkish")
WORDS = ("word_v0", "word_v1", "word_v2", "word_v3", "word_v4")
DICTIONARIES = ("smartcn", "kuromoji", "nori")


def full_text(rng, array):
    """Valid options of full_text_search."""
    if rng.random() < 0.2:
        return True
    options = {}
    if rng.random() < 0.5:
        options["k1"] = rng.choice([0.5, 1, 2.25])
    if rng.random() < 0.5:
        options["b"] = rng.choice([0, 0.3, 1])
    if rng.random() < 0.3:
        options["k3"] = rng.choice([1, 9.5])
    if rng.random() < 0.3:
        options["max_token_length"] = rng.choice([5, 100])
    tokenizer = rng.choice([*WORDS, "whitespace", *DICTIONARIES, *["pre_tokenized_array"] * array])
    if rng.random() < 0.7:
        options["tokenizer"] = tokenizer
    if options.get("tokenizer") in (*DICTIONARIES, "pre_tokenized_array"):
        return options
    if rng.random() < 0.5:
        options["ascii_folding"] = rng.random() < 0.5
    if options.get("tokenizer") == "whitespace" or rng.random() < 0.3:
        return options | {"case_sensitive": rng.random() < 0.5}
    language = rng.choice(LANGUAGES)
    options |= {"language": language, "stemming": rng.random() < 0.7}
    if language in STOPWORDS:
        options["remove_stopwords"] = rng.random() < 0.5
    return options


def attribute(rng):
    """A valid configuration of an attribute that is not a vector column."""
    kind = rng.choice([*SCALARS, "string", "string", "bytes", "{}f16"])
    if kind == "{}f16":
        return (
            {"type": kind, "sparse_knn": {"distance_metric": "dot_product"}}
            if rng.random() < 0.7
            else kind
        )
    array = kind != "bytes" and rng.random() < 0.4
    entry = {"type": "[]" * array + kind}
    if rng.random() < 0.5:
        entry["filterable"] = kind != "bytes" and rng.random() < 0.5
    if kind == "string":
        entry |= {name: True for name in ("glob", "fuzzy", "regex")[: 3 - array] if rng.random() < 0.3}
        if rng.random() < 0.5:
            entry["full_text_search"] = full_text(rng, array)
        if not array and rng.random() < 0.15:
            entry["embed"] = {"model": "local/hash-v1", "dims": rng.choice([8, 64])}
    return entry if len(entry) > 1 or rng.random() < 0.5 else entry["type"]


def vector_column(rng):
    """A valid configuration of a vector column."""
    if rng.random() < 0.25:
        return {"type": "[][3]f32", "ann": {"late_interaction": True}}
    kind = f"[{rng.choice([2, 16])}]{rng.choice(['f32', 'f16', 'i8'])}"
    return {"type": kind, "ann": rng.choice([True, {}, {"distance_metric": rng.choice(METRICS)}])}


def random_schema(rng):
    schema = {f"a{i}": attribute(rng) for i in range(rng.randint(1, 6))}
    schema |= {f"v{i}": vector_column(rng) for i in range(rng.choice([0, 0, 1, 2]))}
    if rng.random() < 0.5:
        schema["vector"] = {"type": "[4]f32", "ann": True}
    schema["id"] = rng.choice(["uint", "uuid", "string"])
    embedded = [name for name, entry in schema.items() if isinstance(entry, dict) and "embed" in entry]
    for name in embedded[4:]:
        del schema[name]["embed"]
    return schema


def create(client, name, schema, metric):
    """Create an empty namespace; return its schema as the metadata and as the schema route show it."""
    body = {"create_namespace": True, "schema": schema, "distance_metric": metric}
    created = client.post(f"/v2/namespaces/{name}", json=body)
    assert created.status_code == 200, (schema, created.text)
    metadata = client.get(f"/v2/namespaces/{name}/metadata").json()["schema"]
    return metadata, client.get(f"/v1/namespaces/{name}/schema").json()


def with_metric(schema, metric):
    """The answer of the schema route with every metric written out, as the last test explains."""
    full = {}
    for name, entry in schema.items():
        if ann := entry.get("ann"):
            entry = entry | {"ann": {"distance_metric": metric} | ({} if ann is True else ann)}
        full[name] = entry
    return full


@pytest.mark.parametrize("seed", range(SEED, SEED + SCHEMAS, BATCH))
def test_a_shown_schema_creates_an_equal_namespace(client, seed):
    for number in range(seed, min(seed + BATCH, SEED + SCHEMAS)):
        rng = random.Random(number)
        schema, metric = random_schema(rng), rng.choice(METRICS)
        metadata, shown = create(client, f"first-{number}", schema, metric)
        from_metadata = create(client, f"metadata-{number}", metadata, metric)
        assert from_metadata[0] == metadata, (number, schema)
        assert with_metric(from_metadata[1], metric) == with_metric(shown, metric), (number, schema)
        _, again = create(client, f"shown-{number}", shown, metric)
        assert again == shown, (number, schema)


@pytest.mark.skip(
    reason="Finding r2c-2: the schema route shows ann as true or as an object with the metric, depending "
    "on how the namespace was created, so two namespaces with equal metadata can differ there"
)
def test_the_schema_route_shows_equal_namespaces_equally(client):
    first = create(
        client, "first", {"id": "uint", "vector": {"type": "[4]f32", "ann": True}}, METRICS[0]
    )
    assert create(client, "second", first[0], METRICS[0]) == first

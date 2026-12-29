"""Schema normalization and conversion of wire values to JSON storage values."""

import base64
import binascii
import math
import os
import re
import struct
from copy import deepcopy
from datetime import UTC, datetime
from uuid import UUID

import numpy as np

_SCALARS = {"string", "int", "uint", "float", "uuid", "datetime", "bool", "bytes"}
_TYPES = _SCALARS | {"[]" + kind for kind in _SCALARS - {"bytes"}}
_ID_TYPES = {"string", "uint", "uuid"}
_DENSE = re.compile(r"(?P<multi>\[\])?\[(?P<dims>[1-9][0-9]{0,4})\](?P<dtype>f32|f16|i8)")
_PLAIN_UUIDS = re.compile(r"(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12},)+")
_SETTINGS = {
    "type",
    "ann",
    "filterable",
    "regex",
    "glob",
    "fuzzy",
    "full_text_search",
    "sparse_knn",
    "embed",
}
_FTS_BOOLS = {"case_sensitive", "stemming", "remove_stopwords", "ascii_folding"}
_CJK_TOKENIZERS = {"smartcn", "kuromoji", "nori"}
_TOKENIZERS = (
    {f"word_v{version}" for version in range(5)}
    | _CJK_TOKENIZERS
    | {"whitespace", "pre_tokenized_array"}
)
_LANGUAGES_WITHOUT_STOPWORDS = {"arabic", "greek", "romanian", "tamil", "turkish"}
_LANGUAGES = _LANGUAGES_WITHOUT_STOPWORDS | {
    "danish",
    "dutch",
    "english",
    "finnish",
    "french",
    "german",
    "hungarian",
    "italian",
    "norwegian",
    "portuguese",
    "russian",
    "spanish",
    "swedish",
}
MAX_ATTRIBUTES = 1024
MAX_DIMENSIONS = 10752
TOO_MANY_ATTRIBUTES = f"A namespace can have at most {MAX_ATTRIBUTES} attributes"
_ATTRIBUTE_LIMIT = 8 * 1024 * 1024
_FILTERABLE_STRING_LIMIT = 4096
_DOCUMENT_LIMIT = 64 * 1024 * 1024
_VECTOR_WIDTHS = {"f32": 4, "f16": 2, "i8": 1}
_SCALAR_WIDTHS = {"int": 8, "uint": 8, "float": 8, "datetime": 8, "uuid": 16, "bool": 1}


def type_of(entry):
    return entry.get("type") if isinstance(entry, dict) else entry


def is_vector_type(kind):
    return isinstance(kind, str) and (kind == "{}f16" or _DENSE.fullmatch(kind) is not None)


def _size(value):
    try:
        return len(value.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ValueError("Invalid UTF-8 string") from exc


def _attribute_name(name, *, reserved=False):
    if (
        not isinstance(name, str)
        or not name
        or (name.startswith("$") and not (reserved and name.startswith("$embed_")))
        or _size(name) > 128
    ):
        raise ValueError(f"Invalid attribute name: {name!r}")


def _finite(value):
    if type(value) not in {int, float}:
        raise ValueError("Expected a finite number")
    try:
        value = float(value)
    except OverflowError as exc:
        raise ValueError("Expected a finite number") from exc
    if not math.isfinite(value):
        raise ValueError("Expected a finite number")
    return value


def _full_text(settings, kind):
    if type(settings) is bool:
        return
    if not isinstance(settings, dict):
        raise ValueError("full_text_search must be a boolean or object")
    tokenizer = settings.get("tokenizer", "word_v4")
    if not isinstance(tokenizer, str) or tokenizer not in _TOKENIZERS:
        raise ValueError("Invalid full_text_search tokenizer")
    language = settings.get("language", "english")
    language_free = tokenizer in _CJK_TOKENIZERS or tokenizer == "pre_tokenized_array"
    for key, value in settings.items():
        if key in _FTS_BOOLS and type(value) is bool:
            continue
        if key == "tokenizer":
            continue
        if key == "language" and (
            (language_free and value is None) or (isinstance(value, str) and value in _LANGUAGES)
        ):
            continue
        if key == "max_token_length" and (
            (tokenizer == "pre_tokenized_array" and value is None)
            or (type(value) is int and 1 <= value <= 254)
        ):
            continue
        if key in {"k1", "k3"} and _finite(value) > 0:
            continue
        if key == "b" and 0 <= _finite(value) <= 1:
            continue
        raise ValueError(f"Invalid full_text_search setting: {key}")
    if language_free and settings.get("language") is not None:
        raise ValueError(f"{tokenizer} does not accept a language")
    if tokenizer in _CJK_TOKENIZERS and any(settings.get(key) for key in _FTS_BOOLS):
        raise ValueError(f"{tokenizer} uses its own normalization settings")
    if tokenizer == "pre_tokenized_array" and (
        kind != "[]string" or settings.get("case_sensitive") is False
    ):
        raise ValueError("pre_tokenized_array requires []string and case sensitivity")
    if (tokenizer in {"whitespace", "pre_tokenized_array"} or settings.get("case_sensitive")) and (
        settings.get("stemming") or settings.get("remove_stopwords")
    ):
        raise ValueError("Stemming and stopword removal require a case-insensitive word tokenizer")
    if settings.get("remove_stopwords") and language in _LANGUAGES_WITHOUT_STOPWORDS:
        raise ValueError(f"Stopword removal is unavailable for {language}")


class QuerySchema(dict):
    """A schema with the names of the attributes without a type that documents hold as empty arrays."""

    def __init__(self, schema, untyped):
        super().__init__(schema)
        self.untyped = frozenset(untyped)


def untyped_attributes(schema):
    """Names of the attributes that exist without a type, as far as the schema knows of them."""
    return getattr(schema, "untyped", frozenset())


def _embedding_config(name, value, schema, prior_entry, previous):
    if isinstance(value, str):
        value = {"model": value}
    if not isinstance(value, dict) or set(value) - {"model", "dims", "dtype", "attribute"}:
        raise ValueError(f"Invalid embedding configuration for {name}")
    model = value.get("model")
    if not isinstance(model, str) or not model:
        raise ValueError("An embedding model name is required")

    prior = prior_entry.get("embed")
    if prior is not None and (not isinstance(prior, dict) or prior.get("model") != model):
        raise ValueError("Cannot change an existing embedding configuration")
    default_attribute = f"embed_{name}"
    if prior and isinstance(prior, dict):
        default_attribute = prior.get("attribute", default_attribute)
    if name in previous and prior is None and "attribute" not in value:
        raise ValueError("Embedding an existing field requires a target attribute")
    attribute = value.get("attribute", default_attribute)
    _attribute_name(attribute, reserved=attribute == f"$embed_{name}")
    if attribute in {"id", name}:
        raise ValueError("Embedding requires a separate target vector attribute")
    target_kind = type_of(schema.get(attribute))
    target = _DENSE.fullmatch(target_kind) if target_kind is not None else None
    if target_kind is None and prior is not None:
        raise ValueError(f"Embedding target {attribute} must be an existing vector attribute")
    if target_kind is not None and (not target or target["multi"]):
        raise ValueError(f"Embedding target {attribute} must be a dense vector attribute")

    from .models import model_dims, model_dtype, validate_model_shape

    dims = value.get("dims")
    dtype = value.get("dtype")
    if "dims" not in value:
        dims = int(target["dims"]) if target else model_dims(model)
    if "dtype" not in value:
        dtype = target["dtype"] if target else model_dtype(model)
    validate_model_shape(model, dims, dtype)
    if target and target_kind != f"[{dims}]{dtype}":
        raise ValueError(f"Embedding target {attribute} must have type [{dims}]{dtype}")
    config = {"model": model, "dims": dims, "attribute": attribute}
    if dtype != "f32":
        config["dtype"] = dtype
    if prior is not None and config != prior:
        raise ValueError("Cannot change an existing embedding configuration")
    return config


def _embedding_targets(schema):
    targets = {}
    count = 0
    for entry in schema.values():
        embed = entry.get("embed") if isinstance(entry, dict) else None
        if embed is None:
            continue
        count += 1
        if isinstance(embed, dict) and {"attribute", "dims"} <= set(embed):
            name = embed["attribute"]
            if name in targets:
                raise ValueError(f"More than one embedding uses target {name}")
            targets[name] = f"[{embed['dims']}]{embed.get('dtype', 'f32')}"
    if count > 4:
        raise ValueError("A namespace can have at most 4 embedded attributes")
    return targets


def _default_embeddings(schema):
    for name, entry in schema.items():
        embed = entry.get("embed") if isinstance(entry, dict) else None
        if isinstance(embed, dict) and embed.get("attribute") == f"embed_{name}":
            alias = f"$embed_{name}"
            if _size(alias) <= 128:
                yield alias, embed["attribute"]


def embedding_aliases(schema):
    """Return SDK aliases for default embedded vector attributes."""
    return {alias: target for alias, target in _default_embeddings(schema) if alias not in schema}


def _explicit_ann(ann):
    """The ann setting with an empty object, which leaves every option at its default, as true."""
    return True if ann == {} else ann


def _canonical_ann(ann, metric):
    if ann is True:
        return {"distance_metric": metric}
    if isinstance(ann, dict):
        return {"distance_metric": metric, **ann}
    return ann


def _same_column(one, other, metric):
    """Whether two vector columns have the same settings, however the default metric is written."""
    ann = [_canonical_ann(entry.get("ann"), metric) for entry in (one, other)]
    return ann[0] == ann[1] and {**one, "ann": None} == {**other, "ann": None}


def merge_schema(schema, updates, metric):
    """Apply a schema update while preserving existing types and settings."""
    if not isinstance(updates, dict):
        raise ValueError("schema must be an object")
    result = deepcopy(schema)
    for entry in result.values():
        if isinstance(entry, dict) and "ann" in entry:
            entry["ann"] = _explicit_ann(entry["ann"])
    reserved_targets = (
        set(result)
        | set(embedding_aliases(result))
        | {
            f"$embed_{name}"
            for name, update in updates.items()
            if isinstance(update, dict) and update.get("embed") is not None
        }
    )
    for name, update in updates.items():
        _attribute_name(name, reserved=name in reserved_targets)
        if isinstance(update, str):
            update = {"type": update}
        if isinstance(update, dict) and "drop" in update:
            if set(update) != {"drop"} or update["drop"] is not True or name == "id":
                raise ValueError(f"Invalid drop request for {name}")
            if is_vector_type(type_of(result.get(name))):
                raise ValueError("Vector attributes cannot be dropped")
            result.pop(name, None)
            continue
        if not isinstance(update, dict) or set(update) - _SETTINGS:
            raise ValueError(f"Invalid schema settings for {name}")
        prior = result.get(name, {})
        if "embed" in update and "type" not in update and not prior:
            update = {"type": "string", **update}
        if isinstance(prior, str):
            prior = {"type": prior}
        update = {
            key: value
            for key, value in update.items()
            if value is not None or key not in ("filterable", "full_text_search")
        }
        spec = {**prior, **deepcopy(update)}
        kind = spec.get("type")
        if not isinstance(kind, str) or (kind not in _TYPES and not is_vector_type(kind)):
            raise ValueError(f"Invalid type for attribute {name}: {kind!r}")
        if prior and kind != prior["type"]:
            raise ValueError(
                f"invalid schema update for attribute {name!r}: "
                f"cannot change attribute type from {prior['type']} to {kind}"
            )
        if name == "id" and kind not in _ID_TYPES:
            raise ValueError("id type must be uint, string, or uuid")

        for key in ("filterable", "regex", "glob", "fuzzy"):
            if key in spec and type(spec[key]) is not bool:
                raise ValueError(f"{key} must be a boolean")
        if spec.get("regex") and kind != "string":
            raise ValueError("Regex requires a string field")
        if any(spec.get(key) for key in ("glob", "fuzzy")) and kind not in {
            "string",
            "[]string",
        }:
            raise ValueError("Text filters require string or []string")
        if "full_text_search" in spec:
            _full_text(spec["full_text_search"], kind)
            if spec["full_text_search"] is not False and kind not in {"string", "[]string"}:
                raise ValueError("Full-text search requires string or []string")
            options = _text_options(spec["full_text_search"])
            if options and options == _text_options(prior.get("full_text_search")):
                spec["full_text_search"] = prior["full_text_search"]
        if spec.get("embed") is not None and kind != "string":
            raise ValueError("Native embedding requires a string field")
        if "embed" in update and update["embed"] is None:
            spec.pop("embed", None)
        if "sparse_knn" in spec:
            if kind != "{}f16" or spec["sparse_knn"] != {"distance_metric": "dot_product"}:
                raise ValueError("sparse_knn requires {}f16 and distance_metric=dot_product")
            if prior and prior.get("sparse_knn") != spec["sparse_knn"]:
                raise ValueError("Cannot change sparse_knn on an existing attribute")

        dense = _DENSE.fullmatch(kind)
        if dense:
            if int(dense["dims"]) > MAX_DIMENSIONS or (dense["multi"] and dense["dtype"] != "f32"):
                raise ValueError(f"Unsupported vector type: {kind}")
            default_ann = {"late_interaction": True} if dense["multi"] else True
            spec.setdefault("ann", default_ann)
            ann = spec["ann"] = _explicit_ann(spec["ann"])
            valid_ann = {"distance_metric"} | ({"late_interaction"} if dense["multi"] else set())
            if isinstance(ann, dict):
                if set(ann) - valid_ann or ann.get("distance_metric", metric) not in (
                    "cosine_distance",
                    "euclidean_squared",
                    "dot_product",
                ):
                    raise ValueError("Invalid ann configuration")
                if dense["multi"] and ann.get("late_interaction") is not True:
                    raise ValueError("Vector array indexing requires ann.late_interaction=true")
            elif dense["multi"] and ann is not False:
                raise ValueError("Vector arrays require ann=false or ann={late_interaction:true}")
            elif not dense["multi"] and ann is not True:
                raise ValueError("Dense vectors require ann=true")
            if prior:
                old = prior.get("ann", default_ann)
                if _canonical_ann(old, metric) != _canonical_ann(ann, metric):
                    raise ValueError("Cannot change ann on an existing attribute")
                spec["ann"] = old
        elif "ann" in spec:
            raise ValueError("ann requires a dense vector type")
        supports_filtering = kind != "bytes" and not is_vector_type(kind)
        spec.setdefault(
            "filterable",
            supports_filtering
            and (
                name == "id"
                or not any(
                    key in spec and spec[key] is not False
                    for key in ("full_text_search", "regex", "glob", "fuzzy", "sparse_knn")
                )
            ),
        )
        if spec["filterable"] and not supports_filtering:
            raise ValueError(f"Type {kind} does not support filtering")
        if name == "id" and not spec["filterable"]:
            raise ValueError("id must be filterable")
        if supports_filtering or "filterable" in update or "filterable" in prior or name != "vector":
            result[name] = spec
        else:
            result[name] = {key: value for key, value in spec.items() if key != "filterable"}
    for name, entry in result.items():
        embed = entry.get("embed") if isinstance(entry, dict) else None
        prior = schema.get(name, {})
        if embed is not None and embed != (prior.get("embed") if isinstance(prior, dict) else None):
            entry["embed"] = _embedding_config(
                name, embed, result, prior if isinstance(prior, dict) else {}, schema
            )
    targets = _embedding_targets(result)
    for name, kind in targets.items():
        if name in result and type_of(result[name]) != kind:
            raise ValueError(f"Embedding target {name} must have type {kind}")
        result.setdefault(name, {"type": kind, "ann": True, "filterable": False})
    for alias, target in list(_default_embeddings(result)):
        if alias not in schema and alias in result:
            if not _same_column(result[alias], result[target], metric):
                raise ValueError(f"{alias} must match embedding target {target}")
            del result[alias]
    for name in set(result) - set(schema):
        if name.startswith("$embed_") and name not in targets:
            raise ValueError(f"Invalid reserved attribute name: {name}")
    if len(result) > MAX_ATTRIBUTES:
        raise ValueError(TOO_MANY_ATTRIBUTES)
    if sum(is_vector_type(type_of(entry)) for entry in result.values()) > 8:
        raise ValueError("A namespace can have at most 8 vector attributes")
    return result


def _decode(value):
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, TypeError, binascii.Error) as exc:
        raise ValueError("Invalid base64 encoding") from exc


def _vector_values(value):
    if isinstance(value, str):
        data = _decode(value)
        if len(data) % 4:
            raise ValueError("Base64 vectors must contain little-endian float32 values")
        return [point[0] for point in struct.iter_unpack("<f", data)]
    if not isinstance(value, list):
        raise ValueError("Expected a numeric vector")
    return value


def _precision(value, dtype):
    number = _finite(value)
    if dtype == "i8":
        if not number.is_integer() or not -128 <= number <= 127:
            raise ValueError("i8 vector coordinates must be integers between -128 and 127")
        return int(number)
    fmt = "<e" if dtype == "f16" else "<f"
    try:
        return struct.unpack(fmt, struct.pack(fmt, number))[0]
    except (OverflowError, struct.error) as exc:
        raise ValueError(f"Vector coordinate exceeds {dtype} range") from exc


def _f32_fast(values):
    """Round a list of plain floats through float32 at once, or None to use the per-coordinate path.

    It returns None unless every coordinate is a float and every rounded value is finite. _precision
    then raises the error of the first failing coordinate.
    """
    if not all(type(point) is float for point in values):
        return None
    with np.errstate(over="ignore", invalid="ignore"):
        rounded = np.array(values, dtype=np.float64).astype(np.float32)
    if not np.isfinite(rounded).all():
        return None
    return rounded.tolist()


def _dense_vector(value, dims, dtype):
    values = _vector_values(value)
    if len(values) != dims:
        raise ValueError(f"Expected vector with {dims} dimensions")
    if dtype == "f32" and (fast := _f32_fast(values)) is not None:
        return fast
    return [_precision(point, dtype) for point in values]


def parse_datetime(text, attribute=None):
    """The datetime of an ISO 8601 string; the error names the attribute, if given, and the format."""
    try:
        return datetime.fromisoformat(text)
    except ValueError as exc:
        where = "" if attribute is None else f" for attribute {attribute!r}"
        raise ValueError(f"{exc}{where}: expected a date and time such as 2026-01-31T00:00:00Z") from exc


def plain_uuids(texts):
    """Whether all texts are UUIDs that are written as Reef stores them."""
    joined = ",".join(texts) + ","
    return len(joined) == 37 * len(texts) and _PLAIN_UUIDS.fullmatch(joined) is not None


def _scalar(value, kind, filterable):
    if kind == "string" and isinstance(value, str):
        if _size(value) <= (_FILTERABLE_STRING_LIMIT if filterable else _ATTRIBUTE_LIMIT):
            return value
        raise ValueError("String exceeds attribute size limit")
    if kind == "bool" and type(value) is bool:
        return value
    if kind == "int" and type(value) is int and -(2**63) <= value < 2**63:
        return value
    if kind == "uint" and type(value) is int and 0 <= value < 2**64:
        return value
    if kind == "float":
        return _finite(value)
    if kind == "uuid" and isinstance(value, str):
        return str(UUID(value))
    if kind == "datetime" and isinstance(value, str):
        parsed = parse_datetime(value)
        try:
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Datetime is outside the supported range") from exc
        digits = f"{parsed.microsecond // 1000:03}000000"
        return parsed.replace(tzinfo=None).isoformat(timespec="seconds") + "." + digits + "Z"
    if kind == "bytes" and isinstance(value, str):
        data = _decode(value)
        if len(data) <= _ATTRIBUTE_LIMIT:
            return base64.b64encode(data).decode("ascii")
        raise ValueError("Bytes exceed attribute size limit")
    raise ValueError(f"Expected {kind} value")


def normalize_id(value, schema):
    kind = type_of(schema.get("id"))
    if kind is None:
        kind = "string" if isinstance(value, str) else "uint"
    try:
        normalized = _scalar(value, kind, True)
    except ValueError as exc:
        raise ValueError(f"Expected id type {kind}") from exc
    if isinstance(normalized, str) and _size(normalized) > 64:
        raise ValueError("id must fit in 64 bytes")
    return normalized


def _inferred(value):
    if type(value) is bool:
        return "bool"
    if isinstance(value, str):
        return "string"
    if type(value) is int:
        return "int"
    if type(value) is float:
        return "float"
    if isinstance(value, list):
        if not value:
            return None
        if any(isinstance(item, (list, dict)) for item in value):
            raise ValueError("Nested arrays and objects require an explicit vector type")
        kinds = {_inferred(item) for item in value}
        if kinds <= {"int", "float"}:
            return "[]float" if "float" in kinds else "[]int"
        if len(kinds) == 1 and (kind := next(iter(kinds))) in {"bool", "string"}:
            return "[]" + kind
    raise ValueError("Cannot infer attribute type")


def _normalize_value(value, entry):
    kind = type_of(entry)
    dense = _DENSE.fullmatch(kind)
    if dense:
        dims, dtype = int(dense["dims"]), dense["dtype"]
        if dense["multi"]:
            if not isinstance(value, list):
                raise ValueError("Expected an array of vectors")
            return [_dense_vector(vector, dims, dtype) for vector in value]
        return _dense_vector(value, dims, dtype)
    if kind == "{}f16":
        if not isinstance(value, dict) or len(value) > 4096:
            raise ValueError("Expected a sparse vector with up to 4096 dimensions")
        result = {}
        for key, point in value.items():
            if not isinstance(key, str):
                raise ValueError("Sparse vector dimension names must be strings")
            _size(key)
            result[key] = _precision(point, "f16")
        return result
    filterable = entry.get("filterable", True) if isinstance(entry, dict) else kind != "bytes"
    if kind.startswith("[]"):
        if not isinstance(value, list):
            raise ValueError(f"Expected {kind} array")
        return [_scalar(item, kind[2:], filterable) for item in value]
    return _scalar(value, kind, filterable)


def value_size(value, kind):
    """Return the logical byte size of a normalized attribute value."""
    if value is None or kind is None or (value == [] and not kind.startswith("[")):
        return 0
    if kind == "string":
        return _size(value)
    if kind == "bytes":
        return len(value) // 4 * 3 - value.endswith("=") - value.endswith("==")
    if kind in _SCALAR_WIDTHS:
        return _SCALAR_WIDTHS[kind]
    if kind == "{}f16":
        return sum(_size(key) + 2 for key in value)
    dense = _DENSE.fullmatch(kind)
    if dense:
        width = int(dense["dims"]) * _VECTOR_WIDTHS[dense["dtype"]]
        return width * len(value) if dense["multi"] else width
    if kind.startswith("[]"):
        return sum(value_size(item, kind[2:]) for item in value)
    raise ValueError(f"Unknown attribute type: {kind}")


def validate_strings(name, texts, entry):
    """Raise the error of the first text that is no valid value of the string attribute `name`."""
    for text in texts:
        try:
            _normalize_value(text, entry)
        except ValueError as exc:
            raise ValueError(f"Invalid value for {name}: {exc}") from exc


def validate_filterable_strings(row, fields):
    """Check existing string values when a schema update enables filtering."""
    for name in fields:
        value = row.get(name)
        if value is None:
            continue
        values = value if isinstance(value, list) else (value,)
        if any(_size(item) > _FILTERABLE_STRING_LIMIT for item in values):
            raise ValueError(f"Invalid value for {name}: String exceeds attribute size limit")


def holds_arrays(entry):
    """Whether values of an attribute with this schema entry are arrays of any length."""
    return type_of(entry).startswith("[]")


def without_misplaced_arrays(row, schema):
    """The row with null for each empty array whose attribute has got a type other than an array.

    An empty array is accepted for an attribute without a type and does not give it one.
    """
    misplaced = [
        name
        for name, value in row.items()
        if value == [] and name in schema and not holds_arrays(schema[name])
    ]
    return {**row, **dict.fromkeys(misplaced)} if misplaced else row


def validate_row(row, schema, metric):
    """Validate a whole row and commit inferred types only after success.

    An empty array of an attribute without a type is kept as it is.
    """
    if not isinstance(row, dict) or "id" not in row:
        raise ValueError("Row must be an object containing id")
    if len(row) > 1024:
        raise ValueError("A document can have at most 1024 attributes")
    updates = {}
    normalized = {"id": normalize_id(row["id"], schema)}
    if "id" not in schema:
        updates["id"] = "string" if isinstance(row["id"], str) else "uint"
    for name, value in row.items():
        _attribute_name(name, reserved=name in schema)
        if name == "id":
            continue
        if name in schema or value is None:
            continue
        if name == "vector":
            value = _vector_values(value)
            kind = f"[{len(value)}]f32"
        else:
            kind = _inferred(value)
        if kind is not None:
            updates[name] = kind
    candidate = merge_schema(schema, updates, metric) if updates else schema
    total = _size("id") + value_size(normalized["id"], type_of(candidate.get("id")))
    for name, value in row.items():
        if name == "id":
            continue
        if value is None or name not in candidate:
            normalized[name] = value
        else:
            try:
                value = _normalize_value(value, candidate[name])
                size = value_size(value, type_of(candidate[name]))
                if size > _ATTRIBUTE_LIMIT:
                    raise ValueError("Attribute value exceeds 8 MiB")
                total += _size(name) + size
                if total > _DOCUMENT_LIMIT:
                    raise ValueError("Document exceeds 64 MiB")
                normalized[name] = value
            except ValueError as exc:
                raise ValueError(f"Invalid value for {name}: {exc}") from exc
    schema.update(candidate)
    return normalized


_FTS_DEFAULTS = {
    "tokenizer": "word_v4",
    "case_sensitive": False,
    "language": "english",
    "stemming": False,
    "remove_stopwords": False,
    "ascii_folding": False,
    "max_token_length": 39,
    "k1": 1.2,
    "b": 0.75,
    "k3": 8.0,
}


def _text_options(settings):
    """Every option of a full_text_search setting with its value, or None if the search is off."""
    if settings is False or settings is None:
        return None
    options = {**_FTS_DEFAULTS, **(settings if isinstance(settings, dict) else {})}
    if options["tokenizer"] in _CJK_TOKENIZERS:
        options["language"] = None
    elif options["tokenizer"] == "pre_tokenized_array":
        options.update(language=None, case_sensitive=True, max_token_length=None)
    return options


def public_schema(schema, metric, *, metadata=False):
    """Render attribute settings in the schema or metadata response format."""
    result = {}
    for name, entry in schema.items():
        spec = deepcopy(entry) if isinstance(entry, dict) else {"type": entry}
        if name == "id":
            spec.pop("filterable", None)
        if config := _text_options(spec.pop("full_text_search", None)):
            spec["full_text_search"] = config
        if not metadata:
            if os.getenv("REEF_LEGACY_SCHEMA") == "1":
                spec.pop("sparse_knn", None)
            spec.setdefault("filterable", None)
            spec.setdefault("full_text_search", None)
        if "ann" in spec:
            spec["ann"] = _explicit_ann(spec["ann"])
        ann = spec.get("ann")
        if metadata and ann:
            spec["ann"] = {"distance_metric": metric, **(ann if isinstance(ann, dict) else {})}
        result[name] = spec
    for alias, target in embedding_aliases(schema).items():
        result[alias] = result[target].copy()
    return result

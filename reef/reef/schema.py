"""Schema normalization and conversion of wire values to JSON storage values."""

import base64
import binascii
import math
import re
import struct
from copy import deepcopy
from datetime import UTC, datetime
from uuid import UUID

_SCALARS = {"string", "int", "uint", "float", "uuid", "datetime", "bool", "bytes"}
_TYPES = _SCALARS | {"[]" + kind for kind in _SCALARS - {"bytes"}}
_ID_TYPES = {"string", "uint", "uuid"}
_DENSE = re.compile(r"(?P<multi>\[\])?\[(?P<dims>[1-9][0-9]{0,4})\](?P<dtype>f32|f16|i8)")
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


def _full_text(settings):
    if type(settings) is bool:
        return
    if not isinstance(settings, dict):
        raise ValueError("full_text_search must be a boolean or object")
    for key, value in settings.items():
        if key in _FTS_BOOLS and type(value) is bool:
            continue
        if key in {"tokenizer", "language"} and isinstance(value, str) and value:
            continue
        if key == "max_token_length" and type(value) is int and 1 <= value <= 254:
            continue
        if key in {"k1", "k3"} and _finite(value) > 0:
            continue
        if key == "b" and 0 <= _finite(value) <= 1:
            continue
        raise ValueError(f"Invalid full_text_search setting: {key}")


def _embedding_config(name, value, prior):
    if isinstance(value, str):
        value = {"model": value}
    if not isinstance(value, dict) or set(value) - {"model", "dims", "attribute"}:
        raise ValueError(f"Invalid embedding configuration for {name}")
    model = value.get("model")
    if not isinstance(model, str) or not model:
        raise ValueError("An embedding model name is required")
    if model == "local/hash-v1":
        default_dims = 512
    else:
        from .models import model_dims

        default_dims = model_dims(model)
    dims = value.get("dims", default_dims)
    if type(dims) is not int or not 8 <= dims <= 4096:
        raise ValueError("Embedding dimensions must be an integer between 8 and 4096")
    if model != "local/hash-v1" and dims != default_dims:
        raise ValueError(f"Model {model} requires {default_dims} dimensions")
    attribute = value.get("attribute", f"$embed_{name}")
    _attribute_name(attribute, reserved=attribute == f"$embed_{name}")
    if attribute in {"id", name}:
        raise ValueError("Embedding requires a separate target vector attribute")
    config = {"model": model, "dims": dims, "attribute": attribute}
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
            targets[name] = f"[{embed['dims']}]f32"
    if count > 4:
        raise ValueError("A namespace can have at most 4 embedded attributes")
    return targets


def merge_schema(schema, updates, metric):
    """Apply a schema update while preserving existing types and settings."""
    if not isinstance(updates, dict):
        raise ValueError("schema must be an object")
    result = deepcopy(schema)
    reserved_targets = set(result) | {
        f"$embed_{name}"
        for name, update in updates.items()
        if isinstance(update, dict) and update.get("embed") is not None
    }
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
        spec = {**prior, **deepcopy(update)}
        kind = spec.get("type")
        if not isinstance(kind, str) or (kind not in _TYPES and not is_vector_type(kind)):
            raise ValueError(f"Invalid type for attribute {name}: {kind!r}")
        if prior and kind != prior["type"]:
            raise ValueError(f"Cannot change attribute {name} type from {prior['type']} to {kind}")
        if name == "id" and kind not in _ID_TYPES:
            raise ValueError("id type must be uint, string, or uuid")

        for key in ("filterable", "regex", "glob", "fuzzy"):
            if key in spec and type(spec[key]) is not bool:
                raise ValueError(f"{key} must be a boolean")
        if any(spec.get(key) for key in ("regex", "glob", "fuzzy")) and kind not in {
            "string",
            "[]string",
        }:
            raise ValueError("Text filters require string or []string")
        if "full_text_search" in spec:
            _full_text(spec["full_text_search"])
            if spec["full_text_search"] is not False and kind not in {"string", "[]string"}:
                raise ValueError("Full-text search requires string or []string")
        if spec.get("embed") is not None and kind != "string":
            raise ValueError("Native embedding requires a string field")
        if "embed" in update:
            if update["embed"] is None:
                spec.pop("embed", None)
            elif update["embed"] != prior.get("embed"):
                spec["embed"] = _embedding_config(name, update["embed"], prior.get("embed"))
        if "sparse_knn" in spec:
            if kind != "{}f16" or spec["sparse_knn"] != {"distance_metric": "dot_product"}:
                raise ValueError("sparse_knn requires {}f16 and distance_metric=dot_product")
            if prior and prior.get("sparse_knn") != spec["sparse_knn"]:
                raise ValueError("Cannot change sparse_knn on an existing attribute")

        dense = _DENSE.fullmatch(kind)
        if dense:
            if int(dense["dims"]) > 10752 or (dense["multi"] and dense["dtype"] != "f32"):
                raise ValueError(f"Unsupported vector type: {kind}")
            default_ann = {"late_interaction": True} if dense["multi"] else True
            spec.setdefault("ann", default_ann)
            ann = spec["ann"]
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
            if prior and prior.get("ann", default_ann) != ann:
                raise ValueError("Cannot change ann on an existing attribute")
        elif "ann" in spec:
            raise ValueError("ann requires a dense vector type")
        supports_filtering = kind != "bytes" and not is_vector_type(kind)
        spec.setdefault(
            "filterable",
            supports_filtering
            and not any(
                key in spec and spec[key] is not False
                for key in ("full_text_search", "regex", "glob", "fuzzy", "sparse_knn")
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
    targets = _embedding_targets(result)
    for name, kind in targets.items():
        if name in result and type_of(result[name]) != kind:
            raise ValueError(f"Embedding target {name} must have type {kind}")
        result.setdefault(name, {"type": kind, "ann": True, "filterable": False})
    for name in set(result) - set(schema):
        if name.startswith("$embed_") and name not in targets:
            raise ValueError(f"Invalid reserved attribute name: {name}")
    if len(result) > 1024:
        raise ValueError("A namespace can have at most 1024 attributes")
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


def _dense_vector(value, dims, dtype):
    values = _vector_values(value)
    if len(values) != dims:
        raise ValueError(f"Expected vector with {dims} dimensions")
    return [_precision(point, dtype) for point in values]


def _scalar(value, kind, filterable):
    if kind == "string" and isinstance(value, str):
        if _size(value) <= (4096 if filterable else 8 * 1024 * 1024):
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
        parsed = datetime.fromisoformat(value)
        try:
            if parsed.tzinfo is not None:
                parsed = parsed.astimezone(UTC)
        except OverflowError as exc:
            raise ValueError("Datetime is outside the supported range") from exc
        fraction = re.search(r"[T ]\d{2}:\d{2}:\d{2}[.,](\d+)", value)
        digits = fraction[1][:9].ljust(9, "0") if fraction else f"{parsed.microsecond:06}000"
        return parsed.replace(tzinfo=None).isoformat(timespec="seconds") + "." + digits + "Z"
    if kind == "bytes" and isinstance(value, str):
        data = _decode(value)
        if len(data) <= 8 * 1024 * 1024:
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


def validate_row(row, schema, metric):
    """Validate a whole row and commit inferred types only after success."""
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
    for name, value in row.items():
        if name == "id":
            continue
        if value is None or name not in candidate:
            normalized[name] = value
        else:
            try:
                normalized[name] = _normalize_value(value, candidate[name])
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


def public_schema(schema, metric, *, metadata=False):
    """Render attribute settings in the schema or metadata response format."""
    result = {}
    for name, entry in schema.items():
        spec = deepcopy(entry) if isinstance(entry, dict) else {"type": entry}
        if name == "id":
            spec.pop("filterable", None)
        fts = spec.pop("full_text_search", False)
        if fts is not False and fts is not None:
            spec["full_text_search"] = {**_FTS_DEFAULTS, **(fts if isinstance(fts, dict) else {})}
        if not metadata:
            spec.pop("sparse_knn", None)
            spec.setdefault("filterable", None)
            spec.setdefault("full_text_search", None)
        ann = spec.get("ann")
        if metadata and ann:
            spec["ann"] = {"distance_metric": metric, **(ann if isinstance(ann, dict) else {})}
        result[name] = spec
    return result

"""Rank passages and report matches in the original text's coordinate space."""

import re
from collections import Counter, defaultdict

from .deadline import checked
from .filters import compile_filter
from .ranking import BM25Corpus, BM25Field, rank
from .text import analyze, analyze_words, phrase_spans, tokenize, tokenize_phrase, tokenize_query

_TERMINATORS = frozenset(".!?")
_CLOSERS = frozenset("\"'’”»])")
_CJK_TERMINATORS = frozenset("。！？")
_PARAGRAPH_BREAK = re.compile(r"\r?\n")
_TOKEN_OPERATORS = {"BM25", "ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"}
_TEXT_OPERATORS = _TOKEN_OPERATORS | {"Fuzzy"}


def _run_end(text, position, characters):
    while position < len(text) and text[position] in characters:
        position += 1
    return position


def _sentence_ranges(text):
    """Yield the (start, end) of each sentence in linear time."""
    size = len(text)
    start = 0
    while start < size:
        if text[start] == "\n":
            start += 1
            continue
        position = start + 1
        while position < size and text[position] != "\n":
            if text[position] in _CJK_TERMINATORS:
                position = _run_end(text, position, _CJK_TERMINATORS)
                break
            if text[position] in _TERMINATORS:
                run = _run_end(text, position, _TERMINATORS)
                end = _run_end(text, run, _CLOSERS)
                if end == size or text[end].isspace():
                    position = end
                    break
                position = run
            else:
                position += 1
        yield start, position
        start = position


def _fragment_ranges(text, fragment_by):
    """Yield the (start, end) of each fragment that is not a word."""
    if fragment_by == "none":
        if text:
            yield 0, len(text)
        return
    if fragment_by == "paragraph":
        ranges = []
        start = 0
        for separator in _PARAGRAPH_BREAK.finditer(text):
            ranges.append((start, separator.start()))
            start = separator.end()
        ranges.append((start, len(text)))
    else:
        ranges = _sentence_ranges(text)
    for start, end in ranges:
        fragment = text[start:end]
        if fragment.strip():
            yield start + len(fragment) - len(fragment.lstrip()), start + len(fragment.rstrip())


def _fragment_expression(expression, attribute, clauses):
    if not isinstance(expression, list) or not expression:
        return expression
    name = expression[0]
    if not isinstance(name, str):
        return expression
    if len(expression) in (3, 4) and isinstance(expression[1], str):
        if name in (attribute, "$fragment") and expression[1] in _TEXT_OPERATORS:
            clause = ["$fragment", *expression[1:]]
            clauses.append(clause)
            return clause
        if name == "id":
            return ["$document_id", *expression[1:]]
    if name in {"Sum", "Max", "And", "Or"} and len(expression) == 2 and isinstance(expression[1], list):
        return [name, [_fragment_expression(child, attribute, clauses) for child in expression[1]]]
    child_indexes = {"Product": 2, "Not": 1, "Dist": 1, "Decay": 1, "Saturate": 1}
    child = child_indexes.get(name)
    if name == "Product" and len(expression) == 3 and type(expression[1]) not in (int, float):
        child = 1
    if child is not None and child < len(expression):
        expression = expression.copy()
        expression[child] = _fragment_expression(expression[child], attribute, clauses)
    if expression == ["Attribute", "id"]:
        return ["Attribute", "$document_id"]
    return expression


def _fragments(text, fragment_by, config):
    """Yield (start, end, analyzed tokens or None) of each fragment of a string.

    Words are those of the attribute's analyzer. Their tokens come from the whole string, as some
    analyzers cut or normalize a word in another way when it stands alone.
    """
    if fragment_by == "word":
        yield from ((*span, tokens) for span, tokens in analyze_words(text, config))
    else:
        yield from ((*span, None) for span in _fragment_ranges(text, fragment_by))


def _word_corpus(rows, words, expression, schema):
    """The BM25Corpus of a document's word fragments, given the analyzed tokens of each fragment."""
    from .text_index import _leaves_within

    fields = {}
    for field in {leaf[0] for leaf in _leaves_within(expression)}:
        spec = schema.get(field)
        config = spec.get("full_text_search") if isinstance(spec, dict) else None
        if field == "$fragment":
            counted = [Counter(token[0] for token in tokens) for tokens in words]
        elif config:
            counted = [Counter(tokenize(rows[0].get(field), config))] * len(rows) if rows else []
        else:
            continue
        documents = {row["id"]: found for row, found in zip(rows, counted, strict=True)}
        lengths = {key: found.total() for key, found in documents.items()}
        frequencies = Counter(word for found in counted for word in found)
        fields[field] = BM25Field(sum(lengths.values()), frequencies, documents, lengths)
    return BM25Corpus(len(rows), fields)


def _outermost(spans):
    """The spans without those inside another one, as the parts of a compound word are."""
    kept = []
    for start, end in sorted(set(spans), key=lambda span: (span[0], -span[1])):
        if not kept or end > kept[-1][1]:
            kept.append((start, end))
    return kept


def _token_matcher(operator, term, options, config):
    """A function that returns the spans of a fragment that match, given its analyzed tokens or not."""
    phrase = tokenize_phrase(term, config) if operator == "ContainsTokenSequence" else None
    terms, prefix = tokenize_query(term, config, last_as_prefix=options.get("last_as_prefix", False))
    exact = set(terms)

    def matches(fragment, tokens=None):
        tokens = analyze(fragment, config) if tokens is None else tokens
        if phrase is not None:
            return phrase_spans(tokens, phrase)
        found = {token[0] for token in tokens}
        if operator == "ContainsAllTokens" and (
            exact - found or prefix is not None and not any(token.startswith(prefix) for token in found)
        ):
            return []
        return _outermost(
            (start, end)
            for token, start, end, *_ in tokens
            if token in exact or prefix is not None and token.startswith(prefix)
        )

    return matches


def _edit_distance(term, candidate, maximum):
    """Use a narrow Levenshtein band since Fuzzy allows at most two edits."""
    previous = {i: i for i in range(min(len(candidate), maximum) + 1)}
    outside = maximum + 1
    for i, char in enumerate(term, 1):
        current = {0: i} if i <= maximum else {}
        for j in range(max(1, i - maximum), min(len(candidate), i + maximum) + 1):
            current[j] = min(
                previous.get(j, outside) + 1,
                current.get(j - 1, outside) + 1,
                previous.get(j - 1, outside) + (char != candidate[j - 1]),
            )
        if min(current.values(), default=outside) > maximum:
            return outside
        previous = current
    return previous.get(len(candidate), outside)


def _occurrences(text, term):
    position = text.find(term)
    while position != -1:
        yield position
        position = text.find(term, position + 1)


def _fuzzy_spans(text, term, distance, sensitive):
    """Spans of the text within the distance of the query.

    A substring within d edits keeps at least one of d + 1 disjoint blocks exactly.
    """
    offsets = None
    if not sensitive:
        folded = [char.casefold() for char in text]
        if any(len(part) != 1 for part in folded):
            offsets = [i for i, part in enumerate(folded) for _ in part]
        text, term = "".join(folded), term.casefold()
    size = len(term)
    if not distance:
        ranges = [(start, start + size) for start in _occurrences(text, term)]
    else:
        starts = set()
        for i in range(distance + 1):
            left, right = size * i // (distance + 1), size * (i + 1) // (distance + 1)
            for occurrence in _occurrences(text, term[left:right]):
                center = occurrence - left
                starts.update(range(max(0, center - distance), center + distance + 1))
        ranges = []
        best = None
        for start in sorted(starts):
            candidates = []
            for end in range(start + size - distance, min(len(text), start + size + distance) + 1):
                edits = _edit_distance(term, text[start:end], distance)
                if edits <= distance:
                    candidates.append((edits, abs(end - start - size), start, end))
            if not candidates:
                continue
            candidate = min(candidates)
            if best is not None and start >= best[3]:
                ranges.append(best[2:])
                best = None
            if best is None or candidate < best:
                best = candidate
        if best is not None:
            ranges.append(best[2:])
    if offsets is not None:
        return [(offsets[start], offsets[end - 1] + 1) for start, end in ranges]
    return ranges


def _matcher(clause, schema, offsets):
    name, operator, term, *extra = clause
    options = extra[0] if extra else {}
    if operator != "Fuzzy":
        return _token_matcher(operator, term, options, schema[name].get("full_text_search"))
    predicate = compile_filter(clause, schema)
    if not offsets:
        return lambda text, tokens=None: predicate({name: text})
    threshold = next(
        (
            step["distance"]
            for step in reversed(options["max_edit_distance"])
            if len(term) >= step["min_query_chars"]
        ),
        None,
    )
    return lambda text, tokens=None: (
        _fuzzy_spans(text, term, threshold, options.get("case_sensitive", True))
        if threshold is not None
        else []
    )


def _encoded_offsets(text, offsets, unit):
    if unit == "codepoints":
        return {offset: offset for offset in offsets}
    encoding, width = ("utf-8", 1) if unit == "utf-8" else ("utf-16-le", 2)
    positions = {}
    previous = count = 0
    for offset in sorted(offsets):
        count += len(text[previous:offset].encode(encoding)) // width
        positions[offset] = count
        previous = offset
    return positions


def _results(fragments, strings, unit):
    ranges = defaultdict(set)
    if unit:
        for _, element, start, end, matches in fragments:
            ranges[element].update((start, end))
            for left, right in matches:
                ranges[element].update((start + left, start + right))
    positions = {i: _encoded_offsets(strings[i], offsets, unit) for i, offsets in ranges.items()}
    result = []
    for is_array, element, start, end, matches in fragments:
        hit = {"text": strings[element][start:end]}
        if is_array:
            hit["array_index"] = element
        if unit:
            encoded = positions[element]
            hit["fragment_range"] = [encoded[start], encoded[end]]
            hit["match_ranges"] = [
                [encoded[start + left], encoded[start + right]] for left, right in matches
            ]
        result.append(hit)
    return result


def highlight(rows, expr, default_rank, schema, metric):
    if len(expr) not in (2, 3) or not isinstance(expr[1], str):
        raise ValueError("Highlight requires an attribute name and optional options")
    attribute = expr[1]
    options = expr[2] if len(expr) == 3 else {}
    if not isinstance(options, dict) or set(options) - {
        "fragment_by",
        "include_offsets",
        "fragment_limit",
        "rank_fragments_by",
    }:
        raise ValueError("Invalid Highlight options")
    field = schema.get(attribute)
    field = field if isinstance(field, dict) else {"type": field}
    if field.get("type") not in {"string", "[]string"}:
        raise ValueError("Highlight requires string or []string")
    config = field.get("full_text_search")
    if isinstance(config, dict) and config.get("tokenizer") == "pre_tokenized_array":
        raise ValueError("Highlight does not support pre_tokenized_array")
    fragment_by = options.get("fragment_by", "sentence")
    if fragment_by not in ("word", "sentence", "paragraph", "none"):
        raise ValueError("Invalid Highlight fragment_by")
    unit = options.get("include_offsets")
    if unit not in (None, "codepoints", "utf-8", "utf-16"):
        raise ValueError("Invalid Highlight include_offsets")
    limit = options.get("fragment_limit", 3)
    if type(limit) is not int or not 1 <= limit <= 1024:
        raise ValueError("fragment_limit must be an integer from 1 to 1024")
    clauses = []
    expression = _fragment_expression(options.get("rank_fragments_by", default_rank), attribute, clauses)
    if not clauses:
        raise ValueError("Highlight requires a text ranking expression for the highlighted attribute")
    fragment_schema = schema | {"$fragment": field, "$document_id": schema.get("id", {})}
    rank([], expression, fragment_schema, metric)
    matchers = [_matcher(clause, fragment_schema, unit) for clause in clauses]
    results = {}
    for row in checked(rows, interval=1):
        value = row.get(attribute)
        is_array = isinstance(value, list)
        strings = value if is_array else [value]
        fragments = []
        for element, text in enumerate(strings):
            if isinstance(text, str):
                fragments.extend(
                    (element, *fragment) for fragment in _fragments(text, fragment_by, config)
                )
        fragment_rows = [
            row | {"id": i, "$document_id": row["id"], "$fragment": strings[element][start:end]}
            for i, (element, start, end, _) in enumerate(fragments)
        ]
        corpus = None
        if fragment_by == "word":
            words = [tokens for *_, tokens in fragments]
            corpus = _word_corpus(fragment_rows, words, expression, fragment_schema)
        hits = []
        for hit, _ in rank(fragment_rows, expression, fragment_schema, metric, corpus=corpus):
            text = hit["$fragment"]
            element, start, end, tokens = fragments[hit["id"]]
            if unit:
                matches = sorted({span for match in matchers for span in match(text, tokens)})
                if not matches:
                    continue
            else:
                if not any(match(text, tokens) for match in matchers):
                    continue
                matches = []
            hits.append((is_array, element, start, end, matches))
            if len(hits) >= limit:
                break
        results[row["id"]] = _results(hits, strings, unit)
    return results

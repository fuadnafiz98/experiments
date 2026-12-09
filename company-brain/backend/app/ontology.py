"""Read the materials ontology for display, and measure how the graph is grounded in it."""

from __future__ import annotations

from functools import lru_cache

import rdflib
from rdflib.namespace import OWL, RDF, RDFS

from .settings import settings


def _local(uri) -> str:
    text = str(uri)
    return text.split("#")[-1] if "#" in text else text.rstrip("/").split("/")[-1]


@lru_cache(maxsize=1)
def load(path: str | None = None) -> dict:
    g = rdflib.Graph()
    g.parse(path or str(settings.ontology_file))
    classes = {}
    for c in g.subjects(RDF.type, OWL.Class):
        classes[_local(c)] = {
            "id": _local(c),
            "uri": str(c),
            "parents": sorted(_local(p) for p in g.objects(c, RDFS.subClassOf)),
            "comment": str(next(g.objects(c, RDFS.comment), "")),
        }
    properties = []
    for p in g.subjects(RDF.type, OWL.ObjectProperty):
        properties.append({
            "id": _local(p),
            "domain": [_local(d) for d in g.objects(p, RDFS.domain)],
            "range": [_local(r) for r in g.objects(p, RDFS.range)],
        })
    individuals = []
    class_ids = set(classes)
    prop_ids = {p["id"] for p in properties}
    for s in set(g.subjects(RDF.type, None)):
        types = [_local(t) for t in g.objects(s, RDF.type) if _local(t) in class_ids]
        if not types or _local(s) in class_ids:
            continue
        links = [
            {"property": _local(p), "target": _local(o)}
            for p, o in g.predicate_objects(s)
            if _local(p) in prop_ids
        ]
        individuals.append({"id": _local(s), "uri": str(s), "types": types, "links": links})
    individuals.sort(key=lambda i: (i["types"][0], i["id"]))
    return {
        "file": str(path or settings.ontology_file),
        "triples": len(g),
        "classes": sorted(classes.values(), key=lambda c: c["id"]),
        "properties": sorted(properties, key=lambda p: p["id"]),
        "individuals": individuals,
    }


def grounding(graph: dict) -> dict:
    """Which graph nodes cognee matched to ontology classes or individuals."""
    onto = load()
    by_uri: dict[str, list[dict]] = {}
    for node in graph["nodes"]:
        if node.get("ontology_uri"):
            by_uri.setdefault(node["ontology_uri"], []).append(
                {"label": node["label"], "type": node["type"], "datasets": node["datasets"]})
    entities = [n for n in graph["nodes"] if n["type"] == "Entity"]
    grounded = [n for n in entities if n.get("ontology_uri")]
    return {
        "entities": len(entities),
        "grounded_entities": len(grounded),
        "matched": {_local(uri): nodes for uri, nodes in by_uri.items()},
        "unmatched_examples": sorted({n["label"] for n in entities if not n.get("ontology_uri")})[:40],
        "classes_used": sorted({_local(n["ontology_uri"]) for n in graph["nodes"]
                                if n["type"] == "EntityType" and n.get("ontology_uri")}),
        "ontology_classes": len(onto["classes"]),
    }

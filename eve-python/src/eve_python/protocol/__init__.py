"""eve's wire protocol, stream version 27: pure data and functions, importing nothing of ours.

Port of ``protocol/`` (upstream-eve/packages/eve/src).

- :mod:`.events`: facts and progress records, their builders, catalog, schemas and the stream
  contract checker (``protocol/session-events/``).
- :mod:`.projection`: folding a stream into a view, and selectors (``protocol/session-projection/``;
  the parts the checker needs).
- :mod:`.lines`: stream lines, transport records and NDJSON (``protocol/session-lines.ts``).
- :mod:`.routes` and :mod:`.session_http`: the ``/eve/v1`` routes, headers, bodies and parsers.
- :mod:`.delivery`, :mod:`.cancel_turn`, :mod:`.session_control`, :mod:`.turn_mode`,
  :mod:`.interaction_json`, :mod:`.interaction_options`: small shared shapes.
- :mod:`.schema`: the validator that stands in for zod.
"""

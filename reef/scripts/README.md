# SDK verification

Run from `reef/` with the development requirements installed. Node.js 20.18.1 or later and npm are required for the TypeScript suite. Use the pinned Blowfish checkout described in the [verification guide](../VERIFICATION.md#official-sdk-comparison).

Run both SDK suites and the regression and formal model checks with `scripts/verify.sh /path/to/blowfish`. If you omit the path, the script fetches the pinned checkout.

## TypeScript smoke test

Run this command to exercise the TypeScript SDK on its own.

```sh
python -m scripts.compat_node /path/to/blowfish
```

The runner uses Blowfish's smoke test with `@turbopuffer/turbopuffer` 2.16.0, the version named in `compat_node.py`; Blowfish's npm lockfile supplies the other packages. It checks writes, ANN and BM25 ranking, metadata updates, explicit and automatic polling for namespace copies, and automatic retries after HTTP 429. npm fetches dependencies from its configured registry. The API requests use two loopback Reef instances with temporary SQLite databases and a generated key. Use `--port` to select the first of two consecutive ports if the defaults, 18897 and 18898, are in use.

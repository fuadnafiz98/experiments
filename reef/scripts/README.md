## Official Node SDK smoke test

Install Reef's Python requirements and use Node.js 20.18.1 or later with npm. From the Reef directory, run the smoke test with a Blowfish checkout containing the pinned revision.

```sh
reference="$(mktemp -d)"
git clone https://github.com/Endgame-Labs/blowfish.git "$reference"
python -m scripts.compat_node "$reference"
```

The runner uses Blowfish's smoke test and npm lockfile for `@turbopuffer/turbopuffer` 2.14.0. It checks writes, ANN and BM25 ranking, metadata updates, explicit and automatic polling for namespace copies, and automatic retries after HTTP 429. npm fetches dependencies from its configured registry. The API requests use two loopback Reef instances with temporary SQLite databases and a generated key. Use `--port` to select the first of two consecutive ports if the defaults, 18897 and 18898, are in use.

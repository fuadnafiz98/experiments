# Reef indexed deployment

Run [MIT-licensed Blowfish](https://github.com/Endgame-Labs/blowfish/blob/937ca88c61a84ae0d119417823fb36e24d83bf42/LICENSE) as a standalone turbopuffer-compatible engine with approximate vector indexing, BM25, hybrid ranking, and object storage. The Docker build pins upstream commit `937ca88c61a84ae0d119417823fb36e24d83bf42` (v0.1.188). It needs internet access to build. Search and writes run on your own service.

## Local disk

Run these commands from this directory. Stop the SQLite deployment first if it uses port 8787.

```sh
export REEF_API_KEY="$(openssl rand -hex 32)"
docker compose up --build --wait
export TURBOPUFFER_BASE_URL=http://127.0.0.1:8787
unset TURBOPUFFER_REGION
curl --fail-with-body "$TURBOPUFFER_BASE_URL/" -H "Authorization: Bearer $REEF_API_KEY"
```

Save the generated admin secret in your deployment's secret store. The named Docker volume holds the local data, including project keys. The indexed engine uses its own storage format. Move documents between deployments with API export and reingestion.

Issue a scoped key for your application. Save the returned `token` as `TURBOPUFFER_API_KEY` for the official SDK. The supplied `REEF_API_KEY` has org superadmin privileges.

```sh
curl --fail-with-body -X POST "$TURBOPUFFER_BASE_URL/_blowfish/v1/projects/default/keys" \
  -H "Authorization: Bearer $REEF_API_KEY" \
  --json '{"name":"my-app","kind":"read_write"}'
```

## S3-compatible storage

Create an S3 bucket and choose a dedicated prefix. Supply credentials that allow Blowfish to list, read, write, and delete objects within that location. For a service such as MinIO or R2, also export `BLOWFISH_STORAGE_ENDPOINT` with its endpoint URL. The overlay forwards AWS credentials and an optional session token from the environment.

```sh
export REEF_INDEXED_STORAGE_URL=s3://my-bucket/reef
export BLOWFISH_STORAGE_REGION=us-east-1
docker compose -f compose.yaml -f compose.s3.yaml up --build --wait
```

Changing the storage URL starts the service against a different store. Back up the volume or bucket prefix before upgrades. See the [upstream compatibility table](https://github.com/Endgame-Labs/blowfish/blob/937ca88c61a84ae0d119417823fb36e24d83bf42/README.md#features-and-compatibility) for differences and upstream's pre-1.0 storage guarantees.

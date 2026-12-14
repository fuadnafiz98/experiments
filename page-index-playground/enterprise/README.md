# Document RAG Workbench

Ingest a folder of source documents, ask the same question across four retrieval pipelines, and measure answer quality and source coverage on a labeled benchmark.

## Run the demo

From `page-index-playground`, use Node.js 24 and Python 3.12:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r enterprise/requirements.txt
npm ci
.venv/bin/python -m enterprise.cli fixtures .rag-data
.venv/bin/python -m enterprise.cli ingest .rag-data/files .rag-data/index
RAG_PYTHON="$PWD/.venv/bin/python" npm run dev
```

Open [the workbench](http://localhost:3000/workbench). **Compare** runs real retrieval and links to the PDF page or spreadsheet used. Select a saved case and use **Replay recorded answers** after exporting a benchmark. Set `OPENROUTER_API_KEY` on the server to enable on-demand generation with either free model. The replay works without a key. The holdout table compares only questions answered by every evaluated retriever for each model and shows per-retriever completion counts separately. Live answers request a citation for each join. Recorded benchmark answers retain the prompt that produced them. The regular playground remains available at `/`.

To ingest your own files, place them in a separate folder and choose a new index directory:

```sh
.venv/bin/python -m enterprise.cli ingest ./my-documents ./my-workbench/index
.venv/bin/python -m enterprise.cli ask ./my-workbench/index 'What threshold applies to the production record?'
.venv/bin/python -m enterprise.cli ask ./my-workbench/index 'What threshold applies?' --model ollama:qwen3
RAG_DATA_DIR="$PWD/my-workbench" RAG_SOURCE_DIR="$PWD/my-documents" RAG_PYTHON="$PWD/.venv/bin/python" npm run dev
```

ETL accepts text-layer PDF, XLSX, CSV, Markdown, and plain text. PDFs retain physical page numbers. Tables retain sheet and row ranges with their headers. XLSX extraction reads stored values, so recalculate and save workbooks with formulas before ingestion. OCR, charts, embedded images, and layout reconstruction are outside the current pipeline. Ingest reports file-level errors and publishes a complete index snapshot atomically. Use a private deployment for documents intended for a limited audience. A hosted answer model receives the question and its selected extracts.

## Retrieval methods

| Lane | How it retrieves |
| --- | --- |
| PageIndex sections | Open-source PageIndex builds a Markdown hierarchy over normalized file sections. The local retriever ranks section text with semantic and lexical signals, boosts specific document-name matches, spreads evidence across files, and follows identifiers it discovers. Rare terms from the document text provide a fallback when filenames offer no usable scope. |
| Dense vector | MiniLM embeddings and exact cosine retrieval over overlapping chunk windows. |
| Hybrid multi-hop | Dense and BM25 ranks are fused, then expanded with shared identifiers discovered in the retrieved text. |
| Hybrid with matching scope | The same hybrid vector retriever receives the PageIndex lane’s document-name boost and source diversification. |

PageIndex here is an index and section layout used by a custom hybrid retriever. The PageIndex Cloud service, its visual parser, and the SDK chat agent are separate implementations. The matching-scope control helps separate the benefit of document routing and evidence diversity from the benefit of retrieving PageIndex sections as units.

## Run the benchmark

```sh
.venv/bin/python -m enterprise.cli benchmark .rag-data/index .rag-data/cases.json .rag-data/benchmark --batch-size 12
.venv/bin/python -m enterprise.export .rag-data/benchmark
```

The seeded suite has 30 independent accounts across service operations, freight, energy, and facilities. Each has eight question types for a total of 240 cases over 210 files. Forty-eight cases form the development split. The remaining 192 are held out by account and include direct lookups, version resolution, entity joins, eligibility, rate lookup, calculations across up to six documents, and abstention. Assets share templates and are synthetic.

Each retrieval lane receives the same question. Each answer model sees a maximum of ten passages and 4,600 evidence characters per question, using the same prompt and settings across retrieval lanes. The benchmark batches independent questions to use the free endpoints efficiently. Live workbench questions use single-question calls. Results record correctness, required source recall, correct answers with all required citations, per-query local retrieval time, and provider usage and time per successful batch. A grounded score checks the required source locators. It does not evaluate whether every cited passage independently supports every claim.

Run with `--retrieval-only` for a model-free comparison. Use `--split holdout` for the held-out cases alone and a separate output directory. Successful model responses are journaled and reused on restart. The same output directory can retry missing cases with the same snapshot, case selection, and requested batch size. Use `--retry-batch-size 4` to retry missing answers in smaller batches. Use one benchmark writer per output directory. Exported case traces contain the supplied document extracts. The optional `--citation-chain` flag explicitly requests a citation for every hop. Evaluate it with a fresh output directory.

## Reference results

With Meta Muse Ember, PageIndex sections and the metadata-matched hybrid each answered 192 of 192 held-out cases correctly. Dense vector search answered 165 and the unscoped hybrid answered 174. With NVIDIA Nemotron, on the 183 cases completed by all four methods, PageIndex answered 152, dense vectors 127, and the two hybrid lanes 151 each. Across both models, 1,909 of 1,920 requested case-method runs were scored.

Filename masking reduced evidence recall from 99.3% to 68.3% in both scoped lanes. Routing through rare terms found in the document text recovered recall to 94.9%. On Meta's 24 held-out calculations, requiring a citation for each join improved fully cited answers from 19 to 22 in both scoped lanes. The synthetic workload favors explicit account names and join codes. It shows the impact of routing and prompts on evidence quality.

## Verify the demo claim

Start with a payable-credit case. Open the expected answer and source list, replay both answer models, and inspect how each lane follows the deployment code, approved class, current threshold, incident, rate band and signed invoice. Then compare with the matching-scope baseline. A client can see which documents each method found, which ones it cited, and where a shortcut produced a right value with incomplete evidence.

Generate the client report with `python -m enterprise.report .rag-data/benchmark ./reports`. Use `python -m enterprise.mask_names .rag-data .rag-data/masked` to create the filename sensitivity control, then ingest its files to a separate index and evaluate retrieval on its remapped cases. Use `python -m enterprise.package_demo .rag-data workbench-demo.zip` to package the source files, index and recorded comparisons for another machine.

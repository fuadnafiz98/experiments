# TLA+ verification guide

An explainer of TLA+ formal verification. A live state graph of a bank withdrawal race opens the page, followed by
easy, medium and hard examples (backend, frontend, job queue) and a self-improving agent promotion loop. Each example
shows the real TLC counterexample trace, and the agent loop has a TLAPS proof. A reading guide walks through the bank spec line by line and lists every symbol the specs use.

Built on the [Sodium design system](https://design.how/systems/sodium), retuned to cyan with
[OpenMono](https://github.com/anomalyco/openmono) (SIL OFL 1.1) for all text, and Nucleo Sharp icons from the free
`nucleo-sharp-essential` set. Paragraphs are justified with [fast-justify](https://github.com/aidenybai/fast-justify)
(Knuth-Plass line breaking with English hyphenation).

## Run the page

```bash
npm install
npm run dev
npx eslint -c sodium.eslint.config.mjs .   # Sodium's lint
```

## Check the specs

The specs in `specs/` are the files the page quotes. Each `.cfg` sets the constants and the properties to check.

```bash
curl -LO https://github.com/tlaplus/tlaplus/releases/download/v1.8.0/tla2tools.jar
cd specs
java -cp ../tla2tools.jar tlc2.TLC -workers auto -config SelfImproveBugCAS.cfg SelfImprove.tla
```

The proof needs TLAPS 1.6 (`tlapm --threads 4 SelfImproveProof.tla`).

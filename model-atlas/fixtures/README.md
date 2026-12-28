# Tiny demo checkpoint

`tiny-demo.safetensors` is a 3,168-byte synthetic checkpoint for demonstrating local import. It contains six F32 tensors with 2,592 payload bytes. The shapes resemble one small transformer block and the values come from a sine function. The fixture has no tokenizer or inference configuration.

The largest tensor is `block.0.attn.qkv.weight`. It has shape 24 × 8 and occupies 768 bytes, about 29.63% of the payload.

![The synthetic checkpoint imported into Model Atlas](../../docs/screenshots/model-atlas-tiny-model.png)

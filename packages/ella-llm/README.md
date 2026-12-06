# ella-llm

The model port, two provider adapters, the guard that sits in front of them, model admission and
the run record. Decisions: docs/adr/0030 to 0032 and 0035.

    from ella_llm.gateway import load_config, build_model
    cfg = load_config("llm.toml")                       # base URL, key reference, aliases, budget
    model, deployment = build_model(cfg, "reasoner")
    guarded = GuardedChatModel(model, deployment, Router(registry), scanner=..., budget=...)

Configuration example and field list: the docstring of `ella_llm/gateway.py`. The provider key is
a secret reference (`env://NAME`); a literal key in the file is refused.

## Admission

    python -m ella_llm.admission --config llm.toml --deployment reasoner \
        --store ./data/admission --run-by alice

Needs `ELLA_ADMISSION_KEY_REF` (default `env://ELLA_ADMISSION_KEY`, at least 32 characters). The
report is stored, not enabled. A different person signs it off (`AdmissionRegistry.approve`),
then `enable`. `--quick` runs a sample of each suite.

## Tests

Offline: `pytest packages/ella-llm`. The scripted server (`ella_llm.testing.ScriptedServer`) is an
httpx mock transport that speaks both wire formats, so adapters are tested through real HTTP
encoding. One real call: `pytest -m integration tests/test_llm_real_integration.py`; it skips
without `ANTHROPIC_API_KEY`.

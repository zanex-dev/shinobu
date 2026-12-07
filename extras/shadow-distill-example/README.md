# Shadow distillation (opt-in)

Independent standard-library example using `urllib.request` and a standard
OpenAI-compatible chat-completions endpoint. It is excluded from the core package,
has no entry point, and performs no I/O on import. No background thread is started.

Set `DISTILL_ENDPOINT` to the full `/v1/chat/completions` URL, `DISTILL_MODEL` to
a model supported by your provider, and `DISTILL_API_KEY` through your environment
or secret manager. HTTPS is required except for loopback HTTP endpoints.
Never save real credentials in source, URLs, test fixtures, or notebook outputs.

```python
# Run from this directory with environment variables already configured.
from distill_runner import distill
proposal = distill("An explicitly approved, sanitized excerpt.", idle=True)
# {"memories": [...], "next_intents": [...]}
```

Read boundary: only the supplied excerpt and those three environment variables.
Network boundary: one HTTP request per permitted call, a 30-second timeout,
one fresh system/user message pair, no history, sessions, tools, or retry loop.
The endpoint must support `response_format={"type": "json_object"}`.
Write boundary: no local files, memory store, frozen prefix, or task queue writes.
Returned strings are untrusted proposals for review, never executable instructions.
The remote provider's retention policy remains separate from client statelessness.
Configuration, transport, and JSON errors are raised; nothing silently falls back.

`idle=False` returns None before reading configuration or contacting a provider.
The caller owns idle detection, concurrency, cancellation, quiet hours, and review.
The idle flag is permission for one synchronous call; it does not reserve future
idle time or cancel a request when foreground work resumes.

The public plugin protocol is demonstrated by `ShadowDistillPlugin.register_hooks`:

```python
from distill_runner import ShadowDistillPlugin
plugin = ShadowDistillPlugin()
kernel.attach_plugin("shadow_distill", plugin, respect_disabled=True)
# Emit only from an explicitly scheduled idle worker, never the foreground turn.
results = kernel.hooks.emit("shadow_distill_idle", {"idle": True, "text": "Approved excerpt"})
plugin.close()  # unsubscribe; kernel.close() also invokes plugin.close()
```

`shadow_distill_idle` is an example-specific custom hook: the core does not emit
it automatically. The host receives successful results from `emit`; the public
hook bus logs handler failures. Installing this directory enables nothing.
An independently packaged extension may declare its own `shinobu.plugins` entry
point; no core registry or packaging changes are needed.

From the repository root (mock HTTP only; no credentials or network required):

```sh
python -B -m unittest discover -s extras/shadow-distill-example/tests -v
```

See [workflow boundaries](../../docs/ASYNC_WORKFLOW_PATTERNS.md).

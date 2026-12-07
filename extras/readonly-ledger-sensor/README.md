# Read-only ledger sensor (opt-in)

Independent standard-library example; importing `sensor.py` performs no I/O.
This directory is excluded from the core package and has no automatic registration.
Copy it into your own extension only when you explicitly want local ledger reminders.

The ledger owner creates and writes this generic schema outside the example:

```sql
CREATE TABLE usage_ledger (ts_epoch REAL, usage_ratio REAL);
CREATE INDEX usage_ledger_time ON usage_ledger(ts_epoch);
```

Each row represents one work event. `ts_epoch` is Unix seconds;
`usage_ratio` is the consumed fraction of a generic quota (0–1), or NULL.
Use an existing, trusted database; the sensor never creates a database or schema.

```python
# Run from this directory; choose the database explicitly.
from sensor import LedgerSensor
sensor = LedgerSensor("/path/to/usage.db")
events = sensor()  # list of public bubble event dictionaries
```

Read boundary: one specified database, `?mode=ro`, `PRAGMA query_only=ON`,
a one-second lock timeout, and statistics from the preceding hour only.
Write boundary: no database, file, network, or memory-store writes. The only
state is an in-process 15-minute reminder cooldown. Missing files yield no
events; schema errors propagate to the caller (the core host logs sensor errors).
Use the ledger owner's backup/export procedure if the live database is unsuitable
for read-only access; this example does not copy or repair a database.

Quota reminders require a sample no older than five minutes with at least 90%
consumed. Work reminders require at least three events in **each** of twelve
five-minute intervals. Old/future samples and invalid quota values do not trigger
quota reminders. The heuristic describes activity, not health or productivity.

For explicit public-plugin integration, load this module in your own extension
and call `kernel.attach_plugin("readonly_ledger", sensor, respect_disabled=True)`
before constructing the heartbeat host. `register_sensors(kernel)` returns
the public sensor mapping; the heartbeat consumes the returned bubble dictionaries.
The example requests quiet-hours handling and does not opt into cloud forwarding.
If you distribute an extension, declare its `shinobu.plugins` entry point in
that extension's own package, never in the core package.

From the repository root:

```sh
python -B -m unittest discover -s extras/readonly-ledger-sensor/tests -v
```

See [workflow boundaries](../../docs/ASYNC_WORKFLOW_PATTERNS.md).

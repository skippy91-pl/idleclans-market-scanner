Warning: content was declared with const; use let for reassignable variables.
# Ładownia Replay fixtures

`scenarios.json` contains synthetic snapshots for F1–F9 from Issue #242. No row is a capture from IdleClans. The fixture deliberately mixes BID books, ASK observations and volume-weighted bucket averages so the runner can compare Baseline and Candidate without treating unlike values as accuracy labels.

`manifest.json` pins the SHA-256 digest, source type, schema version and fixture purpose. Replay is offline, reads only these files and writes only the requested report file (or stdout). It does not open SQLite, call the network, invoke a subprocess or send notifications.

Timestamps use UTC ISO-8601. `available_at` is when a bucket became observable; replay excludes buckets that were not yet available at the snapshot decision time.

# Offline replay fixtures

`synthetic_market_snapshot.json` is a synthetic smoke fixture, not an export from the live API and not market history.

The fixture deliberately includes accepted and rejected cases to exercise the current scanner filters. The replay runner computes SHA-256 from the exact input bytes and records it in the report. Do not relabel this fixture as historical or use its output to tune ranking thresholds.

A real replay requires a permitted, timestamped data series with lowest sell price, daily average price, 7-day average, volume and the applicable tax rate. Missing fields must remain missing; do not silently interpolate them.

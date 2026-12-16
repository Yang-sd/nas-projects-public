# Locator performance smoke

The fixture at `scripts/performance-smoke.html` creates 2,000 repeated rows and
inspects the same badge 50 times through the real locator engine. It runs with
the system Chrome binary and has no npm or network dependency:

```bash
'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' \
  --headless --disable-gpu --no-sandbox --allow-file-access-from-files \
  --dump-dom 'file:///Users/exampleuser/Documents/Codex/api-studio-devtools/scripts/performance-smoke.html'
```

Observed on 2026-08-21: `unique=true`, 3 ranked candidates,
`averageMs=129.950`, `maxMs=191.400`, with the recommended locator emitted as
XPath. This is a regression smoke, not a product-wide performance guarantee;
the fixture and machine must be kept constant when comparing runs.

# Third-party assets

Ideas 2.0 has no third-party Python or JavaScript runtime package dependency.
The browser loads only these allowlisted presentation assets:

| Asset | Source | License |
| --- | --- | --- |
| Lucide icons | `https://unpkg.com/lucide@1.31.0/dist/umd/lucide.min.js` | ISC |
| DM Sans | Google Fonts | SIL Open Font License 1.1 |
| Noto Sans SC | Google Fonts | SIL Open Font License 1.1 |

`scripts/security_scan.py` fails the quality pipeline when it sees an unknown
external asset, undeclared Python dependency, tracked `.env`, private key, or a
high-confidence provider token. Skill versions and permissions remain governed
by the separate Skill Registry supply-chain checks.

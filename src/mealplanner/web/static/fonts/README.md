# Bricolage Grotesque (self-hosted font)

The app's one font, served from `/static/fonts/` (ADR 0036). Two static Latin WOFF2 files, one per weight.

- Source: the Fontsource package `@fontsource/bricolage-grotesque`, version 6.0.2. Upstream: https://github.com/ateliertriay/bricolage
- Licence: SIL Open Font License 1.1, in `OFL.txt` (copied unchanged from the package).
- Files, taken unchanged from the package's `files/bricolage-grotesque-latin-<weight>-normal.woff2` and renamed:

| File | Bytes | SHA-256 |
|---|---|---|
| `bricolage-grotesque-400.woff2` | 24,520 | `9f110a546c028d07572b40ec175c4dea9581ed517c150e6082becb969d74291c` |
| `bricolage-grotesque-700.woff2` | 24,256 | `4dad7d05ee30410632b073659a5305c98ec18a9162e29b5de66d7144d8252abe` |

Budget (ADR 0036 Decision 3): each file at most 40 KB and the two together at most 80 KB. Total here: 48,776 bytes.

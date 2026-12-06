# Vendored files

The page loads nothing from a CDN (PRD §8). Each file here is a byte-for-byte copy from a pinned release.

| File | Source | sha256 |
|---|---|---|
| `chart-4.6.1.umd.min.js` | Chart.js 4.6.1, `dist/chart.umd.min.js` from the npm tarball `https://registry.npmjs.org/chart.js/-/chart.js-4.6.1.tgz` | `87364cc2b2a76a6684929e7d6b80b18a897794db38400caff1fcf1791c6925d2` |
| `chart.js-LICENSE.md` | `LICENSE.md` from the same tarball (MIT) | |

The tarball's sha256 is `9345dacdf4bb4c5d40321f4b9aafab6fe676d37a534fc0bc2d17c4c4e29c4f00`, and its sha512 matched the registry's `integrity` field when it was downloaded.

To check the copy: `shasum -a 256 site/vendor/chart-4.6.1.umd.min.js`.

# Pinned ISO 4217 alphabetic codes

The artifact contains only the sorted, deduplicated three-letter code designations
from SIX List One (current currencies/funds) and List Three (historical currencies/
funds), excluding XTS and XXX. It contains 305 codes. It does not reproduce the
XML, country names, currency descriptions, numeric codes, minor units or withdrawal
date tables. No runtime network access, fallback catalog or automatic update.

Packaged-artifact SHA-256:
`819793910b2c8dc345402c0f10e10441195c56c36d2496538e701339e2dc14d2`.
The loader checks this pinned digest before parsing, so valid-JSON corruption also
fails closed. Update the reviewed loader pin alongside any reviewed data update.

Retrieved 2026-10-08 UTC (2026-10-07 local execution date).

| Official source | Published | Raw-source SHA-256 |
| --- | --- | --- |
| [List One XML](https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-one.xml) | 2026-09-17 | `33139b438657d1cee116ba737807ea71d19d6de4b90f799a09c56f0cc6a1b0ff` |
| [List Three XML](https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-three.xml) | 2026-01-01 | `98fde2423cdb916dd59dcf5fe96222edad8fa198d865c1c83dbc464b9cc52387` |

[SIX](https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html)
identifies itself as the maintenance agency and provides the lists without charge.
[ISO's code-use statement](https://www.iso.org/iso-4217-currency-codes.html) permits
free-of-charge use of currency code designations. The narrow artifact uses those
designations, not a redistributed copy of SIX/ISO publications or website prose.
SIX's [general website terms](https://www.six-group.com/en/services/legal/terms-and-conditions/terms-of-use.html)
reserve rights in website materials; no permission to redistribute those materials
is asserted. Do not add the original downloads or broader tables without reviewing
their applicable terms.

To update: retrieve both official XML files in temporary storage, record source
hashes/publication versions, parse every Ccy element, verify exact ASCII [A-Z]{3},
take the sorted unique union minus XTS/XXX, review the complete delta and update
the pinned packaging tests. Updates are reviewed data changes, never remote policy.
Historical codes have no withdrawal-date restriction here. Catalog membership does
not imply FX, account types, rounding or currency-specific monetary precision.

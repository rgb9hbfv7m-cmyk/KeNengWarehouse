# Changelog

## V3.2.2

- Retain zero-quantity stock balance rows as the material's last/current location.
- Keep one material record and one current location per normalized SKU.
- Restore zero-stock location hints during migration from V3.2.1 movement history.
- Transfer an existing balance when inbound or Excel import changes the current location; retain audit movements.
- Show zero-stock materials in the desktop inventory list and Excel export, while mobile positive-stock detail remains unchanged.
- Update regression tests for outbound-to-zero, re-inbound to the remembered location, Excel imports, duplicate material/location cleanup, and V3.2.1 data recovery.

## V3.2.1

- Remove stale zero-stock balance locations from active inventory results.
- Standardize quantity display and storage to two decimal places.
- Retain historical movement records and support zero-quantity mobile location adjustment.

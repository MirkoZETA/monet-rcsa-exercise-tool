# GUI licensing

Use this guide if you receive, modify or redistribute MONet GUI and need to
identify which files the GUI license covers and what to review before
redistribution.

The original MONet GUI contributions included in this repository are licensed under **GPL-3.0-only**. The applicable license text is provided in [LICENSE](LICENSE).

The licensing scope covers the following components:

| Components | License |
| --- | --- |
| GUI application source code under `gui/src/monet_gui` | GPL-3.0-only |
| GUI build and packaging helpers under `gui/packaging` | GPL-3.0-only |
| GUI-specific documentation | GPL-3.0-only |
| Root `backend_contract.json` and `backend_contract.schema.json` introduced for GUI integration | GPL-3.0-only |

The root-level placement of the contract and schema does not change the license of the existing backend components.

## Existing backend components

Existing backend source code, Docker/build files and backend documentation retain their original MIT license. This GUI licensing statement does not modify, replace or extend that license.

The GUI communicates with the separately distributed Dockerized backend through CLI execution and report files. The backend C++ source is not incorporated into the GUI executable.

Backend topology data is not included in GUI source or runtime packages. Required topology resources are extracted from the separately distributed backend image and cached locally. The GUI license does not grant any rights to redistribute backend topology data; those rights remain separate from the GUI license.

## Third-party components

Third-party Python packages, Qt components, native libraries and other dependencies retain their respective licenses and copyright notices. The GPL-3.0-only license applied to original GUI contributions does not relicense third-party components.

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for the dependency and resource inventory.

## Source distribution

The distributed GUI source includes the application implementation, contract
and schema interfaces, required resources, documentation and build and
installation scripts. Retain the existing backend license files and third-party
copyright notices when redistributing the combined repository.

## Binary distribution

Source-code licensing and binary redistribution are separate matters.

Before distributing frozen application binaries, the applicable third-party license obligations, required notices, corresponding source materials and replacement/rebuild instructions must be reviewed.

The build-time notice collector generates an inventory of selected dependencies and available license texts. This inventory is not a legal compliance certification or automatic approval for binary redistribution.

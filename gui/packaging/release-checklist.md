# MONet GUI binary release checklist

This checklist is for maintainers and distributors preparing a binary release.
Use it before distributing a bundle to check its platform behavior, build
evidence, notices and corresponding source. The [native build guide](README.md)
describes the workflow and the files it produces.

- Validate `report-sha256.json` for each target. Record the source commit, working
  tree status, dependency locks, build tools, runtime and compile-time Qt versions,
  native file hashes, and the archived binary checksum. Retain the original notices
  and review `legal-inventory.json` and `release-gaps.json`.
- Match each distributed component to its applicable notices, licence and exception
  texts, source, patches, and build configuration. Verify exact Qt wheel provenance
  and identify Linux distribution packages, Windows runtime libraries, and macOS
  frameworks using the evidence for each target.
- For Windows, confirm that the final package contains neither the Microsoft
  runtime DLLs nor the Microsoft prerequisite installer. Retain the NumPy import transformation, the
  original and modified hashes, and the original source and notices. Verify the
  MONet GUI installer on Windows 10 and 11 with missing, outdated and sufficient runtime
  versions. Check consent, the direct Microsoft download and validated
  signature, Microsoft's interactive license and UAC prompts, and GUI startup
  under the original user account. Record these desktop checks separately from
  automated startup. Verify per-user shortcuts, compatible library replacement,
  and that upgrading or uninstalling preserves settings, results and exports.
- Verify compatible library replacement on each applicable bundle layout using the
  [rebuild and replacement guide](rebuild-and-replace.md). Where replacement in
  place is unavailable, verify the applicable rebuild, relink, and installation
  route and the materials needed to use it.
- Match the application source, release-specific dependency source index,
  configuration, notices and replacement instructions to the final binary hashes.
  Make matching sources available alongside the binaries through durable access.
  Review Docker image and dataset rights separately and exclude topology caches
  and datasets from the GUI bundles.
- Verify that the release downloads identify the intended platform and
  architecture and that the published checksums match the binary, source and
  notice archives. Keep the release-specific source index with those materials.

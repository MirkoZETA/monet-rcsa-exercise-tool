# MONet GUI 0.1.0 binary release checklist

This is the bounded release-preparation record, not another application audit.
No executable package, GitHub Release, commit or push was published by this task.

## Evidence available now

| Item | Result | Exact scope |
| --- | --- | --- |
| Four native build/smoke jobs | PASS | [Run 46710888963](https://github.com/MirkoZETA/monet-rcsa-exercise-tool/actions/runs/46710888963), public commit `a649ae51db9d72f2380c7428a73456d86e60dfb2`; Windows/Linux x86_64, macOS arm64/x86_64. This is the earlier workflow, not execution of these new reporting changes. |
| Actual retained native inventories | UNAVAILABLE | That run used upload_artifacts=false and retained zero artifacts. Logs establish installed versions, not exact redistributed file inventories. No per-platform missing-notice conclusion can be drawn from nonexistent reports. |
| Exact application source for that run | PASS | Actual 87-file source archive plus per-file hashes prepared externally; pinned Git blobs checked. Backend topology datasets/private tests excluded. |
| Upstream source acquisition | PASS | Real downloaded archives and SHA256SUMS; [source index](source-index.json). Qt 6.12.1, PyQt6 6.12.0, PyQt6-sip 13.13.1 and supplemental locked-package/interpreter/tool sources. These are source materials, not merely generic links. |
| Exact wheel-vendor Qt patches/build configuration | UNVERIFIED | Matching version numbers and pristine Qt source do not prove complete corresponding source equivalence. Obtain compiler/SDK/module/feature/linkage settings, patches and embedded third-party source provenance for the shipped wheels. |
| Report-only collection/default safety | PASS locally | Focused tests verify legal/build report export, hashes and no archive creation in reports-only mode; upload_artifacts defaults false. No remote workflow dispatched here. |
| New four-platform downloadable reports | NOT RUN | Owner must integrate these changes and run workflow with upload_artifacts=false. Reports upload separately; executable upload steps remain gated. |
| Public replacement instructions | PREPARED | [Rebuild and replace](rebuild-and-replace.md), bundled with legal materials and source index. Paths must be filled from each actual native inventory, not inferred from another platform. |
| Native replacement/rebuild exercises | NOT RUN | Must demonstrate running the application with an identifiable compatible replacement on all applicable layouts; unchanged startup probes do not count. |
| Exact shipped notices/native sources | UNVERIFIED | Inspect each new release-gaps.json and legal-inventory.json; unresolved owners, versions or notices require explicit disposition. Linux reports include distro source-package versions. |
| Source matching the eventual final release commit | PENDING | Current source archive describes a649ae51, before reporting changes. After owner integration, regenerate the application source archive/index for the actual binary commit; deliver changed build instructions too. |
| Distribution approval | NOT GRANTED | Native CI and notice integrity are evidence, not a legal compliance determination. |

## Close the remaining items in this order

1. Owner transfers the focused packaging/CI/docs changes to the integrated public
   GUI source and commits/pushes manually. Preserve backend files. Rerun the manual
   native workflow with **upload_artifacts=false**. Do not enable executable upload.
2. Download all four `monet-*-reports` artifacts. Validate report-sha256.json; check
   commit, dirty-state, locks, runtime Qt vs compile Qt, versions, notices and native
   hashes. Retain the reports, original legal texts and job evidence with release
   records. Do not use the private Linux interpreter's inventory as a native substitute.
3. Reconcile selected components and each native library against source archives,
   patches/configuration, license/exception texts and platform obligations. Obtain
   missing Qt wheel-vendor information; get exact distro source/patch packages for
   applicable Linux libraries. Identify Windows runtime and Mac framework origins
   rather than assigning the parent wheel's license to all native code.
4. Complete and record the per-platform compatible replacement/rebuild exercises
   described in the public instructions. If in-place replacement is not viable,
   provide and test the required complete rebuild/relink/installation route.
5. Bind the actual final binary commit and hashes to the final application source,
   source index, dependency sources/configuration, notices and instructions. Supply
   a durable, accessible corresponding-source delivery alongside binaries. Review
   separate Docker image/dataset rights; do not bundle topology caches or datasets.
6. Only after these items are resolved, the owner may explicitly enable package
   uploads for the final native build or collect packages on native hosts, verify
   those exact artifact hashes/inventories again, and publish the four packages
   plus matching source/materials manually. No GitHub Release is created by CI.

No broader feature, backend, cancellation or plotting development is needed for
this preparation. Signing/notarization is not claimed or newly required here.

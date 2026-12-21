# Supplemental source notices

The published `dasp_sample` 0.11.0 crate omits license files. Its Cargo metadata
identifies source commit `97c3bb9b2363c0b46ac1633858bf1054fd02a980`.
`dasp_sample-0.11.0/LICENSE-MIT` is copied verbatim from:

https://raw.githubusercontent.com/RustAudio/dasp/97c3bb9b2363c0b46ac1633858bf1054fd02a980/LICENSE-MIT

The Debian builder copies notices from Cargo package sources for the resolved
Linux dependency graph, using this supplement only when the archive omits them.
It fails if a required package has no notice files. The full license inventory
(including dependencies for other targets) is in docs/linux/DEPENDENCIES.md.

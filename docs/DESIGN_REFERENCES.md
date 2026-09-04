# Frontend design references

The redesign uses a small set of open-source references as interaction research. No source code, screenshots, or visual assets were copied.

- [OpenCTI](https://github.com/OpenCTI-Platform/opencti) — Apache-2.0 Community Edition. Its source-linked knowledge-graph workflow influenced the separation between the map, evidence context, and review actions.
- [React Flow examples](https://reactflow.dev/examples) — MIT-licensed examples. Its layout, controls, custom-node, and collision examples informed the direct-manipulation map and explicit viewport controls. The paid Auto Layout example was reviewed only as a product example and was not copied.
- [Dagre](https://github.com/dagrejs/dagre) — MIT. Chosen over ELK for this modest directed graph because it provides a compact deterministic layered layout without the larger ELK runtime and EPL/GPL licensing considerations.
- [Radix Primitives](https://www.radix-ui.com/primitives) — MIT. Its accessibility principles influenced focus treatment, labelled controls, keyboard-operable disclosure elements, and the small-screen inspector drawer. No Radix dependency was added because the existing controls did not need the package.

The visual system itself is original to Trace Point: charcoal analytical surfaces, off-white body text, a single amber accent, semantic review colors, a compact source rail, and an evidence-first inspector.

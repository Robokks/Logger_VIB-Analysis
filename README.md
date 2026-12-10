# Logger VIB Analysis

Independent real-time vibration processing engine. This repository contains newly authored code, not a copy of the private logger application.

The Rust library will accept synchronized channel-major waveform blocks and expose results to a workstation GUI through a C ABI. Hardware acquisition and the primary raw recorder remain separate.

## Development plan

See [DEVELOPMENT_PLAN.md](DEVELOPMENT_PLAN.md) for the ordered 14-phase roadmap, DLL/ctypes validation gates, communication architecture and qualification status. See [Rust engine](rust/README.md) for the initial API.

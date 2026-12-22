# Changelog

All notable changes to this project are documented in this file.

## [Unreleased]

[18-07-2026]

### Added

* Add support for batching events in `Registry` in worker pool, tests pass

[11-07-2026]

### Added

- Automatic worker startup in `ExporterRegistry` when dispatching events.
- Support for both synchronous and asynchronous functions in the `monitor_tool` decorator.
- Default `ConsoleExporter` registered in the global registry.
- Retry mechanism for exporters, including HTTP and Redis exporter support.
- Asynchronous event dispatching through queueing in `ExporterRegistry`.
- Basic unit tests for registry and tool monitoring workflows.
- 2026-07-25: SQLite exporter with database table creation and batch export support.
- 2026-07-24: File exporter with configurable rotation through `max_bytes_per_file`.
- 2026-07-18: HTTP exporters with batch export support and improved console logging.

### Fixed

- Ensure worker tasks start before queueing export events.
- Correct exporter method invocation and support async export implementations.
- Make `ExporterRegistry.shutdown()` asynchronous and cancel worker tasks cleanly.
- Fix registry shutdown so queued events complete before exit.
- Correct issues in MCPToolsCallEvent schema validation and improve event logging.
- Fix incorrect imports in exporter modules.

### Changed

- Improved event logging and error handling in tool monitoring.
- Enhanced HTTP and Redis exporters with retry behavior.
- Added basic configuration, security barrier, and logging setup.

# Confiner

A Windows desktop controller for Docker Engine and Compose in a dedicated WSL 2 distribution. Opening the dashboard leaves WSL asleep. Refresh retrieves a single snapshot, and Compose startup can adjust concurrency to available Windows memory and CPU count.

![Confiner dashboard with two example containers](desktop/smoke.png)

## Build and run

On Windows 11 x64 with .NET Framework 4.8, open a command prompt in `desktop` and run `Build.cmd`. This compiles and tests the dashboard and builds the unsigned installer. Run `Confiner.exe` directly for an existing engine or see the [installation and recovery guide](desktop/README.md) for optional provisioning. WSL 2 is required for engine operations.

## Experiments

- [Performance measurements and limitations](desktop/PERFORMANCE.md)
- [Windows test plan](PLAN.md) and [sampling script](Measure-Desktop.ps1)
- [Comparison with other Windows container tools](ALTERNATIVES.md)
- [First resource-limit experiments](REPORT.md)

The Python controller is an earlier prototype. The desktop app uses C# and has no Python dependency. Load tests require a dedicated test engine.

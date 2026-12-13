# Confiner for Windows · preview 0.2

This unsigned x64 WinForms build controls Docker Engine inside your own WSL 2 Linux distribution. It needs no Python, browser runtime, persistent helper or installer. Opening the window runs no WSL commands. Engine and container activity can still consume resources after you close the app.

## Install

Extract the ZIP on Windows 11 x64 with .NET Framework 4.8. Close previous copies. Run Install.exe as your normal user. It copies Confiner.exe to %LOCALAPPDATA%\Confiner. Press Enter for app only, or type YES for a new ConfinerLab Ubuntu 24.04 distribution. For portable use run Confiner.exe directly. Both executables are unsigned. Source and Build.cmd are included.

Provisioning needs internet, current [WSL 2](https://learn.microsoft.com/windows/wsl/install) with custom distro names, and a separate environment from Docker Desktop. WSL installation itself can require administrator access and a reboot. Follow Ubuntu account prompts and type exit if an Ubuntu shell opens. Setup uses Ubuntu packages docker.io and docker-compose-v2, grants the Linux user root-equivalent Docker access, disables Docker service and socket autostart, then starts and checks the engine. Existing ConfinerLab distributions are skipped. No existing containers or volumes are migrated. Removing the Windows app folder leaves Linux data intact.

### Recovery

If setup stops, check wsl -l -v and wsl --version. Complete the first login with wsl -d ConfinerLab. Only for a fresh dedicated ConfinerLab created by this installer, resume provisioning from PowerShell in this desktop folder after reviewing setup/provision.sh.

~~~powershell
$userName = (wsl.exe -d ConfinerLab --exec id -un).Trim()
if ($userName -eq 'root' -or !$userName) { throw 'Finish Ubuntu account creation first' }
$script = (wsl.exe -d ConfinerLab --exec wslpath -a "$PWD\setup\provision.sh").Trim()
wsl.exe -d ConfinerLab -u root --exec /bin/bash $script $userName
~~~

## Windows measurement

Run .\Measure-Confiner.ps1 with the app closed. Then open the app, start the dedicated engine and run .\Measure-Stack.ps1 to sample WSL client latency. Add -Load only on a test engine with Python 3, a local extracted folder accessible from WSL, and at least 4 GiB available. This pulls Alpine, creates temporary services and measures the client under load. Keep the window open throughout. Sampling adds overhead. The [Windows workflow](https://github.com/fuadnafiz98/experiments/actions/workflows/confiner-windows.yml) measures the GUI on Windows Server 2022 without an engine. See PERFORMANCE.md for the Linux results.

## First launch

1. Use Windows 11 x64 with .NET Framework 4.8 and [WSL 2](https://learn.microsoft.com/windows/wsl/install). Extract the ZIP. Run Confiner.exe as a standard Windows user. Build.cmd alternatively compiles the source and runs tests with the Windows Framework compiler.
2. For engine actions use a dedicated Ubuntu WSL 2 distribution with [systemd](https://learn.microsoft.com/windows/wsl/systemd), [Docker Engine and Compose plugin](https://docs.docker.com/engine/install/ubuntu/) installed. Use the optional installer or configure them manually. Check the name with `wsl -l -v`. The default ConfinerLab is an example. Use a separate test environment from Docker Desktop. Docker warns about [conflicts](https://docs.docker.com/desktop/features/wsl/). Do not remove existing data to try this app.
3. In the distro verify `docker --host unix:///var/run/docker.sock version` and `docker compose version` as the default Linux user. Socket access gives root-equivalent privileges. Use only a trusted distro and trusted projects. For manual startup see ../ALTERNATIVES.md.
4. Type the distribution name. Use Refresh if running or Start engine if stopped. Only service start and stop request the Linux root user. Other actions use the distro's default account. Commands can wake WSL and Docker socket activation can start the engine.
5. Select a row for actions. Usage takes one sample. Inspect and Logs can include secrets. Enter an absolute Linux folder containing a Compose file, such as /home/lee/src/api. Up creates or updates the project in detached mode. Stop project preserves containers. Confirm the target before changes. A timeout ends the client wait only. Check state before retrying.

## Limits

CPU controls change individual containers. Record the original HostConfig.NanoCpus first. Removing a cap may require recreation from the original definition. Preserve persistent data and define durable limits in Compose. A quota is a ceiling, not a speed improvement. Confiner does not change Windows memory, WSL limits, startup policies or VM settings. Service stop affects every workload on the selected engine. It does not shut down WSL.

Use the Linux Docker CLI for builds, custom flags, registry sign-in and other workflows. No Windows named pipe, native Windows containers, Desktop extensions, Kubernetes management, VM provisioning or automatic migration. Rootless and remote engines are outside this preview. Output is bounded to about 512 Ki characters per stream. Long operations block other actions until completion or timeout (45 seconds normally, 90 for service operations, 300 for Compose).

## Verification

See [measurement report](PERFORMANCE.md) for test results and limitations. The screenshot uses synthetic rows. Live CPU updates failed on this Linux runner because its cgroup cpu.max path was missing. Docker saved the requested cap for a stopped container. Runtime enforcement requires separate verification. WSL provisioning, live Windows Docker integration and Windows 11 performance remain unverified.

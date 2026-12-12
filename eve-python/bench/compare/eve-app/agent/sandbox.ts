// Pin the in-process just-bash sandbox so the build never pulls a Docker
// image. The benchmark tools never open a sandbox.
import { defineSandbox } from "eve/sandbox";
import { JustBashSandbox } from "eve/sandbox/just-bash";

export const environment = JustBashSandbox.environment({ autoInstall: false });
export default defineSandbox(() => environment.open());

import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { CircleCheckIcon, InfoIcon } from "@workspace/ui/components/icons";

const steps: Array<{ title: string; body: string; code?: string }> = [
  {
    title: "Check the binding",
    body: "cloudflare.config.ts binds ARTIFACTS to the default namespace. Change the namespace there if your repos live elsewhere. Local development uses the Artifacts simulator (dev.remote is false), so nothing touches your account.",
    code: `ARTIFACTS: bindings.artifacts({ namespace: "default", dev: { remote: false } })`,
  },
  {
    title: "Protect the app with Cloudflare Access",
    body: "Create an Access application for the Worker's hostname. Copy the team domain and the application audience (AUD) tag.",
  },
  {
    title: "Name the readers",
    body: "Each entry gives one email address a list of repositories, or * for every repository in the namespace. Every other request is refused.",
    code: `export ACCESS_TEAM_DOMAIN=acme.cloudflareaccess.com
export ACCESS_AUD=<application audience tag>
export ARTIFACTS_READERS="maya@acme.com=agent-checkout-app|docs,lead@acme.com=*"`,
  },
  {
    title: "Build, check and deploy",
    body: "The values are read when the config is evaluated, so set them in the same shell. Check the bundle with a dry run first.",
    code: `npm run deploy:check
npm run deploy`,
  },
  {
    title: "Open your repository",
    body: "Choose Bound repository, enter a repository name, and the browser reads it through /api/artifacts.",
  },
];

/** How to move from fixtures to a repository in a real Artifacts namespace. */
export function SetupGuide({ liveConfigured }: { liveConfigured: boolean }) {
  return (
    <div className="flex flex-col gap-4">
      <Alert>
        {liveConfigured ? <CircleCheckIcon /> : <InfoIcon />}
        <AlertTitle>{liveConfigured ? "A live access policy is configured" : "Live access is off"}</AlertTitle>
        <AlertDescription>
          {liveConfigured
            ? "Requests to /api/artifacts need a valid Cloudflare Access token for a listed reader."
            : "/api/artifacts refuses every request until the three settings below are present. The fixtures keep working without them."}
        </AlertDescription>
      </Alert>
      <ol className="flex flex-col gap-4">
        {steps.map((step, index) => (
          <li key={step.title} className="flex flex-col gap-1.5">
            <h3 className="font-semibold text-title">
              {index + 1}. {step.title}
            </h3>
            <p className="text-muted-foreground">{step.body}</p>
            {step.code && (
              <pre className="overflow-x-auto rounded-lg bg-panel p-3 text-xs">
                <code>{step.code}</code>
              </pre>
            )}
          </li>
        ))}
      </ol>
    </div>
  );
}

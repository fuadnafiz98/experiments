import { useEffect, useState, type ReactNode } from "react"
import { Button } from "@workspace/ui/components/button"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSeparator,
  FieldSet,
  FieldTitle,
} from "@workspace/ui/components/field"
import { Trash2Icon } from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Item, ItemActions, ItemContent, ItemGroup, ItemTitle } from "@workspace/ui/components/item"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { RadioGroup, RadioGroupItem } from "@workspace/ui/components/radio-group"
import { Switch } from "@workspace/ui/components/switch"
import { Textarea } from "@workspace/ui/components/textarea"
import { toast } from "@workspace/ui/components/toast"
import { mount } from "../pages/root"
import { useSettings } from "../pages/use-settings"
import { LANGUAGES, languageName } from "../shared/languages"
import type { RuntimeMessage } from "../shared/messages"
import { getApiKey, MODELS, setApiKey, type AutoTranslate, type Engine, type ModelId } from "../shared/settings"

const ENGINES: { id: Engine; name: string; description: string }[] = [
  {
    id: "chrome",
    name: "Chrome's built-in translator",
    description:
      "Free and instant. Runs on this computer, so pages never leave it. Translates each paragraph on its own. Needs Chrome 138 or later on a desktop computer.",
  },
  {
    id: "claude",
    name: "Claude",
    description:
      "Reads the whole page for context, so forms, letters and official pages read naturally. Needs an API key; billed per use.",
  },
]

function Options() {
  const [settings, updateSettings] = useSettings()
  const [apiKey, setApiKeyValue] = useState("")
  const [savedKey, setSavedKey] = useState("")
  const [instructions, setInstructions] = useState<string | null>(null)

  useEffect(() => {
    void getApiKey().then((key) => {
      setApiKeyValue(key)
      setSavedKey(key)
    })
  }, [])

  if (!settings) return null
  const instructionsValue = instructions ?? settings.customInstructions

  async function saveKey() {
    await setApiKey(apiKey)
    setSavedKey(apiKey.trim())
    toast.add({ title: apiKey.trim() ? "API key saved" : "API key removed" })
  }

  async function clearCache(quiet = false) {
    const message: RuntimeMessage = { type: "clearCache" }
    const result = (await chrome.runtime.sendMessage(message)) as { ok: boolean } | undefined
    if (!quiet) toast.add({ title: result?.ok ? "Saved translations cleared" : "Couldn't clear saved translations" })
  }

  async function saveInstructions() {
    await updateSettings({ customInstructions: instructionsValue.trim() })
    // Saved translations were made with the old instructions.
    await clearCache(true)
    setInstructions(null)
    toast.add({ title: "Instructions saved" })
  }

  const removeSite = (list: "alwaysTranslate" | "neverTranslate", host: string) =>
    void updateSettings({ [list]: settings[list].filter((h) => h !== host) })

  return (
    <main className="mx-auto flex max-w-xl flex-col gap-8 px-6 py-10">
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold tracking-tight text-title">Instant Translate settings</h1>
        <p className="text-base text-muted-foreground sm:text-sm">
          Pages are translated starting with the part on screen. Changes save automatically unless a field has its own
          button.
        </p>
      </header>

      <FieldGroup>
        <FieldSet>
          <FieldLegend variant="label">Translator</FieldLegend>
          <RadioGroup
            name="engine"
            value={settings.engine}
            onValueChange={(value) => void updateSettings({ engine: value as Engine })}
          >
            {ENGINES.map((engine) => (
              <FieldLabel key={engine.id} htmlFor={`engine-${engine.id}`} className="bg-background">
                <Field orientation="horizontal">
                  <FieldContent>
                    <FieldTitle>{engine.name}</FieldTitle>
                    <FieldDescription>{engine.description}</FieldDescription>
                  </FieldContent>
                  <RadioGroupItem value={engine.id} id={`engine-${engine.id}`} />
                </Field>
              </FieldLabel>
            ))}
          </RadioGroup>
        </FieldSet>

        <Field>
          <FieldLabel htmlFor="api-key">Claude API key</FieldLabel>
          <div className="flex gap-2">
            <Input
              id="api-key"
              type="password"
              autoComplete="off"
              spellCheck={false}
              placeholder="sk-ant-…"
              value={apiKey}
              onChange={(event) => setApiKeyValue(event.target.value)}
              onKeyDown={(event) => event.key === "Enter" && void saveKey()}
            />
            <Button disabled={apiKey.trim() === savedKey} onClick={() => void saveKey()}>
              Save
            </Button>
          </div>
          <FieldDescription>
            Create a key in the{" "}
            <a
              href="https://platform.claude.com/settings/keys"
              target="_blank"
              rel="noreferrer"
              className="underline underline-offset-4"
            >
              Claude Console
            </a>
            . It's stored in this browser profile only and sent only to the Claude API. Usage is billed to your Console
            account.
            {settings.engine === "chrome" &&
              " With Chrome's translator selected, Claude is used only for languages Chrome can't translate."}
          </FieldDescription>
        </Field>

        <FieldSeparator />

        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="target-language">Translate into</FieldLabel>
            <FieldDescription>Pages already in this language are left alone.</FieldDescription>
          </FieldContent>
          <NativeSelect
            id="target-language"
            value={settings.targetLanguage}
            onChange={(event) => void updateSettings({ targetLanguage: event.target.value })}
          >
            {LANGUAGES.map((language) => (
              <NativeSelectOption key={language.code} value={language.code}>
                {language.name}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </Field>

        {settings.engine === "claude" && (
          <>
            <FieldSet>
              <FieldLegend variant="label">Model</FieldLegend>
              <RadioGroup
                name="model"
                value={settings.model}
                onValueChange={(value) => void updateSettings({ model: value as ModelId })}
              >
                {MODELS.map((model) => (
                  <FieldLabel key={model.id} htmlFor={`model-${model.id}`} className="bg-background">
                    <Field orientation="horizontal">
                      <FieldContent>
                        <FieldTitle>{model.name}</FieldTitle>
                        <FieldDescription>{model.description}</FieldDescription>
                      </FieldContent>
                      <RadioGroupItem value={model.id} id={`model-${model.id}`} />
                    </Field>
                  </FieldLabel>
                ))}
              </RadioGroup>
            </FieldSet>

            <Field orientation="horizontal" data-disabled={settings.model !== "claude-opus-5-5" || undefined}>
              <FieldContent>
                <FieldLabel htmlFor="fast-mode">Fast output</FieldLabel>
                <FieldDescription>
                  Claude Opus 5.5 writes up to 2.5 times faster at double the price. Falls back to standard speed when
                  its rate limit is reached.
                </FieldDescription>
              </FieldContent>
              <Switch
                id="fast-mode"
                checked={settings.fastMode && settings.model === "claude-opus-5-5"}
                disabled={settings.model !== "claude-opus-5-5"}
                onCheckedChange={(checked) => void updateSettings({ fastMode: checked })}
              />
            </Field>

            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="instant-preview">Show Chrome's translation first</FieldLabel>
                <FieldDescription>
                  Where Chrome's on-device translator is available, its translation appears at once and Claude's
                  replaces it as it arrives. Free, and it needs no extra requests.
                </FieldDescription>
              </FieldContent>
              <Switch
                id="instant-preview"
                checked={settings.instantPreview}
                onCheckedChange={(checked) => void updateSettings({ instantPreview: checked })}
              />
            </Field>

            <Field orientation="horizontal" data-disabled={settings.model === "claude-haiku-5-5" || undefined}>
              <FieldContent>
                <FieldLabel htmlFor="quick-model">Quick model for what's on screen</FieldLabel>
                <FieldDescription>
                  Text on screen when translation starts, and menus, dialogs and tooltips as they open, use Claude Haiku
                  5.5. It starts answering sooner; the rest of the page uses the model above.
                </FieldDescription>
              </FieldContent>
              <Switch
                id="quick-model"
                checked={settings.quickModel || settings.model === "claude-haiku-5-5"}
                disabled={settings.model === "claude-haiku-5-5"}
                onCheckedChange={(checked) => void updateSettings({ quickModel: checked })}
              />
            </Field>
          </>
        )}

        <FieldSeparator />

        <FieldSet>
          <FieldLegend variant="label">Translate automatically</FieldLegend>
          <RadioGroup
            name="auto-translate"
            value={settings.autoTranslate}
            onValueChange={(value) => void updateSettings({ autoTranslate: value as AutoTranslate })}
          >
            {(
              [
                ["sites", "Only sites I choose", "Turn on “Translate this site automatically” in the toolbar popup."],
                [
                  "foreign",
                  `Every page that isn't in ${languageName(settings.targetLanguage)}`,
                  "Uses your API key on every such page you open.",
                ],
              ] as const
            ).map(([value, title, description]) => (
              <Field key={value} orientation="horizontal">
                <RadioGroupItem value={value} id={`auto-${value}`} />
                <FieldContent>
                  <FieldLabel htmlFor={`auto-${value}`}>{title}</FieldLabel>
                  <FieldDescription>{description}</FieldDescription>
                </FieldContent>
              </Field>
            ))}
          </RadioGroup>
        </FieldSet>

        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="keep-chrome-translate-off">Turn off Chrome's translation on these sites</FieldLabel>
            <FieldDescription>
              Chrome's own translation (Google Translate) stays off pages this extension translates automatically, so the
              two never rewrite the same page. Chrome still translates every other site, including with “Always
              translate”. Turn this off to let Chrome's translation go first on these sites too.
            </FieldDescription>
          </FieldContent>
          <Switch
            id="keep-chrome-translate-off"
            checked={settings.keepChromeTranslateOff}
            onCheckedChange={(checked) => void updateSettings({ keepChromeTranslateOff: checked })}
          />
        </Field>

        <SiteList
          title="Sites translated automatically"
          empty="No sites yet."
          hosts={settings.alwaysTranslate}
          onRemove={(host) => removeSite("alwaysTranslate", host)}
        />

        {settings.neverTranslate.length > 0 && (
          <SiteList
            title="Sites never translated automatically"
            empty=""
            hosts={settings.neverTranslate}
            onRemove={(host) => removeSite("neverTranslate", host)}
          />
        )}

        <FieldSeparator />

        {settings.engine === "claude" && (
          <Field>
            <FieldLabel htmlFor="instructions">Instructions for the translator</FieldLabel>
            <Textarea
              id="instructions"
              rows={4}
              placeholder="For example: I live in Germany. After official terms such as Anmeldung or Bürgeramt, add the German word in brackets."
              value={instructionsValue}
              onChange={(event) => setInstructions(event.target.value)}
            />
            <FieldDescription>Saving clears saved translations so pages pick up the new instructions.</FieldDescription>
            <div>
              <Button
                variant="secondary"
                disabled={instructionsValue.trim() === settings.customInstructions}
                onClick={() => void saveInstructions()}
              >
                Save instructions
              </Button>
            </div>
          </Field>
        )}

        <FieldSeparator />

        <Field orientation="horizontal">
          <FieldContent>
            <FieldTitle>Saved translations</FieldTitle>
            <FieldDescription>
              Text translated before appears instantly. Clear this to translate everything again.
            </FieldDescription>
          </FieldContent>
          <Button variant="outline" onClick={() => void clearCache()}>
            Clear
          </Button>
        </Field>
      </FieldGroup>
    </main>
  )
}

function SiteList({
  title,
  empty,
  hosts,
  onRemove,
}: {
  title: ReactNode
  empty: string
  hosts: string[]
  onRemove: (host: string) => void
}) {
  return (
    <FieldSet>
      <FieldLegend variant="label">{title}</FieldLegend>
      {hosts.length === 0 ? (
        <FieldDescription>{empty}</FieldDescription>
      ) : (
        <ItemGroup className="gap-2">
          {hosts.map((host) => (
            <Item key={host} variant="outline" size="sm">
              <ItemContent>
                <ItemTitle>{host}</ItemTitle>
              </ItemContent>
              <ItemActions>
                <Button variant="ghost" size="icon-sm" aria-label={`Remove ${host}`} onClick={() => onRemove(host)}>
                  <Trash2Icon />
                </Button>
              </ItemActions>
            </Item>
          ))}
        </ItemGroup>
      )}
    </FieldSet>
  )
}

mount(<Options />)

import { useEffect, useState } from "react"
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Button } from "@workspace/ui/components/button"
import { Field, FieldContent, FieldDescription, FieldLabel } from "@workspace/ui/components/field"
import { CircleAlertIcon, SettingsIcon, TriangleAlertIcon } from "@workspace/ui/components/icons"
import { Kbd, KbdGroup } from "@workspace/ui/components/kbd"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Progress, ProgressLabel, ProgressValue } from "@workspace/ui/components/progress"
import { Separator } from "@workspace/ui/components/separator"
import { Spinner } from "@workspace/ui/components/spinner"
import { Switch } from "@workspace/ui/components/switch"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"
import { mount } from "../pages/root"
import { useSettings } from "../pages/use-settings"
import { LANGUAGES, languageName } from "../shared/languages"
import type { RuntimeMessage, TabCommand, TabState } from "../shared/messages"
import { getApiKey, hostOf } from "../shared/settings"

type PageStatus = TabState | { status: "loading" } | { status: "unavailable" }

async function activeTab(): Promise<chrome.tabs.Tab | undefined> {
  // popup.html?tab=<id> shows the popup for a given tab; the end-to-end tests open it that way.
  const requested = Number(new URLSearchParams(location.search).get("tab"))
  if (requested) return chrome.tabs.get(requested)
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true })
  return tab
}

async function sendCommand(tabId: number, command: TabCommand): Promise<TabState | undefined> {
  try {
    return (await chrome.tabs.sendMessage(tabId, command, { frameId: 0 })) as TabState
  } catch {
    return undefined
  }
}

function Popup() {
  const [settings, updateSettings] = useSettings()
  const [tab, setTab] = useState<chrome.tabs.Tab>()
  const [page, setPage] = useState<PageStatus>({ status: "loading" })
  const [hasKey, setHasKey] = useState(true)
  const host = hostOf(tab?.url)

  useEffect(() => {
    void getApiKey().then((key) => setHasKey(key !== ""))
    void activeTab().then(async (current) => {
      setTab(current)
      if (current?.id === undefined || !hostOf(current.url)) {
        setPage({ status: "unavailable" })
        return
      }
      setPage((await sendCommand(current.id, { type: "getState" })) ?? { status: "unavailable" })
    })
  }, [])

  // Progress messages from the page's content script.
  useEffect(() => {
    const listener = (message: RuntimeMessage, sender: chrome.runtime.MessageSender) => {
      if (message.type === "state" && sender.tab?.id === tab?.id && sender.frameId === 0) setPage(message.state)
    }
    chrome.runtime.onMessage.addListener(listener)
    return () => chrome.runtime.onMessage.removeListener(listener)
  }, [tab?.id])

  if (!settings) return null

  const active = page.status === "translating" || page.status === "translated"
  const pending = page.status === "needsClick" || page.status === "downloading"
  const automatic =
    settings.alwaysTranslate.includes(host) ||
    (settings.autoTranslate === "foreign" && !settings.neverTranslate.includes(host))

  /**
   * Sets up Chrome's translator for the extension itself. This click counts for the extension's
   * own pages, so after it every site uses the extension's translator without a click of its own.
   */
  async function setUpTranslator(language: string): Promise<boolean> {
    if (typeof Translator === "undefined" || !settings) return false
    try {
      await Translator.create({ sourceLanguage: language, targetLanguage: settings.targetLanguage })
      return true
    } catch {
      return false
    }
  }

  async function command(tabId: number, type: TabCommand["type"]) {
    // Every frame of the tab follows the command; the top frame reports progress.
    await chrome.tabs.sendMessage(tabId, { type } as TabCommand).catch(() => undefined)
  }

  async function toggle() {
    if (tab?.id === undefined || !settings) return
    if (page.status === "needsClick") {
      if (await setUpTranslator(page.language)) {
        await command(tab.id, "restore")
        await command(tab.id, "translate")
      }
    } else {
      await command(tab.id, active || pending ? "restore" : "translate")
      if (!active && !pending) {
        // The first time, Chrome asks for a click before its translator works. This click still
        // counts for a few seconds, so set the translator up with it and start again.
        for (let waited = 0; waited < 3000; waited += 100) {
          const state = await sendCommand(tab.id, { type: "getState" })
          if (state?.status === "needsClick") {
            if (await setUpTranslator(state.language)) {
              await command(tab.id, "restore")
              await command(tab.id, "translate")
            }
            break
          }
          if (state && state.status !== "translating") break
          if (state?.status === "translating" && state.done > 0) break
          await new Promise((done) => setTimeout(done, 100))
        }
      }
    }
    const state = await sendCommand(tab.id, { type: "getState" })
    if (state) setPage(state)
  }

  async function setAutomatic(checked: boolean) {
    if (!settings || !host) return
    const alwaysTranslate = settings.alwaysTranslate.filter((h) => h !== host)
    const neverTranslate = settings.neverTranslate.filter((h) => h !== host)
    if (checked) alwaysTranslate.push(host)
    else if (settings.autoTranslate === "foreign") neverTranslate.push(host)
    await updateSettings({ alwaysTranslate, neverTranslate })
    if (checked && !active) await toggle()
  }

  const openSettings = () => void chrome.runtime.openOptionsPage()

  return (
    <main className="flex flex-col gap-4 p-4">
      <header className="flex items-center justify-between gap-2">
        <h1 className="text-sm font-semibold text-title">Instant Translate</h1>
        <Tooltip>
          <TooltipTrigger render={<Button variant="ghost" size="icon-sm" aria-label="Settings" onClick={openSettings} />}>
            <SettingsIcon />
          </TooltipTrigger>
          <TooltipContent>Settings</TooltipContent>
        </Tooltip>
      </header>

      {settings.engine === "claude" && !hasKey && (
        <Alert>
          <CircleAlertIcon />
          <AlertTitle>Add your Claude API key</AlertTitle>
          <AlertDescription>
            Translation uses your own key from the Claude Console.
            <Button size="sm" className="mt-2" onClick={openSettings}>
              Open settings
            </Button>
          </AlertDescription>
        </Alert>
      )}

      <Field orientation="horizontal">
        <FieldLabel htmlFor="target-language">Translate into</FieldLabel>
        <NativeSelect
          id="target-language"
          size="sm"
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

      <PageStatusView page={page} target={languageName(settings.targetLanguage)} />

      <Button
        size="lg"
        variant={active || pending ? "secondary" : "default"}
        disabled={
          page.status === "unavailable" ||
          page.status === "loading" ||
          (settings.engine === "claude" && !hasKey)
        }
        onClick={() => void toggle()}
      >
        {page.status === "needsClick" ? "Start" : pending ? "Cancel" : active ? "Show original" : "Translate page"}
      </Button>

      {host && (
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="always">Translate this site automatically</FieldLabel>
            <FieldDescription className="truncate">{host}</FieldDescription>
          </FieldContent>
          <Switch id="always" checked={automatic} onCheckedChange={(checked) => void setAutomatic(checked)} />
        </Field>
      )}

      <Separator />
      <footer className="flex items-center justify-between text-xs text-muted-foreground">
        <span>Translate or restore</span>
        <KbdGroup>
          <Kbd>Alt</Kbd>
          <Kbd>T</Kbd>
        </KbdGroup>
      </footer>
    </main>
  )
}

function PageStatusView({ page, target }: { page: PageStatus; target: string }) {
  switch (page.status) {
    case "loading":
      return null
    case "needsClick":
      return (
        <Alert>
          <CircleAlertIcon />
          <AlertTitle>Press Start to set up Chrome's translator</AlertTitle>
          <AlertDescription>
            Chrome needs one click before its translator works. You only do this once: after it, every site translates
            without a click.
          </AlertDescription>
        </Alert>
      )
    case "downloading":
      return (
        <Progress value={page.percent} aria-label="Language pack download">
          <ProgressLabel className="flex items-center gap-1.5">
            <Spinner className="size-3.5" />
            Downloading Chrome's language pack
          </ProgressLabel>
          <ProgressValue />
        </Progress>
      )
    case "unavailable":
      return <p className="text-sm text-muted-foreground">This page can't be translated. Reload the tab if it was open before the extension was installed.</p>
    case "idle":
      return <p className="text-sm text-muted-foreground">This page isn't translated.</p>
    case "error":
      return (
        <Alert variant="destructive">
          <CircleAlertIcon />
          <AlertTitle>Translation stopped</AlertTitle>
          <AlertDescription>{page.message}</AlertDescription>
        </Alert>
      )
    case "translating":
    case "translated": {
      const total = Math.max(page.total, 1)
      return (
        <div className="flex flex-col gap-3">
          {page.status === "translating" ? (
            <Progress value={(page.done / total) * 100} aria-label="Translation progress">
              <ProgressLabel className="flex items-center gap-1.5">
                <Spinner className="size-3.5" />
                Translating into {target}
              </ProgressLabel>
              <ProgressValue>{() => `${page.done} of ${page.total}`}</ProgressValue>
            </Progress>
          ) : (
            <p className="text-sm text-muted-foreground">
              Translated into {target} {page.engine === "chrome" ? "on this computer" : "with Claude"}. New text on the page is translated as it appears.
            </p>
          )}
          {page.warning && (
            <Alert>
              <TriangleAlertIcon />
              <AlertDescription>{page.warning}</AlertDescription>
            </Alert>
          )}
        </div>
      )
    }
  }
}

mount(<Popup />)

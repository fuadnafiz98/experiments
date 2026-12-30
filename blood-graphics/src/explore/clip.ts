const kept = new Map<string, Promise<string>>()

/** Loads a clip in one piece, because Safari only streams from servers that can send parts of a file. */
export const loadClip = (id: string) => {
  let clip = kept.get(id)
  if (!clip) {
    clip = fetch(`/clips/${id}.mp4`).then(async (response) => {
      if (!response.ok) throw new Error(`The clip ${id} did not load.`)
      return URL.createObjectURL(await response.blob())
    })
    clip.catch(() => kept.delete(id))
    kept.set(id, clip)
  }
  return clip
}

/** Whether clips may play: not when someone prefers less motion or saves data. */
export const mayPlay = () =>
  !matchMedia("(prefers-reduced-motion: reduce)").matches && !(navigator as { connection?: { saveData?: boolean } }).connection?.saveData

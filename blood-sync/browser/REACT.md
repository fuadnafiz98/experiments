# React

Use `useReplica` from `@blood-sync/browser/react` to subscribe to a replica in a browser-mounted React tree. It requires React 18 or newer. The hook returns the current snapshot, including `value`, `status`, `cursor`, and `pending`.

The caller owns the replica. Create and start it once per mount, and stop it when its owner disposes of it. A stopped replica is terminal. Create a fresh replica for each new mount.

```js
import { createElement, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createReplica } from '@blood-sync/browser'
import { useReplica } from '@blood-sync/browser/react'

function RoomStatus({ replica }) {
  const { status, pending } = useReplica(replica)
  return createElement('p', null, `${status} · ${pending} pending`)
}

export function mountRoom(container, options) {
  const replica = createReplica(options)
  const root = createRoot(container)
  void replica.start()
  root.render(createElement(StrictMode, null, createElement(RoomStatus, { replica })))

  return () => {
    root.unmount()
    replica.stop()
  }
}
```

Call the returned cleanup when removing the room. When an effect owns a replica, create the replica inside its setup so each setup receives a fresh instance, including React Strict Mode’s extra development setup and cleanup cycle.

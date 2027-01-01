import{useSyncExternalStore as t}from"react";function a(e){return t(e.subscribe,e.getSnapshot)}function n(e){return t(e.stage.subscribe,e.stage.getSnapshot)}export{a as useReplica,n as useStage};

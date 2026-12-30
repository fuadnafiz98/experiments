import {makeDurableObject,makeWorker} from '@livestore/sync-cf/cf-worker'
export class SyncBackendDO extends makeDurableObject({}) {}
export default makeWorker({syncBackendBinding:'SYNC_BACKEND_DO'})

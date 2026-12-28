import type { ComponentPropsWithoutRef, ForwardRefExoticComponent, RefAttributes } from 'react'
export interface JellyHandle { play(): void; reset(): void }
export interface JellyProps extends Omit<ComponentPropsWithoutRef<'span'>, 'children'|'dangerouslySetInnerHTML'|'color'> {
 color?: string
 size?: number
 speed?: number
 trigger?: 'click'|'hover'|'manual'
 sound?: 'off'|'soft'|'crisp'
 cutout?: boolean
}
export type JellyIcon = ForwardRefExoticComponent<JellyProps & RefAttributes<JellyHandle>>
export declare const JellyReply: JellyIcon
export declare const JellyRepost: JellyIcon
export declare const JellyLike: JellyIcon
export declare const JellyViews: JellyIcon
export declare const JellyBookmark: JellyIcon
export declare const JellyShare: JellyIcon
export declare const JellyBell: JellyIcon
export declare const JellyCamera: JellyIcon
export declare const JellyMail: JellyIcon
export declare const JellyLock: JellyIcon
export declare const JellyMusic: JellyIcon
export declare const JellyTimer: JellyIcon
export declare const JellyCloud: JellyIcon
export declare const JellySun: JellyIcon
export declare const JellyMoon: JellyIcon
export declare const JellyHome: JellyIcon
export declare const JellySearch: JellyIcon
export declare const JellySettings: JellyIcon
export declare const JellyFolder: JellyIcon
export declare const JellyDownload: JellyIcon
export declare const JellyTrash: JellyIcon
export declare const JellyCalendar: JellyIcon
export declare const JellyLocation: JellyIcon
export declare const JellyStar: JellyIcon
export declare const JellyCart: JellyIcon
export declare const JellyWallet: JellyIcon
export declare const JellyGift: JellyIcon
export declare const JellyPlay: JellyIcon
export declare const JellyVolume: JellyIcon
export declare const JellyMic: JellyIcon
export declare const JellyAgent: JellyIcon
export declare const JellySparkles: JellyIcon
export declare const JellyAttach: JellyIcon
export declare const JellySend: JellyIcon
export declare const JellyStop: JellyIcon
export declare const JellyRetry: JellyIcon
export declare const JellyCopy: JellyIcon
export declare const JellyEdit: JellyIcon
export declare const JellyFile: JellyIcon
export declare const JellyImage: JellyIcon
export declare const JellyGlobe: JellyIcon
export declare const JellyCode: JellyIcon
export declare const JellyTerminal: JellyIcon
export declare const JellyTools: JellyIcon
export declare const JellyBranch: JellyIcon
export declare const JellyCheck: JellyIcon
export declare const JellyUndo: JellyIcon
export declare const JellyPlus: JellyIcon
export declare const JellyUser: JellyIcon
export declare const JellyMore: JellyIcon
export declare const JellyFilter: JellyIcon
export declare const JellySort: JellyIcon
export declare const JellyInbox: JellyIcon
export declare const JellyUsers: JellyIcon
export declare const JellyHistory: JellyIcon
export declare const JellyPin: JellyIcon
export declare const JellyModel: JellyIcon
export declare const JellySources: JellyIcon
export declare const JellyContext: JellyIcon
export declare const JellyConnect: JellyIcon
export declare const JellyWorkflow: JellyIcon
export declare const JellyApproval: JellyIcon
export declare const JellyTable: JellyIcon
export declare const JellyBoard: JellyIcon
export declare const JellyColumns: JellyIcon
export declare const JellyGroup: JellyIcon
export declare const JellyTag: JellyIcon
export declare const JellyPriority: JellyIcon
export declare const JellyStatus: JellyIcon
export declare const JellyAssign: JellyIcon
export declare const JellyInvite: JellyIcon
export declare const JellyMention: JellyIcon
export declare const JellyArchive: JellyIcon
export declare const JellyLink: JellyIcon
export declare const JellyKnowledge: JellyIcon
export declare const JellyMemory: JellyIcon
export declare const JellyReasoning: JellyIcon
export declare const JellyPlan: JellyIcon
export declare const JellyQueue: JellyIcon
export declare const JellyRunLog: JellyIcon
export declare const JellyCheckpoint: JellyIcon
export declare const JellyRestore: JellyIcon
export declare const JellyDiff: JellyIcon
export declare const JellyPrompt: JellyIcon
export declare const JellyVoice: JellyIcon
export declare const JellyThumbsUp: JellyIcon
export declare const JellyThumbsDown: JellyIcon
export declare const JellyDatabase: JellyIcon
export declare const JellySidebar: JellyIcon
export declare const JellyClose: JellyIcon
export declare const JellyChevron: JellyIcon
export declare const JellyExternalLink: JellyIcon
export declare const JellyUpload: JellyIcon
export declare const JellyExport: JellyIcon
export declare const JellyActivity: JellyIcon
export declare const JellyWarning: JellyIcon
export declare const JellyKey: JellyIcon
export declare const JellyEye: JellyIcon
export declare const JellyBilling: JellyIcon
export declare const JellyWorkspace: JellyIcon

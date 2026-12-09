/**
 * Icons: Nucleo's free Micro Bold set (nucleo-micro-bold-essential), 20px grid, 2px stroke. Not lucide.
 * No icon here is hand-drawn. Where Micro Bold has no glyph, the export falls back to another free Nucleo set
 * and the fallback is listed below, so it can be swapped once a better source exists.
 *
 * Fallbacks (Micro Bold has no such glyph):
 *   nucleo-ui-essential-fill-18:   chevrons, X, plus, minus, search, bell, credit card, spinner, link
 *   nucleo-core-essential-fill-24: circle check; the sidebar panel (only a right-facing one exists, mirrored for left)
 *   No free Nucleo set has a "more" (three dots) icon. MoreHorizontalIcon is a stand-in (unordered list)
 *   until one is chosen.
 *
 * The shadcn CLI only knows lucide, tabler, hugeicons, phosphor and remixicon, so a component added with
 * `shadcn add` still imports from "lucide-react". After adding one, point its import here:
 *
 *   import { CheckIcon, ChevronDownIcon } from "@workspace/ui/components/icons"
 */
import { IconCircleCheckFill24, IconSidebarRightFill24 } from "nucleo-core-essential-fill-24"
import {
  IconArrowDoorOut,
  IconArrowDown,
  IconArrowLeft,
  IconArrowRight,
  IconArrowTrendUp,
  IconArrowUp,
  IconArrowUpRight,
  IconBadgeCheck,
  IconBarsFilter,
  IconBolt,
  IconBookmark,
  IconBoxArchive,
  IconBrightnessIncrease,
  IconChatBot,
  IconCheck,
  IconChevronExpandY,
  IconCircleInfo,
  IconCircleQuestion,
  IconCircleWarning,
  IconClipboard,
  IconClone,
  IconDownload,
  IconEnvelope,
  IconEye,
  IconFile,
  IconFolder,
  IconGear4,
  IconHeart,
  IconHistory,
  IconHouse2,
  IconLabel,
  IconLayers2,
  IconOrderedList,
  IconPage,
  IconPaperclip,
  IconPaperPlane2,
  IconPenWriting,
  IconPersonWalking,
  IconPhoto,
  IconRefresh,
  IconSlider,
  IconSquareLayoutGrid,
  IconStar,
  IconThumbsUp,
  IconTrash,
  IconTriangleWarning,
  IconUpload,
  IconUser,
  IconUsers,
  IconWindowCode2,
} from "nucleo-micro-bold-essential"
import {
  IconBellFill18,
  IconChevronDownFill18,
  IconChevronLeftFill18,
  IconChevronRightFill18,
  IconChevronUpFill18,
  IconCreditCardFill18,
  IconLinkFill18,
  IconLoaderFill18,
  IconMagnifierFill18,
  IconMinusFill18,
  IconPlusFill18,
  IconUnorderedListFill18,
  IconXmarkFill18,
} from "nucleo-ui-essential-fill-18"
import * as React from "react"

import { cn } from "@workspace/ui/lib/utils"

type IconProps = React.SVGProps<SVGSVGElement> & { size?: number | string; title?: string }

export const ArrowDownIcon = IconArrowDown
export const ArrowLeftIcon = IconArrowLeft
export const ArrowRightIcon = IconArrowRight
export const ArrowUpIcon = IconArrowUp
export const BadgeCheckIcon = IconBadgeCheck
export const BoltIcon = IconBolt
export const BookOpenIcon = IconPage
export const BookmarkIcon = IconBookmark
export const BotIcon = IconChatBot
export const BoxIcon = IconBoxArchive
export const CheckIcon = IconCheck
export const ChevronsUpDownIcon = IconChevronExpandY
export const CircleAlertIcon = IconCircleWarning
export const CircleHelpIcon = IconCircleQuestion
export const CircleXIcon = IconCircleWarning
export const ClipboardIcon = IconClipboard
export const CopyIcon = IconClone
export const DownloadIcon = IconDownload
export const EyeIcon = IconEye
export const FileIcon = IconFile
export const FilterIcon = IconBarsFilter
export const FolderIcon = IconFolder
export const FrameIcon = IconSquareLayoutGrid
export const HeartIcon = IconHeart
export const HistoryIcon = IconHistory
export const HouseIcon = IconHouse2
export const ImageIcon = IconPhoto
export const InfoIcon = IconCircleInfo
export const LayersIcon = IconLayers2
export const LifeBuoyIcon = IconCircleQuestion
export const ListOrderedIcon = IconOrderedList
export const LogOutIcon = IconArrowDoorOut
export const MailIcon = IconEnvelope
export const MapIcon = IconPersonWalking
export const OctagonXIcon = IconCircleWarning
export const PaperclipIcon = IconPaperclip
export const PenIcon = IconPenWriting
export const PieChartIcon = IconArrowTrendUp
export const RefreshIcon = IconRefresh
export const SendIcon = IconPaperPlane2
export const Settings2Icon = IconSlider
export const SettingsIcon = IconGear4
export const ShareIcon = IconArrowUpRight
export const SparklesIcon = IconStar
export const StarIcon = IconStar
export const SunMoonIcon = IconBrightnessIncrease
export const TagIcon = IconLabel
export const TerminalIcon = IconWindowCode2
export const TerminalSquareIcon = IconWindowCode2
export const ThumbsUpIcon = IconThumbsUp
export const Trash2Icon = IconTrash
export const TriangleAlertIcon = IconTriangleWarning
export const UploadIcon = IconUpload
export const UserIcon = IconUser
export const UsersIcon = IconUsers

/* fallbacks from other free Nucleo sets */
export const BellIcon = IconBellFill18
export const ChevronDownIcon = IconChevronDownFill18
export const ChevronLeftIcon = IconChevronLeftFill18
export const ChevronRightIcon = IconChevronRightFill18
export const ChevronUpIcon = IconChevronUpFill18
export const CreditCardIcon = IconCreditCardFill18
export const LinkIcon = IconLinkFill18
export const Loader2Icon = IconLoaderFill18
export const MinusIcon = IconMinusFill18
export const MoreHorizontalIcon = IconUnorderedListFill18
export const PlusIcon = IconPlusFill18
export const SearchIcon = IconMagnifierFill18
export const XIcon = IconXmarkFill18
export const CircleCheckIcon = IconCircleCheckFill24

/* Nucleo's free sets only have a right-hand sidebar icon; flipped for the left sidebar */
export function PanelLeftIcon({ className, ...props }: IconProps) {
  return <IconSidebarRightFill24 className={cn("-scale-x-100", className)} {...props} />
}

/*
  The sidebar trigger. Not redrawn: IconSidebarRightFill24's path split into its two subpaths, the frame
  and the hollow it cuts out. Closed, it is Nucleo's glyph as drawn, with the thick bar. Open, a second
  copy of the hollow slides 2 units right inside the mask and thins the bar to 4 units. It lasts as long as the sidebar's slide but uses
  ease-in-out: on the drawer curve a 2-unit change lands in the first few frames and reads as a jump.
  Mirrored, so the bar always sits on the left, the side the sidebar opens from.
*/
const SIDEBAR_FRAME =
  "m20,3H4c-1.654,0-3,1.346-3,3v12c0,1.654,1.346,3,3,3h16c1.654,0,3-1.346,3-3V6c0-1.654-1.346-3-3-3Z"
const SIDEBAR_HOLLOW = "M3,18V6c0-.551.449-1,1-1h11v14H4c-.551,0-1-.449-1-1Z"

export function SidebarToggleIcon({
  open,
  className,
  size = 24,
  ...props
}: IconProps & { open: boolean }) {
  const mask = `sidebar-toggle-${React.useId().replace(/[^a-zA-Z0-9-]/g, "")}`
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      className={cn("-scale-x-100", className)}
      {...props}
    >
      <mask id={mask}>
        <path d={SIDEBAR_FRAME} fill="white" />
        <path d={SIDEBAR_HOLLOW} fill="black" />
        <path
          d={SIDEBAR_HOLLOW}
          fill="black"
          className={cn(
            "transition-transform duration-300 ease-(--ease-in-out) group-data-instant/sidebar-wrapper:transition-none motion-reduce:transition-none",
            open && "translate-x-[2px]"
          )}
        />
      </mask>
      <path d={SIDEBAR_FRAME} fill="currentColor" mask={`url(#${mask})`} />
    </svg>
  )
}

export type { IconProps }

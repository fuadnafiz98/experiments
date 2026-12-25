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

/**
 * Shows an arrow that points down.
 * The icons here are Nucleo's free Micro Bold set (nucleo-micro-bold-essential) with a 20px grid and a 2px stroke. After `shadcn add`,
 * point the imports from "lucide-react" here.
 */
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

export const BellIcon = IconBellFill18
/**
 * Shows a chevron that points down.
 * Micro Bold has no chevrons, X, plus, minus, search, bell, credit card, spinner or link, so those are from nucleo-ui-essential-fill-18.
 * The circle check and the sidebar panel are from nucleo-core-essential-fill-24.
 */
export const ChevronDownIcon = IconChevronDownFill18
export const ChevronLeftIcon = IconChevronLeftFill18
export const ChevronRightIcon = IconChevronRightFill18
export const ChevronUpIcon = IconChevronUpFill18
export const CreditCardIcon = IconCreditCardFill18
export const LinkIcon = IconLinkFill18
export const Loader2Icon = IconLoaderFill18
export const MinusIcon = IconMinusFill18
/** Shows an unordered list in place of a "more" icon, because no free Nucleo set has one. */
export const MoreHorizontalIcon = IconUnorderedListFill18
export const PlusIcon = IconPlusFill18
export const SearchIcon = IconMagnifierFill18
export const XIcon = IconXmarkFill18
export const CircleCheckIcon = IconCircleCheckFill24

/** Shows a sidebar on the left. It is mirrored, because Nucleo's free sets only have a right-hand sidebar icon. */
export function PanelLeftIcon({ className, ...props }: IconProps) {
  return <IconSidebarRightFill24 className={cn("-scale-x-100", className)} {...props} />
}

const SIDEBAR_FRAME =
  "m20,3H4c-1.654,0-3,1.346-3,3v12c0,1.654,1.346,3,3,3h16c1.654,0,3-1.346,3-3V6c0-1.654-1.346-3-3-3Z"
const SIDEBAR_HOLLOW = "M3,18V6c0-.551.449-1,1-1h11v14H4c-.551,0-1-.449-1-1Z"

/**
 * Shows a sidebar whose bar gets thinner when it is open.
 * The path of IconSidebarRightFill24 is split into the frame and the hollow it cuts out. When open, a second copy of the hollow slides 2
 * units over the bar.
 */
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

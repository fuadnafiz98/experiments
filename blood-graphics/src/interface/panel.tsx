import { useEffect, useRef, useState, type ReactNode, type Ref } from "react"

const REST = 1800

type Props = { ref?: Ref<HTMLElement>; label?: string; bare?: boolean; firm?: boolean; className?: string; children: ReactNode }

/** A floating group of controls, or controls without a surface when it is `bare`. A `firm` one hides most of the picture behind it even at rest. It is see-through until someone points at it, touches it or reaches it with the keyboard. */
export function Panel({ ref, label, bare, firm, className = "", children }: Props) {
  const [awake, setAwake] = useState(false)
  const timer = useRef(0)
  const wake = () => {
    clearTimeout(timer.current)
    setAwake(true)
  }
  const rest = () => {
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => setAwake(false), REST)
  }
  useEffect(() => () => clearTimeout(timer.current), [])
  return (
    <section
      ref={ref}
      aria-label={label}
      className={`pointer-events-auto rounded-xl text-popover-foreground transition-[background-color,opacity] duration-150 ease-out ${bare ? "" : `ring-1 ring-foreground/10 ${awake ? "bg-popover shadow-float" : firm ? "bg-popover/90" : "bg-popover/65"}`} ${awake || firm ? "" : "opacity-80"} ${className}`}
      onPointerEnter={wake}
      onPointerDown={wake}
      onPointerUp={(event) => event.pointerType !== "mouse" && rest()}
      onPointerCancel={rest}
      onPointerLeave={rest}
      onFocus={(event) => event.target.matches(":focus-visible") && wake()}
      onBlur={rest}
    >
      {children}
    </section>
  )
}

"use client"

import * as React from "react"
import { usePathname } from "next/navigation"
import { Dialog as DialogPrimitive } from "@base-ui/react/dialog"
import { cn } from "cn"

import { Button } from "@/components/ui/button"
import { XIcon } from "lucide-react"

function Dialog({ ...props }: DialogPrimitive.Root.Props) {
  return <DialogPrimitive.Root data-slot="dialog" {...props} />
}

function DialogTrigger({ ...props }: DialogPrimitive.Trigger.Props) {
  return <DialogPrimitive.Trigger data-slot="dialog-trigger" {...props} />
}

function DialogPortal({ ...props }: DialogPrimitive.Portal.Props) {
  return <DialogPrimitive.Portal data-slot="dialog-portal" {...props} />
}

function DialogClose({ ...props }: DialogPrimitive.Close.Props) {
  return <DialogPrimitive.Close data-slot="dialog-close" {...props} />
}

const MARK = "tmDialog"

/** How many dialogs deep this history entry is: a dialog opened over another gets an entry of its own. */
const depth = () => Number(window.history.state?.[MARK] ?? 0)

/** Leaves the entries of the dialogs from this depth up, if that's where we are. The mark goes first, so nothing steps back twice. */
function stepBack(from = 1) {
  const steps = depth() - from + 1
  if (steps < 1) return
  window.history.replaceState({ ...window.history.state, [MARK]: 0 }, "")
  window.history.go(-steps)
}

/** Makes the browser's Back (button or swipe) close an open dialog instead of leaving the page.
 *  Returns the close function to use everywhere the dialog closes, so the extra history entry goes too. */
function useBackToClose(open: boolean, onClose: () => void, tidy = false) {
  const pathname = usePathname()
  const latest = React.useRef(onClose)
  const isOpen = React.useRef(open)
  const mine = React.useRef(1)
  React.useEffect(() => {
    latest.current = onClose
    isOpen.current = open
  })
  React.useEffect(() => {
    // A new page under an open dialog: close it. Its own entry is behind this page now, so don't go back.
    if (isOpen.current) return latest.current()
    // Landed on a dialog's leftover entry (a reload, or Back from the next page): skip it, or Back looks dead once.
    // The mark goes first, so a second dialog on the page doesn't step back too.
    stepBack()
  }, [pathname])
  React.useEffect(() => {
    if (!open) return
    mine.current = depth() + 1
    window.history.pushState({ ...window.history.state, [MARK]: mine.current }, "")
    const onPop = () => depth() < mine.current && latest.current()
    window.addEventListener("popstate", onPop)
    return () => window.removeEventListener("popstate", onPop)
  }, [open])
  // Closed by the page itself (`tidy`), not by a close button or Back: its entry goes too, or the next Back looks dead.
  const wasOpen = React.useRef(open)
  React.useEffect(() => {
    if (tidy && wasOpen.current && !open) stepBack(mine.current)
    wasOpen.current = open
  }, [open, tidy])
  return React.useCallback(() => {
    latest.current()
    stepBack(mine.current)
  }, [])
}

function DialogOverlay({
  className,
  ...props
}: DialogPrimitive.Backdrop.Props) {
  return (
    <DialogPrimitive.Backdrop
      data-slot="dialog-overlay"
      className={cn(
        "fixed inset-0 isolate z-50 bg-black/40 duration-100 sm:bg-black/10 supports-backdrop-filter:backdrop-blur-xs data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0",
        className
      )}
      {...props}
    />
  )
}

/** A centred dialog; on phones, a sheet from the bottom edge. Only the body scrolls, so Close stays in reach. */
function DialogContent({
  className,
  children,
  showCloseButton = true,
  ...props
}: DialogPrimitive.Popup.Props & {
  showCloseButton?: boolean
}) {
  return (
    <DialogPortal>
      <DialogOverlay />
      <DialogPrimitive.Popup
        data-slot="dialog-content"
        className={cn(
          "fixed z-50 flex flex-col overflow-hidden bg-popover text-sm max-sm:inset-x-0 max-sm:bottom-0 max-sm:max-h-[88dvh] max-sm:rounded-t-xl sm:top-1/2 sm:left-1/2 sm:max-h-[90dvh] sm:w-[calc(100vw-2rem)] sm:-translate-x-1/2 sm:-translate-y-1/2 sm:rounded-xl text-popover-foreground ring-1 ring-foreground/10 duration-100 outline-none sm:max-w-sm data-open:animate-in data-open:fade-in-0 max-sm:data-open:slide-in-from-bottom-10 sm:data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 max-sm:data-closed:slide-out-to-bottom-10 sm:data-closed:zoom-out-95",
          className
        )}
        {...props}
      >
        {showCloseButton && (
          <DialogPrimitive.Close
            data-slot="dialog-close"
            render={
              <Button
                variant="ghost"
                className="absolute top-3 right-3 z-10 size-11 rounded-full border border-hairline bg-popover shadow-sm sm:size-9"
                size="icon"
              />
            }
          >
            <XIcon
            />
            <span className="sr-only">Close</span>
          </DialogPrimitive.Close>
        )}
        <div data-slot="dialog-body" className="min-h-0 overflow-x-hidden overflow-y-auto overscroll-contain p-6">
          {children}
        </div>
      </DialogPrimitive.Popup>
    </DialogPortal>
  )
}

function DialogHeader({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="dialog-header"
      className={cn("flex flex-col gap-2 sm:pr-10", className)}
      {...props}
    />
  )
}

function DialogFooter({
  className,
  showCloseButton = false,
  children,
  ...props
}: React.ComponentProps<"div"> & {
  showCloseButton?: boolean
}) {
  return (
    <div
      data-slot="dialog-footer"
      className={cn(
        "-mx-4 -mb-4 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-muted/50 p-4 sm:flex-row sm:justify-end",
        className
      )}
      {...props}
    >
      {children}
      {showCloseButton && (
        <DialogPrimitive.Close render={<Button variant="outline" />}>
          Close
        </DialogPrimitive.Close>
      )}
    </div>
  )
}

function DialogTitle({ className, ...props }: DialogPrimitive.Title.Props) {
  return (
    <DialogPrimitive.Title
      data-slot="dialog-title"
      className={className}
      {...props}
    />
  )
}

function DialogDescription({
  className,
  ...props
}: DialogPrimitive.Description.Props) {
  return (
    <DialogPrimitive.Description
      data-slot="dialog-description"
      className={cn(
        "text-sm text-muted-foreground *:[a]:underline *:[a]:underline-offset-3 *:[a]:hover:text-foreground",
        className
      )}
      {...props}
    />
  )
}

export {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogOverlay,
  DialogPortal,
  DialogTitle,
  DialogTrigger,
  useBackToClose,
}

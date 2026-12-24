import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { cn } from "cn"
import { Slot } from "radix-ui"
import { FOCUS_OUTLINE, HOVER_TRANSITION } from "./surface"

/**
 * The one button. Two sizes: 32 px text buttons and 36 px icon
 * buttons, both with the 10 px row radius. Round controls inside the message box are its own.
 */
const buttonVariants = cva(
  cn(
    "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-row text-sm font-medium whitespace-nowrap select-none disabled:pointer-events-none [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
    HOVER_TRANSITION,
    FOCUS_OUTLINE,
  ),
  {
    variants: {
      variant: {
        primary:
          "bg-primary text-primary-foreground hover:bg-primary/85 disabled:bg-muted disabled:text-muted-foreground",
        secondary: "bg-muted text-foreground hover:bg-accent aria-expanded:bg-accent disabled:opacity-50",
        danger: "bg-danger-fill text-white hover:bg-danger-fill/85 disabled:opacity-50",
        ghost:
          "text-text-secondary hover:bg-accent hover:text-foreground aria-expanded:bg-accent aria-expanded:text-foreground disabled:opacity-50",
      },
      size: {
        default: "h-8 px-3",
        // A 20 px icon drawn with the same line as a 16 px one (1.33 px), so none looks bolder.
        icon: "size-9 [&_svg]:stroke-[1.6] [&_svg:not([class*='size-'])]:size-5",
      },
    },
    defaultVariants: {
      variant: "primary",
      size: "default",
    },
  }
)

function Button({
  className,
  variant = "primary",
  size = "default",
  asChild = false,
  type = "button",
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean
  }) {
  const Comp = asChild ? Slot.Root : "button"

  return (
    <Comp
      data-slot="button"
      data-variant={variant}
      data-size={size}
      type={asChild ? undefined : type}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
    />
  )
}

export { Button, buttonVariants }

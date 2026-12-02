import { Slot } from '@radix-ui/react-slot'
import { cva } from 'class-variance-authority'
import { cn } from '../../lib/utils.mjs'

// Colours, borders and motion come from rg-design-system.css tokens so every
// button follows the saved light/dark preference (no fixed white-on-white).
export const buttonVariants = cva(
  'rg-btn inline-flex shrink-0 items-center justify-center gap-2 text-sm font-semibold focus-visible:outline-none disabled:pointer-events-none',
  { variants: {
    variant: {
      default: 'rg-btn--primary',
      outline: 'rg-btn--outline',
      ghost: 'rg-btn--ghost',
    },
    size: { default: 'rg-btn--md', sm: 'rg-btn--sm', icon: 'rg-btn--icon' },
  }, defaultVariants: { variant: 'default', size: 'default' } },
)

export function Button({ asChild = false, variant = 'default', size = 'default', className, ...props }) {
  const Component = asChild ? Slot : 'button'
  return <Component data-slot="button" className={cn(buttonVariants({ variant, size }), className)}
    {...(!asChild ? { type: props.type || 'button' } : {})} {...props} />
}

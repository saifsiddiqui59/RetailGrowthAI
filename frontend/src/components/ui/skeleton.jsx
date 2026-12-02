import { cn } from '../../lib/utils.mjs'
export function Skeleton({ className, ...props }) {
  return <div data-slot="skeleton" aria-hidden="true" className={cn('rg-skeleton-base', className)} {...props} />
}

import { cn } from '../../lib/utils.mjs'
export function Badge({ className, ...props }) {
  return <span data-slot="badge" className={cn('rg-badge inline-flex items-center', className)} {...props} />
}

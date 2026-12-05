/** The ViewFlare mark: three billing tiers, headliner on top. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden="true" className={className}>
      <rect width="32" height="32" rx="6" fill="currentColor" />
      <rect x="6" y="8" width="20" height="5" rx="1" className="fill-sidebar" />
      <rect x="6" y="15.5" width="14" height="3.5" rx="1" className="fill-sidebar" />
      <rect x="6" y="21.5" width="9" height="2.5" rx="1" className="fill-sidebar" />
    </svg>
  )
}

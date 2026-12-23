/** The shape of the daily views, without axes: the figure above it gives the size. */
export function Sparkline({ points }: { points: [string, number][] }) {
  if (points.length < 2) return <div aria-hidden="true" className="h-14" />
  const top = Math.max(...points.map(([, views]) => views), 1)
  const line = points
    .map(([, views], index) => `${(index / (points.length - 1)) * 100},${38 - (views / top) * 36}`)
    .join(' ')
  return (
    <svg aria-hidden="true" viewBox="0 0 100 40" preserveAspectRatio="none" className="h-14 w-full">
      <polygon points={`0,40 ${line} 100,40`} className="fill-primary/15" />
      <polyline points={line} fill="none" className="stroke-foreground" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
    </svg>
  )
}

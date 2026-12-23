import { Missing } from '@/components/video-figures'
import type { TrafficSource, VideoReach } from '@/lib/api'
import { numbers, percents, rate } from '@/lib/format'

type Row = { source: string; label: string; views: number | null; impressions: number | null; ctr: number | null }

/** Views by source, joined with the click-through rate by source when Google has sent it. */
function rows(views: TrafficSource[], reach: VideoReach | null, short: boolean): Row[] {
  const found = new Map<string, Row>(views.map((item) => [item.source, { ...item, impressions: null, ctr: null }]))
  for (const item of reach?.[short ? 'shorts' : 'long'].sources ?? []) {
    const row = found.get(item.source) ?? { source: item.source, label: item.label, views: null }
    found.set(item.source, { ...row, impressions: item.impressions, ctr: item.ctr })
  }
  return [...found.values()]
}

/** Where a video's views come from, most views first, one bar each. */
export function TrafficSources({ views, reach, short }: { views: TrafficSource[]; reach: VideoReach | null; short: boolean }) {
  const list = rows(views, reach, short)
  const total = views.reduce((sum, item) => sum + item.views, 0)
  const rated = list.some((row) => row.impressions !== null)
  return (
    <div className="flex flex-col gap-2">
      <table className="w-full text-sm tabular-nums">
        <thead>
          <tr className="border-b text-muted-foreground">
            <th scope="col" className="py-2 pr-3 text-left font-medium">
              Source
            </th>
            <th scope="col" className="hidden w-2/5 sm:table-cell">
              <span className="sr-only">Share</span>
            </th>
            <th scope="col" className="py-2 pl-3 text-right font-medium">
              Views
            </th>
            {rated && (
              <>
                <th scope="col" className="hidden py-2 pl-3 text-right font-medium sm:table-cell">
                  Impressions
                </th>
                <th scope="col" className="py-2 pl-3 text-right font-medium">
                  Click rate
                </th>
              </>
            )}
          </tr>
        </thead>
        <tbody>
          {list.map((row) => (
            <tr key={row.source} className="border-b last:border-b-0">
              <th scope="row" className="py-2 pr-3 text-left font-normal">
                {row.label}
              </th>
              <td className="hidden sm:table-cell">
                {row.views !== null && total > 0 && (
                  <span aria-hidden="true" className="block h-2 rounded-r-sm bg-foreground/70" style={{ width: `${(row.views / total) * 100}%` }} />
                )}
              </td>
              <td className="py-2 pl-3 text-right whitespace-nowrap">
                {row.views === null ? (
                  <Missing />
                ) : (
                  <>
                    {numbers.format(row.views)}{' '}
                    <span className="inline-block w-10 text-muted-foreground">
                      {total === 0 ? '' : row.views / total < 0.005 ? '<1%' : percents.format(row.views / total)}
                    </span>
                  </>
                )}
              </td>
              {rated && (
                <>
                  <td className="hidden py-2 pl-3 text-right sm:table-cell">
                    {row.impressions === null ? <Missing /> : numbers.format(row.impressions)}
                  </td>
                  <td className="py-2 pl-3 text-right">{row.ctr === null ? <Missing /> : rate(row.ctr)}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {rated && short && (
        <p className="text-sm text-muted-foreground">A Short is mostly met in the feed: don't compare its click rate with long videos.</p>
      )}
    </div>
  )
}

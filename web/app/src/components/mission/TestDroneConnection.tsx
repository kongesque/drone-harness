import { useId, useRef, useState } from 'react'
import { CircleCheck, LoaderCircle, TriangleAlert, Wifi } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@/components/ui/popover'
import { testDroneConnection, type ConnectionTestResult } from '@/sources/live'

export function TestDroneConnection() {
  const titleId = useId()
  const testing = useRef(false)
  const [result, setResult] = useState<ConnectionTestResult | null>(null)

  const test = async () => {
    if (testing.current) return
    testing.current = true
    setResult(null)
    const result = await testDroneConnection()
    testing.current = false
    setResult(result)
  }

  return (
    <Popover onOpenChange={(open) => { if (open) void test() }}>
      <PopoverTrigger asChild>
        <Button variant="ghost" className="h-7 px-2 text-xs">
          <Wifi className="size-3.5" aria-hidden />
          Test connection
        </Button>
      </PopoverTrigger>
      <PopoverContent aria-labelledby={titleId} className="gap-3">
        <PopoverTitle id={titleId}>Drone connection</PopoverTitle>
        <p role="status" className="flex items-start gap-2 text-sm leading-5 text-text-secondary">
          {result === null ? (
            <LoaderCircle className="mt-0.5 size-4 shrink-0 motion-safe:animate-spin" aria-hidden />
          ) : result.ok ? (
            <CircleCheck className="mt-0.5 size-4 shrink-0 text-ok" aria-hidden />
          ) : (
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warn" aria-hidden />
          )}
          <span>{result?.message ?? 'Checking the aircraft link…'}</span>
        </p>
        <Button variant="secondary" className="self-start text-xs disabled:opacity-50" disabled={result === null} onClick={() => void test()}>
          Test again
        </Button>
      </PopoverContent>
    </Popover>
  )
}

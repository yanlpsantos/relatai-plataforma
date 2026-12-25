import { useEffect, useState } from 'react'

/** O valor, só depois de ficar `ms` sem mudar (ex.: conferir o documento quando a pessoa para de mexer). */
export function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), ms)
    return () => clearTimeout(timer)
  }, [value, ms])
  return settled
}

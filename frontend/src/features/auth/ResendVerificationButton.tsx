import { useEffect, useState } from 'react'

import { Alert } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'

import { resendVerification } from './api'
import { DevMailboxNotice } from './DevMailboxNotice'
import { authErrorMessage } from './errors'

const COOLDOWN_SECONDS = 60

export function ResendVerificationButton({ email }: { email: string }) {
  const [sending, setSending] = useState(false)
  const [sent, setSent] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [cooldown, setCooldown] = useState(0)

  useEffect(() => {
    if (cooldown <= 0) return
    const timer = setTimeout(() => setCooldown((c) => c - 1), 1000)
    return () => clearTimeout(timer)
  }, [cooldown])

  async function handleClick() {
    setSending(true)
    setError(null)
    try {
      await resendVerification(email)
      setSent(true)
      setCooldown(COOLDOWN_SECONDS)
    } catch (err) {
      setError(authErrorMessage(err))
    } finally {
      setSending(false)
    }
  }

  return (
    <div className="flex flex-col gap-3">
      {sent && (
        <Alert variant="success">
          Se a conta ainda não estiver confirmada, enviamos um novo link para{' '}
          <strong className="wrap-anywhere">{email}</strong>.
        </Alert>
      )}
      {sent && <DevMailboxNotice />}
      {error && <Alert variant="error">{error}</Alert>}
      <Button variant="secondary" onClick={handleClick} disabled={sending || cooldown > 0 || !email}>
        {sending && <Spinner />}
        {cooldown > 0 ? `Reenviar novamente em ${cooldown}s` : 'Reenviar e-mail de confirmação'}
      </Button>
    </div>
  )
}
